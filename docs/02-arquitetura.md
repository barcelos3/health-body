# 02 · Arquitetura

## Visão geral

![Arquitetura do Health Body](diagrams/health-body-arquitetura.svg)
*Arquitetura de referência. O navegador envia o PDF direto ao armazenamento por URL pré-assinada; a API só orquestra. O worker processa em segundo plano e grava resultados no PostgreSQL.*

![Do envio ao insight](diagrams/health-body-envio-ao-insight.svg)
*Sequência do envio de um PDF até o insight no dashboard.*

## Componentes

| Componente | Responsabilidade |
|---|---|
| **Web (Next.js)** | Interface (PWA): cadastro, login, envio de PDFs, dashboard. Renderização no servidor para o primeiro carregamento rápido; gráficos no cliente |
| **API (FastAPI)** | Autenticação, autorização, regras de negócio, geração de URLs pré-assinadas, consulta ao dashboard, trilha de auditoria. Sem processamento pesado |
| **Worker (Celery)** | Validação, antivírus, extração (texto/OCR), normalização, score, insights. Escala horizontalmente por fila |
| **PostgreSQL** | Dados relacionais com *Row-Level Security* por usuário e criptografia de colunas sensíveis |
| **Armazenamento de objetos** | PDFs criptografados (SSE com chave por usuário via KMS), versionamento e ciclo de vida |
| **Redis** | Fila de jobs, cache de leitura do dashboard, *rate limiting* e sessões revogadas |
| **Provedor de LLM** | Extração estruturada e redação de insights; recebe só dados sem identificação |
| **Key Vault / KMS** | Chaves de criptografia (envelope) e segredos |
| **Observabilidade** | OpenTelemetry com envio ao Datadog; logs sem dados pessoais |

## Escolha de stack e justificativa

| Camada | Escolha | Por quê | Alternativas consideradas |
|---|---|---|---|
| Frontend | **Next.js (App Router) + React + TypeScript estrito**, Tailwind CSS, shadcn/ui, Recharts, TanStack Query | Ecossistema líder, SSR/RSC para desempenho, PWA, acessibilidade com componentes Radix | SvelteKit (menor ecossistema), Remix |
| Backend | **Python 3.12 + FastAPI**, Pydantic v2, SQLAlchemy 2 (async), Alembic | Python concentra as bibliotecas de PDF/OCR/IA; FastAPI é assíncrono, tipado e gera OpenAPI | NestJS (bom, mas separa o time de IA), Django |
| Jobs | **Celery + Redis** | Maduro, retry/backoff, filas por prioridade, *beat* para rotinas | Arq, Dramatiq, Temporal (adotar se o fluxo ficar complexo) |
| Banco | **PostgreSQL 16** (RLS, pgcrypto; pgvector no futuro) | Integridade, RLS nativo, séries temporais simples com índices; 1 banco só no MVP | MongoDB (perde RLS e consistência), TimescaleDB (prematuro) |
| Arquivos | **S3-compatível** (SeaweedFS local, Azure Blob ou S3 em produção) | URLs pré-assinadas, cifra por usuário na aplicação (ADR 0007), versionamento, ciclo de vida | Disco local (não escala nem protege) |
| PDF e OCR | **pypdf** (validação), **pdfplumber** (camada de texto e tabelas), **pypdfium2 + Tesseract (`por`)** para OCR quando a página é só imagem ([plano da Fase 3](plans/fase-3-extracao-dos-exames.md), D1) | A maioria dos laudos tem camada de texto; OCR só quando necessário; todas com licença permissiva | PyMuPDF e Ghostscript (AGPL), OCRmyPDF (gera um PDF que não usamos), OCR em tudo (lento e caro) |
| IA | Interface própria de provedor (SDK `openai`): **Azure OpenAI** em deployment Data Zone EUA ([ADR 0008](adr/0008-provedor-de-ia-e-o-que-vai-para-ele.md)), modelos `gpt-4.1-mini` (principal) e `gpt-4o` (reserva), resposta em JSON conferida contra o schema; recurso de testes com laudos sintéticos e provedor falso com respostas gravadas no CI | Contrato de dados e região adequados, saída validável, troca de provedor sem reescrita | Chamada direta a um único fornecedor |
| Autenticação | Senha com **argon2id**, JWT de acesso curto + refresh rotativo em cookie `HttpOnly`, **TOTP** e depois passkeys (WebAuthn) | Padrões atuais; sem token em `localStorage` | Provedor OIDC gerenciado (Entra External ID, Keycloak): avaliar se o escopo de identidade crescer |
| Design | **Penpot** (self-hosted) com servidor MCP; tokens exportados para CSS variables e Tailwind | Open source, dados sob controle, integra com o agente por MCP e permite design system com tokens | Figma (SaaS, sem integração no fluxo atual) |
| Infra | **Docker**, **Terraform**, **Kubernetes (AKS) + Argo CD**; ambiente local por `docker compose` | Alinhado ao padrão de entrega que já usamos (GitOps) | Azure Container Apps (opção simples para o MVP) |
| CI/CD | **GitHub Actions** com gitleaks, CodeQL, Trivy, pip-audit/npm audit, Dependabot, SBOM | Segurança na esteira desde o primeiro commit | — |
| Observabilidade | **OpenTelemetry → Datadog**, Sentry opcional | Já é o padrão do time | — |

As decisões formais estão em [`docs/adr`](adr/).

## Fluxos principais

### 1. Cadastro e login
1. O usuário informa e-mail e senha e aceita os termos e o **consentimento específico** para tratar dados de saúde (registrado com versão do texto, data e IP anonimizado).
2. A API grava o usuário (senha com argon2id) e envia o e-mail de verificação (token de uso único, 24 h, no fragmento do link). A resposta é a mesma exista o e-mail ou não; quem já tem conta recebe um aviso por e-mail. O login só é liberado depois da verificação.
3. No login, a API emite o JWT de acesso (10 a 15 min) e o refresh rotativo em cookie `HttpOnly`/`Secure`/`SameSite=Strict`. Com MFA ativo, pede o código TOTP.

### 2. Envio de PDFs
1. Para cada arquivo, o navegador pede `POST /documents` com nome, tamanho e hash SHA-256. A API valida cota e tipo e devolve uma **URL pré-assinada** de curta duração para a pasta do usuário.
2. O navegador envia o arquivo **direto ao armazenamento** (a API não trafega o binário) e confirma com `POST /documents/{id}/complete`.
3. A API enfileira o processamento; documentos com hash já processado reaproveitam o resultado.

### 3. Processamento (worker)
Detalhes em [04 · Pipeline de IA](04-pipeline-de-ia.md). Em resumo: validação e antivírus, extração, normalização, status por regra, tendência, score e insights. Cada etapa grava o estado em `processing_events` e publica o progresso para o navegador por Server-Sent Events.

### 4. Dashboard
A API lê a visão `analyte_series` e as notas pré-calculadas em `score_snapshots` com cache no Redis e invalidação a cada novo processamento. O gráfico por analito usa a série temporal ordenada por data de coleta, com a faixa de referência sombreada.

## Desempenho

- **Upload direto** ao armazenamento (sem passar pela API) e processamento assíncrono.
- **Leitura do dashboard** em tabelas resumidas e cache; paginação por cursor nas listas.
- **Índices** em `(user_id, analyte_id, collected_at)` e `(user_id, created_at)`.
- **Next.js:** RSC para a primeira renderização, `Suspense` e carregamento tardio dos gráficos, imagens e fontes otimizadas, CDN para estáticos.
- **Workers** escalam por tamanho da fila; limites de páginas, tamanho e concorrência por usuário protegem o custo.
- **Metas** de SLO em [01 · Visão e Requisitos](01-visao-e-requisitos.md#requisitos-não-funcionais) com testes de carga (k6) na Fase 7.

## Ambientes

| Ambiente | Uso | Observação |
|---|---|---|
| Local | `docker compose` com PostgreSQL, Redis, SeaweedFS, ClamAV (perfil `antivirus`) e Mailpit | Somente dados sintéticos |
| Staging | Igual à produção, dados sintéticos | Deploy automático a cada merge |
| Produção | Região do Brasil, rede privada para banco e armazenamento | Deploy por Argo CD com aprovação |
