# Health Body

Acompanhamento inteligente de saúde a partir dos **seus exames em PDF**.

Você se cadastra, envia vários PDFs de resultados e recebe um painel com os valores organizados por data, status de cada resultado, tendências, **pontuação de saúde** e **insights da IA** em linguagem simples.

> **Informativo, não diagnóstico.** O Health Body não substitui avaliação médica.
> **Privacidade:** dado de saúde é dado sensível. Este repositório é público e **não contém dados reais**; os testes usam apenas PDFs sintéticos.

## Status do projeto

**Fase atual: 6 · Segurança e LGPD, [plano](docs/plans/fase-6-seguranca-e-lgpd.md) aprovado em 30/12/2026.** Fase 5 concluída em 30/12/2026 ([plano](docs/plans/fase-5-dashboard.md)). Fase 4 concluída em 29/12/2026 ([plano](docs/plans/fase-4-analise-inteligente.md); revisão clínica pendente, condição do beta). Fase 3 concluída em 28/12/2026. Fase 2 concluída em 27/12/2026. Fase 1 concluída em 27/12/2026. ADRs 0001 a 0010 aceitas; a `main` só recebe mudanças por PR com o CI verde.

| Fase | Entrega | Situação |
|---|---|---|
| 0 | Fundação: repositório, ambiente local, CI, documentação, **design system no Penpot** | Concluída em 24/12/2026 (pendência menor: laudo escaneado para o OCR, movida para a Fase 3) |
| 1 | Cadastro, login com MFA, consentimentos, perfil | Concluída em 27/12/2026: API, telas web iguais ao Penpot, e2e com Playwright e [checklist ASVS 5.0](docs/security/asvs-5-autenticacao-e-sessao.md) com as decisões D1 a D8 aceitas em 27/12/2026 ([plano](docs/plans/fase-1-identidade-e-cadastro.md)) |
| 2 | Espaço privado por usuário e envio de vários PDFs | Concluída em 27/12/2026: SeaweedFS no lugar do MinIO, envio direto ao armazenamento, validação isolada, ClamAV, cifra por pessoa (ADR 0007), progresso em tempo real, tela Documentos, e2e e [checklist ASVS 5.0 V5](docs/security/asvs-5-arquivos.md) ([plano](docs/plans/fase-2-armazenamento-e-envio-de-pdfs.md)) |
| 3 | Extração dos resultados (texto/OCR + IA) e revisão assistida | Concluída em 28/12/2026: catálogo de 60 analitos, 72 laudos sintéticos, leitura (texto, OCR, remoção de identificação, IA, normalização) no worker, API de exames, telas de Documentos, Exames e Revisão com o pdf.js, avaliação (F1 do valor 100% nos laudos com texto), modelo de produção `gpt-4.1-mini` (ADR 0008), e2e e [checklist OWASP Top 10 para LLM](docs/security/owasp-llm-top10.md) ([plano](docs/plans/fase-3-extracao-dos-exames.md)) |
| 4 | Status, tendência por data, pontuação e insights | Concluída em 29/12/2026: estado por regra (com "Sem faixa"), tendência (Theil-Sen), pontuação por coleta, aviso fixo de valor crítico, página do analito, insights da IA com consentimento próprio, resumo sem identificação, guardrails em código e tela Insights, avaliação com modelo juiz (`gpt-4.1` nos insights, [ADR 0010](docs/adr/0010-insights-da-ia.md)), [pacote do revisor clínico](docs/clinical-review/pacote-fase-4.md) e [checklist OWASP para os insights](docs/security/owasp-llm-top10.md#fase-4-insights) ([plano](docs/plans/fase-4-analise-inteligente.md)) |
| 5 | Dashboard de acompanhamento | Concluída em 30/12/2026: Resumo, Tendências (evolução da nota, o que mudou, sinais, comparar datas e analitos), busca, filtros em Exames, etapa da leitura, relatório A4 para imprimir ou salvar em PDF, navegação por abas no celular; LCP abaixo de 1,5 s e CLS abaixo de 0,03 em 4G lento com CPU 4× ([plano](docs/plans/fase-5-dashboard.md)) |
| 6 | Segurança e LGPD (direitos do titular, *pentest*) | Em andamento ([plano](docs/plans/fase-6-seguranca-e-lgpd.md) aprovado em 30/12/2026): telas no Penpot (PR 0); fim da guarda, com a exclusão dos dados de saúde 30 dias depois de revogar o consentimento (PR 1); exportação dos dados em ZIP na API e no worker (PR 2) e na tela Privacidade (PR 3); exclusão da conta na API e no worker (PR 4) e na tela, com a página Conta excluída (PR 5); atividade da conta com filtros (PR 6) |
| 7 | Desempenho, observabilidade e infraestrutura (GitOps) | Planejada |
| 8 | Beta fechado e lançamento | Planejada |

Detalhes, tarefas e critérios de pronto de cada fase: [docs/06-planejamento-e-etapas.md](docs/06-planejamento-e-etapas.md).

## Como funciona

![Arquitetura do Health Body](docs/diagrams/health-body-arquitetura.svg)

1. O PDF vai **direto ao armazenamento** por URL pré-assinada; a API só orquestra.
2. Um **worker** valida, passa antivírus, extrai o texto (OCR se preciso) e remove a identificação.
3. O modelo de linguagem **extrai e explica**; **regras determinísticas decidem** status e pontuação.
4. O dashboard mostra a evolução por data, a pontuação por categoria e os insights, sempre ligados às evidências.

Sequência completa: [docs/diagrams/health-body-envio-ao-insight.svg](docs/diagrams/health-body-envio-ao-insight.svg).

## Stack de referência

| Camada | Tecnologia |
|---|---|
| Web | Next.js, React, TypeScript, Tailwind CSS, shadcn/ui, Recharts |
| API | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic |
| Jobs | Celery + Redis |
| Dados | PostgreSQL 16 (Row-Level Security), armazenamento S3-compatível com chave por usuário |
| IA | Provedor de LLM por interface (Azure OpenAI em Data Zone EUA, ADR 0008), pypdf, pdfplumber, pypdfium2 e Tesseract |
| Segurança | argon2id, MFA TOTP, JWT curto com refresh rotativo, CSP estrita, ClamAV, gitleaks, CodeQL, Trivy |
| Design | Penpot (self-hosted) + MCP, tokens exportados para CSS/Tailwind |
| Infra | Docker, Terraform, Kubernetes, Argo CD, OpenTelemetry e Datadog |

Justificativas e alternativas: [docs/02-arquitetura.md](docs/02-arquitetura.md) e [docs/adr](docs/adr).

## Estrutura

```
apps/        web (Next.js) · api (FastAPI) · worker (Celery)
packages/    contratos OpenAPI e tipos
catalog/     catálogo de analitos (sinônimos, unidades, faixas)
design/      tokens e exports do Penpot
infra/       terraform · k8s · argocd
tests/       PDFs sintéticos e testes e2e
docs/        documentação, ADRs e diagramas
```
Árvore completa e convenções: [docs/07-estrutura-do-projeto.md](docs/07-estrutura-do-projeto.md).

## Como rodar (ambiente local)

**Para usar o app no computador** (criar conta, entrar, enviar laudos sintéticos): [docs/como-testar-localmente.md](docs/como-testar-localmente.md). Resumo: `cp .env.example .env`, `make install`, `make up-av migrate`, `make dev` e abrir http://localhost:3000; `make smoke` confere o caminho inteiro.

Pré-requisitos: Docker com Compose.

```bash
cp .env.example .env     # valores de desenvolvimento
make up                  # PostgreSQL, Redis, SeaweedFS (S3) e Mailpit, e prepara os buckets
make up-av               # o mesmo, com o antivírus ClamAV (cerca de 1 GB de RAM)
make ps                  # estado dos serviços
make down                # para tudo
```

| Serviço | Endereço local |
|---|---|
| PostgreSQL | `127.0.0.1:5433` |
| Redis | `127.0.0.1:6379` |
| SeaweedFS (S3) | `127.0.0.1:8333` |
| Mailpit (e-mails de teste) | `http://127.0.0.1:8125` |
| ClamAV (só com `make up-av`) | `127.0.0.1:3311` |

Se o contexto padrão do Docker for o Docker Desktop e ele estiver parado, use `DOCKER_CONTEXT=default make up`. As portas diferem das padrão de propósito, para não colidir com um PostgreSQL local nem com o Penpot.

### Aplicativos

Pré-requisitos: Node.js 22.22.2 ou mais novo, [uv](https://docs.astral.sh/uv/) (instala o Python 3.12 sozinho) e Docker para o banco. Os testes da API precisam do PostgreSQL do `make up`; sem ele eles são ignorados, e no CI (`HB_REQUIRE_DB=1`) a ausência do banco faz o teste falhar.

```bash
make install     # npm ci no web, uv sync --frozen na API e no worker
make up db-init migrate   # sobe Postgres e Redis, cria os papéis hb_app/hb_migrator, aplica as migrações
make lint        # eslint, ruff
make typecheck   # tsc, mypy estrito
make test        # vitest, pytest, tokens e laudos sintéticos
```

| App | Rodar localmente | Endereço |
|---|---|---|
| Web | `cd apps/web && npm run dev` | `http://localhost:3000` |
| API | `make -C apps/api run` (usa o `.env` da raiz) | `http://localhost:8000/health`, `/ready` e `/docs` |
| Worker | `cd apps/worker && uv run celery -A health_body_worker.celery_app worker -B -l info` | precisa do Redis do `make up` |
| Os três juntos | `make dev` (logs no mesmo terminal, Ctrl+C para os três) | web na 3000, API na 8000 |

Laudos sintéticos para testes: `make fixtures` gera 36 PDFs fictícios de cinco layouts, com gabarito em JSON, em `tests/fixtures/pdfs/`; `make fixtures-scanned` gera as versões escaneadas (fora do git).

O CI (`.github/workflows`) roda lint, tipos, testes e build dos três apps, a checagem de tokens e de laudos sintéticos, gitleaks, CodeQL e Trivy. O Dependabot abre PRs semanais de atualização. Versões e motivos: [ADR 0005](docs/adr/0005-versoes-e-ferramentas.md).

## Design

O design system e as telas são feitos no **[Penpot](https://penpot.app)** (open source, *self-hosted*), conectado ao Kiro por MCP. Projeto **Health Body**, arquivo **Health Body - Design System e Telas**. Tokens e assets exportados ficam em [`design/`](design/). Decisão: [ADR 0004](docs/adr/0004-penpot-como-ferramenta-de-design.md).

Andamento (tarefas 0.8 e 0.9):

| Item | Estado |
|------|--------|
| Tokens: `core` (77), `semantic-light` e `semantic-dark` (28 cada), temas Claro e Escuro | Pronto |
| Tela Resumo (dashboard) desktop: nota geral, categorias, gráfico de LDL com faixa de referência, insights e últimos resultados | Pronto |
| Tela Login desktop | Pronto |
| Tela Documentos desktop: área de envio e lista com laboratório e estados concluído, processando, revisar e falhou | Pronto |
| Tela Exames desktop: filtros, resumo por estado, lista por categoria com faixa de referência e mini-gráfico | Pronto |
| Tela Detalhe do analito (LDL) desktop: evolução com troca de laboratório, explicação, faixas do laudo e histórico | Pronto |
| Tela Tendências desktop: evolução da nota, mudanças desde a última coleta, atenção à direção e comparação de analitos | Pronto |
| Telas mobile (390 × 844): Login, Resumo, Exames, Detalhe do analito, Documentos e Tendências, com barra de abas e botão central de envio | Pronto |
| Protótipos clicáveis: fluxos "Fluxo principal · Desktop" e "Fluxo principal · Mobile", começando no Login | Pronto |
| Telas desktop de Cadastro (data de nascimento com idade mínima de 18 anos, força da senha e consentimento LGPD para dados de saúde), MFA (código de 6 dígitos) e Revisão assistida (laudo com trecho destacado, confiança da leitura e confirmação valor a valor) | Pronto |
| Página Fundamentos: paletas, contraste dos pares semânticos nos dois temas (todos ≥ 4,5:1), tipografia, espaçamento, raio e sombra | Pronto |
| Página Componentes: Button (Type × State), Status Chip, Input, Checkbox, Nav Item, Segment, List Row e Category Tile, com variantes de estado | Pronto |
| Tema escuro conferido; ícones e textos ligados a tokens para trocar de tema | Pronto |
| Selos de status das telas trocados por instâncias do componente Status Chip; hover no protótipo desktop (menu lateral e "Enviar exames") | Pronto |
| Telas mobile de Cadastro, MFA e Revisão assistida, ligadas ao protótipo | Pronto |
| Tokens para o código: `design/tokens/` (CSS variables e Tailwind v4), `make tokens` e `make tokens-check` no CI | Pronto |
| Usar os tokens no `apps/web` (`src/app/globals.css`) | Pronto |
| Fase 1, desktop e mobile: verificar e-mail (aguardando, confirmado, link inválido), esqueci a senha (pedido, "enviado" igual exista a conta ou não, nova senha com força), ativar MFA (QR, chave, 3 etapas, 10 códigos de recuperação), usar código de recuperação, erro de login e bloqueio progressivo | Pronto |
| Fase 1, desktop e mobile: Perfil de saúde, Segurança (senha, MFA, dispositivos) e Privacidade (consentimentos com revogação em diálogo ou folha, exportar e excluir dados, atividade da conta) | Pronto |
| Protótipos da Fase 1: fluxos Cadastro e confirmação de e-mail, Recuperar senha, Ativar verificação em duas etapas, Perfil e privacidade e Estados de erro do login | Pronto |
| MFA convite (desktop e mobile): "Proteja sua conta" depois do login sem MFA | Pronto |
| Fase 2, desktop e mobile: Documentos / Enviando (cada arquivo na fila, enviando com progresso, verificando, guardado, já enviado, recusado com o motivo, falhou com tentar de novo; espaço usado), Vazio, Envio bloqueado (consentimento revogado) e Excluir | Pronto |

Direção visual: cartões em grade (*bento*), números grandes, selos de status sempre com ícone e texto, fonte Plus Jakarta Sans, verde-azulado como cor da marca. Dados de exemplo fictícios.

## Documentação

| Documento | Conteúdo |
|---|---|
| [01 · Visão e requisitos](docs/01-visao-e-requisitos.md) | Produto, requisitos funcionais e não funcionais, riscos |
| [02 · Arquitetura](docs/02-arquitetura.md) | Componentes, fluxos, stack e desempenho |
| [03 · Modelo de dados](docs/03-modelo-de-dados.md) | Tabelas, RLS e convenções |
| [04 · Pipeline de IA](docs/04-pipeline-de-ia.md) | Extração, status, pontuação, insights e guardrails |
| [05 · Segurança e privacidade](docs/05-seguranca-e-privacidade.md) | Ameaças, controles e LGPD |
| [06 · Planejamento e etapas](docs/06-planejamento-e-etapas.md) | Fases, tarefas, critérios de pronto e riscos |
| [07 · Estrutura do projeto](docs/07-estrutura-do-projeto.md) | Pastas, convenções e CI/CD |

## Segurança

Para reportar vulnerabilidades, veja [SECURITY.md](SECURITY.md). Nunca envie dados reais de saúde em issues ou PRs.

## Contribuindo

Veja [CONTRIBUTING.md](CONTRIBUTING.md). Toda mudança atualiza este README, a documentação e o [CHANGELOG](CHANGELOG.md).

## Licença

[Apache License 2.0](LICENSE). Os dados de exemplo são fictícios. A licença cobre o código; ela não concede direito sobre marcas nem sobre dados de pessoas.
