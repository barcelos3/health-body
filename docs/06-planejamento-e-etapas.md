# 06 · Planejamento e Etapas

Estimativas em **semanas de esforço de uma pessoa** (dedicação integral). Com dedicação parcial, multiplique pelo fator de tempo disponível. O total do MVP é de cerca de **20 semanas**, mais 2 a 4 de folga para o que for descoberto no caminho.

## Visão geral das fases

| Fase | Nome | Semanas | Resultado |
|---|---|---|---|
| 0 | Fundação | 1,5 | Repositório, ambiente local, CI de segurança, documentação e **design system base no Penpot** (documentação e ambiente de design concluídos) |
| 1 | Identidade e cadastro | 2 | Usuário se cadastra, valida e-mail, entra com MFA e dá consentimentos |
| 2 | Armazenamento e envio de PDFs | 2 | Espaço privado por usuário, envio de vários PDFs, antivírus, lista e exclusão |
| 3 | Extração dos exames | 3 | PDF vira resultados estruturados, com revisão assistida |
| 4 | Análise inteligente | 3 | Status, tendência por data, pontuação e insights da IA |
| 5 | Dashboard | 2 | Painel com resumo, linha do tempo, gráficos e alertas |
| 6 | Segurança e LGPD | 2 | Endurecimento, direitos do titular, auditoria, *pentest* |
| 7 | Desempenho, observabilidade e infraestrutura | 2 | Produção em nuvem com GitOps, SLOs e testes de carga |
| 8 | Beta fechado e lançamento | 2 | Usuários reais convidados, ajustes e lançamento controlado |

```
F0 ─► F1 ─► F2 ─► F3 ─► F4 ─► F5 ─► F6 ─► F7 ─► F8
            │     └─ catálogo de analitos (em paralelo desde F2)
            └─ infraestrutura básica de nuvem (em paralelo desde F4)
```
**Caminho crítico:** F2 → F3 → F4. A qualidade da extração (F3) define a qualidade de tudo depois.

---

## Fase 0 · Fundação (1,5 semana)

**Objetivo:** ter o terreno pronto para construir com segurança e ritmo.

| # | Tarefa | Detalhe |
|---|---|---|
| 0.1 | Repositório e documentação | Repositório público, README, `docs/`, ADRs, vault |
| 0.2 | Ambiente local | `docker-compose` com PostgreSQL, Redis, MinIO (trocado pelo SeaweedFS na Fase 2), ClamAV, Mailpit; `make up` |
| 0.3 | Esqueleto dos apps | `apps/api` (FastAPI com `/health`), `apps/web` (Next.js), `apps/worker` (Celery) com lint, tipos e testes rodando. **Feito** (`make install lint typecheck test`) |
| 0.4 | CI | Lint, testes, gitleaks, CodeQL, Trivy, Dependabot; proteção da `main`. **Feito:** proteção da `main` ativa (PR obrigatório, checks do CI, CodeQL e gitleaks; sem force push) |
| 0.5 | Versões | Fixar versões das dependências após consulta às documentações oficiais; registrar em ADR. **Feito:** [ADR 0005](adr/0005-versoes-e-ferramentas.md) |
| 0.6 | Dados sintéticos | Gerador de PDFs de laudos fictícios (vários layouts) para os testes. **Feito:** `scripts/synthetic/generate_lab_pdfs.py`, 3 layouts e 5 laudos com gabarito; o layout escaneado (imagem) para o OCR entra na Fase 3 |
| 0.7 | Ambiente de design | Penpot local com MCP no Kiro, projeto e arquivo criados (**concluído em 24/12/2026**) |
| 0.8 | Design system base | No Penpot: tokens (cor, tipografia, espaçamento, raio, sombra) em camadas primitiva, semântica e componente; modo claro e escuro; componentes base (botão, campo, cartão, selo de status, gráfico) com todos os estados; contraste WCAG AA |
| 0.9 | Telas-chave | Cadastro, login e MFA, envio de PDFs, lista de documentos, dashboard (resumo, gráfico por analito, insights) em mobile e desktop; protótipo clicável do fluxo principal |
| 0.10 | Tokens para o código | Exportar os tokens para CSS variables e Tailwind em `design/` e validar no esqueleto do `apps/web`. **Feito:** `design/tokens/` gerado por `make tokens`, conferido no CI; compilação com Tailwind v4 testada. Ligado no `apps/web` (`src/app/globals.css`) |

**Definição de pronto:** `make up && make test` funciona do zero em máquina limpa; CI verde; nenhum segredo no repositório; ADRs 0001 a 0005 aceitas; design system base e telas-chave revisados no Penpot, com tokens exportados e usados pelo `apps/web`.
**Riscos:** excesso de ferramentas no início. Mitigação: começar com o mínimo e crescer por fase.

## Fase 1 · Identidade e cadastro (2 semanas)

**Objetivo:** usuário seguro e consentimento registrado.

| # | Tarefa | Detalhe |
|---|---|---|
| 1.1 | Modelo e migrações | `users`, `profiles`, `consents`, `audit_logs`; RLS base |
| 1.2 | Cadastro e verificação | `POST /v1/auth/register`, e-mail de verificação (Mailpit em dev), proteção contra enumeração de usuário |
| 1.3 | Login e sessão | argon2id; JWT curto; refresh rotativo com detecção de reuso; logout e revogação |
| 1.4 | MFA | TOTP com códigos de recuperação; ativação e desativação |
| 1.5 | Recuperação de senha | Token de uso único e curto |
| 1.6 | Consentimentos | Termos, dados de saúde e IA, versionados; tela de revogação |
| 1.7 | Perfil de saúde | Data de nascimento, sexo biológico, altura, peso |
| 1.8 | Telas | Cadastro, login, MFA, perfil, em Next.js com acessibilidade |
| 1.9 | Limites | *Rate limiting* e bloqueio progressivo por IP e conta |

**Andamento:** concluída em 27/12/2026 (PRs #11 a #28). API de identidade, telas de entrada e da conta no web, e2e com Playwright no CI e [checklist ASVS 5.0](security/asvs-5-autenticacao-e-sessao.md) dos capítulos V6 e V7 (os antigos V2 e V3). **Plano detalhado:** [Fase 1 · Identidade e cadastro](plans/fase-1-identidade-e-cadastro.md).
**Definição de pronto:** testes de autorização (usuário A não acessa dados do B) passando; testes de fluxo e2e do cadastro ao login com MFA; cabeçalhos de segurança verificados; ASVS V2 (autenticação) e V3 (sessão) conferidos.
**Riscos:** complexidade de sessão. Mitigação: seguir bibliotecas maduras e não inventar criptografia.

## Fase 2 · Armazenamento e envio de PDFs (2 semanas)

Plano detalhado: [`plans/fase-2-armazenamento-e-envio-de-pdfs.md`](plans/fase-2-armazenamento-e-envio-de-pdfs.md). Concluída em 27/12/2026; checklist ASVS 5.0 V5 em [`security/asvs-5-arquivos.md`](security/asvs-5-arquivos.md).

**Objetivo:** cada usuário tem um espaço privado e envia vários PDFs com segurança.

| # | Tarefa | Detalhe |
|---|---|---|
| 2.1 | Armazenamento | Bucket privado; prefixo por usuário; criptografia em repouso; chave por usuário (envelope) |
| 2.2 | Registro do envio | `POST /v1/documents` (nome, tamanho, SHA-256), cota por usuário, URL pré-assinada de 5 min |
| 2.3 | Envio direto | Componente de envio múltiplo com barra de progresso, retomada e cancelamento |
| 2.4 | Confirmação e fila | `POST /v1/documents/{id}/complete`, deduplicação por hash, enfileiramento |
| 2.5 | Validação e antivírus | Worker baixa em ambiente isolado, confere assinatura `%PDF`, tamanho, páginas, ClamAV |
| 2.6 | Progresso em tempo real | `processing_events` e SSE para o navegador |
| 2.7 | Gestão de arquivos | Lista, visualização segura (URL curta), download, exclusão (remove objeto e metadados) |
| 2.8 | Cotas e limites | Tamanho, quantidade, taxa de envio |

**Definição de pronto:** envio de 20 PDFs simultâneos sem passar binário pela API; arquivo de teste EICAR é rejeitado; URL pré-assinada expira; usuário B não acessa o objeto do A (teste automatizado); exclusão apaga objeto e linhas.
**Riscos:** PDFs maliciosos. Mitigação: validação, antivírus e contêiner sem rede e sem privilégios.

## Fase 3 · Extração dos exames (3 semanas)

Plano detalhado: [`plans/fase-3-extracao-dos-exames.md`](plans/fase-3-extracao-dos-exames.md) (aprovado em 27/12/2026, **concluída em 28/12/2026**; segurança da IA no [checklist OWASP Top 10 para LLM](security/owasp-llm-top10.md)).

**Objetivo:** transformar o PDF em resultados estruturados confiáveis.

| # | Tarefa | Detalhe |
|---|---|---|
| 3.1 | Catálogo de analitos | ~150 analitos mais comuns com sinônimos em português, LOINC, unidade canônica, faixas por sexo e idade, limites críticos, intervalo plausível |
| 3.2 | Extração de texto e tabelas | pdfplumber num subprocesso isolado; detecção de páginas só de imagem |
| 3.3 | OCR de fallback | pypdfium2 e Tesseract em português; nota de confiança; laudos sintéticos escaneados (PDF só de imagem, com ruído e inclinação) no gerador |
| 3.4 | Remoção de identificação | Regras e NER em português; testes com laudos sintéticos |
| 3.5 | Extração estruturada com LLM | Interface de provedor; JSON Schema; prompts versionados; nova tentativa e escalonamento de modelo |
| 3.6 | Normalização | Casamento com o catálogo, conversão de unidades, completar faixas |
| 3.7 | Validação de plausibilidade | Regras por analito; marcação de baixa confiança |
| 3.8 | Revisão assistida | Tela para confirmar ou corrigir valores com o PDF ao lado |
| 3.9 | Conjunto de avaliação | 60 ou mais PDFs sintéticos com gabarito; métrica F1 por campo na CI |
| 3.10 | Custos e cache | Cache por hash; limites de tokens; painel de custo por documento |

**Definição de pronto:** F1 ≥ 98% nos campos numéricos do conjunto sintético; 100% dos resultados de baixa confiança vão para revisão; nenhum dado de identificação chega ao provedor (teste automatizado); custo médio por documento medido.
**Riscos:** variedade de layouts de laboratórios. Mitigação: começar por 3 a 5 laboratórios comuns, crescer o conjunto de teste e manter a revisão assistida como rede de segurança.

## Fase 4 · Análise inteligente (3 semanas)

Plano detalhado: [`plans/fase-4-analise-inteligente.md`](plans/fase-4-analise-inteligente.md) (aprovado em 28/12/2026, **concluída em 29/12/2026**; insights na [ADR 0010](adr/0010-insights-da-ia.md) e no [checklist OWASP Top 10 para LLM](security/owasp-llm-top10.md#fase-4-insights); revisão clínica pendente, condição do beta, com o [pacote do revisor](clinical-review/pacote-fase-4.md)).

**Objetivo:** status, tendência por data, pontuação e insights.

| # | Tarefa | Detalhe |
|---|---|---|
| 4.1 | Status por regra | Normal, atenção, alterado, crítico; configuração versionada |
| 4.2 | Série temporal | Ordenação por data de coleta; visões `analyte_series` |
| 4.3 | Tendência | Variação, inclinação robusta (Theil–Sen), direção em relação à faixa |
| 4.4 | Pontuação | Nota por resultado, por categoria e geral; peso por tempo e cobertura |
| 4.5 | Alertas fixos | Valores críticos geram aviso "procure atendimento", por regra |
| 4.6 | Insights com IA | Prompt versionado, saída em JSON, evidências obrigatórias |
| 4.7 | Guardrails | Validador de evidência, conferência de números e datas, bloqueio de diagnóstico e prescrição |
| 4.8 | Trilha de auditoria da IA | `analysis_runs` com modelo, versão do prompt e hash da entrada |
| 4.9 | Revisão clínica | Profissional de saúde revisa limiares, pesos e amostras de insights |
| 4.10 | Reprocessamento | Reavaliar tudo quando o catálogo ou a fórmula mudar |

**Definição de pronto:** testes de borda e de propriedades do status e do score; conjunto dourado de insights passa nos guardrails; 0 insights sem evidência; revisão clínica registrada.
**Riscos:** insight alarmista ou incorreto. Mitigação: regras decidem, linguagem controlada, revisão humana e rodapé permanente.

## Fase 5 · Dashboard (2 semanas)

Plano detalhado: [`plans/fase-5-dashboard.md`](plans/fase-5-dashboard.md). Concluída em 30/12/2026: LCP entre 0,7 s e 1,4 s e CLS até 0,025 nas telas medidas, em 4G lento com CPU 4×; axe sem violação grave; caminho completo pelo teclado; relatório conferido com a API (resultado na seção 8 do plano).

**Objetivo:** painel que conta a história da saúde do usuário.

| # | Tarefa | Detalhe |
|---|---|---|
| 5.1 | Resumo | Pontuação geral e por categoria, cobertura, últimos exames |
| 5.2 | Linha do tempo | Exames por data com filtros |
| 5.3 | Gráfico por analito | Série temporal com faixa de referência sombreada e marcadores de status |
| 5.4 | Comparação | Dois períodos ou dois exames lado a lado |
| 5.5 | Insights e alertas | Cartões com evidências clicáveis |
| 5.6 | Estados vazios e carregamento | Esqueletos, mensagens claras quando faltam dados |
| 5.7 | Acessibilidade | Contraste, teclado, alternativa textual dos gráficos |
| 5.8 | Relatório | Exportação em PDF e JSON |
| 5.9 | Desempenho | Cache de leitura, carregamento tardio dos gráficos |

**Definição de pronto:** LCP < 2,5 s em 4G simulado; navegação por teclado completa; auditoria de acessibilidade sem erros críticos; relatório exportado confere com os dados.

## Fase 6 · Segurança e LGPD (2 semanas)

Plano detalhado: [`plans/fase-6-seguranca-e-lgpd.md`](plans/fase-6-seguranca-e-lgpd.md) (proposto em 30/12/2026, aguardando decisões).

**Objetivo:** estar pronto para dados reais.

| # | Tarefa | Detalhe |
|---|---|---|
| 6.1 | Direitos do titular | Exportação completa, exclusão com *crypto-shredding*, revogação de consentimentos |
| 6.2 | Auditoria visível | Tela com acessos e downloads |
| 6.3 | Endurecimento | CSP estrita, revisão de CORS, cookies, cabeçalhos, limites, SSRF |
| 6.4 | Revisão ASVS 2 | Checklist completo com evidências |
| 6.5 | Testes de segurança | DAST (ZAP), *pentest* externo ou interno, testes de autorização por objeto |
| 6.6 | Backups | Backup criptografado e **teste de restauração** documentado |
| 6.7 | Resposta a incidentes | Plano, contatos, simulação |
| 6.8 | Jurídico e regulatório | RIPD, política de privacidade, termos, enquadramento SaMD, contratos de operadores |

**Definição de pronto:** sem vulnerabilidades altas ou críticas abertas; restauração testada; RIPD e textos aprovados; encarregado nomeado.

## Fase 7 · Desempenho, observabilidade e infraestrutura (2 semanas)

**Objetivo:** produção estável, medida e reproduzível.

| # | Tarefa | Detalhe |
|---|---|---|
| 7.1 | Infraestrutura como código | Terraform: rede privada, banco gerenciado, armazenamento, KMS, Key Vault |
| 7.2 | GitOps | Helm, Argo CD, ambientes staging e produção, promoção por PR |
| 7.3 | Observabilidade | OpenTelemetry, painéis e monitores no Datadog, SLOs, alertas |
| 7.4 | Carga | Testes k6 (API, envio, dashboard); metas de [RNF](01-visao-e-requisitos.md#requisitos-não-funcionais) |
| 7.5 | Escala | Autoescala de API e workers por fila; limites de recursos |
| 7.6 | Custos | Orçamento e alerta de custo por serviço e por documento |
| 7.7 | Imagens | Mínimas, sem root, assinadas, com SBOM |

**Definição de pronto:** SLOs medidos por 1 semana em staging; teste de carga dentro das metas; *rollback* ensaiado; deploy de produção por Argo CD sem passo manual.

## Fase 8 · Beta fechado e lançamento (2 semanas)

**Objetivo:** validar com pessoas reais e lançar de forma controlada.

| # | Tarefa | Detalhe |
|---|---|---|
| 8.1 | Beta convidado | 10 a 30 usuários, com consentimento e canal de suporte |
| 8.2 | Métricas de produto | Taxa de extração correta, tempo de processamento, uso do dashboard, satisfação |
| 8.3 | Qualidade da extração | Registrar novos layouts e ampliar o catálogo |
| 8.4 | Correções | Backlog priorizado por impacto |
| 8.5 | Lançamento controlado | Abertura gradual, termos finais, suporte |
| 8.6 | Pendências do ASVS | MFA obrigatório para todas as contas (D1) e processo de suporte para quem perdeu o celular e os códigos de recuperação (D6) |

**Definição de pronto:** metas de qualidade atingidas no beta; zero incidente de privacidade; checklist de lançamento aprovado.

---

## Pós-MVP (roadmap)

| Item | Valor |
|---|---|
| Aplicativo móvel e notificações | Lembretes de novos exames e alertas |
| Integração com wearables | Cruzar exames com sono, atividade e frequência cardíaca |
| Dependentes e cuidador | Acompanhar a família com consentimento |
| Compartilhar com o médico | Link temporário somente leitura, relatório clínico |
| FHIR e portabilidade | Exportar e importar em padrão de interoperabilidade |
| Sugestão de exames e metas | Com validação clínica e regulatória |
| Modelo local para privacidade máxima | Extração e insights sem sair do ambiente |

## Backlog em épicos (referência)

`E1 Identidade` · `E2 Armazenamento` · `E3 Extração` · `E4 Análise` · `E5 Dashboard` · `E6 Segurança e LGPD` · `E7 Plataforma e observabilidade` · `E8 Qualidade e conjunto dourado` · `E9 Produto e beta`.

## Decisões pendentes

| Decisão | Opções | Quando |
|---|---|---|
| Licença do repositório | **Apache-2.0** (decidida em 24/12/2026) | Resolvida |
| Nuvem de produção | Azure (AKS ou Container Apps) ou outra | Fase 7 |
| Provedor de IA e região | **Azure OpenAI em Data Zone EUA** (decidida em 28/12/2026, [ADR 0008](adr/0008-provedor-de-ia-e-o-que-vai-para-ele.md); Brazil South não tem implantação regional paga por token). Para dados reais faltam o *Modified Abuse Monitoring* e a revisão jurídica da transferência para os EUA | Fase 3 e Fase 8 |
| IdP próprio ou gerenciado | **Própria**, atrás de interface; Keycloak como alternativa gratuita futura (decidida em 24/12/2026) | Resolvida |
| Revisor clínico | Profissional de saúde parceiro | Fase 4 |
| Nome de domínio e marca | — | Fase 7 |
| MFA obrigatório, senhas vazadas, duração da sessão e outras do ASVS | Recomendações D1 a D8 aceitas em 27/12/2026 ([`security/asvs-5-autenticacao-e-sessao.md`](security/asvs-5-autenticacao-e-sessao.md)). Faltam: MFA obrigatório (D1) e processo de suporte para quem perdeu celular e códigos (D6) | Fase 8 |
