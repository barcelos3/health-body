# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e [SemVer](https://semver.org/lang/pt-BR/).

## [Não lançado]

### Adicionado
- Consentimentos, perfil de saúde, sessões e auditoria (PR 7 da Fase 1): `GET/POST /v1/me/consents`, `DELETE /v1/me/consents/{type}`, `GET/PUT /v1/me/profile`, `GET /v1/me/sessions`, `DELETE /v1/me/sessions/{id}` e `GET /v1/me/audit`. Aceite só na versão vigente, reaceite que encerra o registro antigo, revogação de dados de saúde que leva junto a de IA, bloqueia novas gravações e mantém os dados por 30 dias (data informada), termos não revogáveis sem excluir a conta. Data de nascimento cifrada presa ao usuário. Sessões sem IP nem User-Agent. Auditoria paginada e sem IP. 30 testes novos e 13 mutações manuais, todas detectadas.
- Recuperação de senha (PR 6 da Fase 1): `POST /v1/auth/password/forgot` e `/reset`. Resposta igual exista a conta ou não, link de 30 minutos e uso único (o pedido novo invalida o anterior), senha nova pela política do cadastro sem gastar o link se for recusada, revogação de todas as sessões, liberação do bloqueio de login, aviso "senha alterada" por e-mail e limites por IP e por endereço. 16 testes novos e 11 mutações manuais (uma equivalente, por redundância intencional).
- MFA TOTP (PR 5 da Fase 1): `POST /v1/auth/mfa/enroll`, `/activate`, `/verify`, `/recovery-codes` e `DELETE /v1/auth/mfa`. Segredo cifrado com AES-256-GCM preso ao usuário (`HB_DATA_ENCRYPTION_KEY`), cada código TOTP aceito uma só vez (último passo gravado de forma atômica), 10 códigos de recuperação de uso único guardados com hash, limite de 5 erros de código em 10 min por usuário (`429 mfa_locked`), desativação com senha e segundo fator. O login de quem tem MFA só cria sessão depois do código. 24 testes novos e 9 mutações manuais, todas detectadas.
- Login, sessão e limites (PR 4 da Fase 1): `POST /v1/auth/login`, `/refresh`, `/logout`, `/logout-all` e `GET /v1/me`. JWT de acesso de 10 min, refresh opaco rotativo em cookie HttpOnly/Secure/SameSite=Strict com detecção de reuso (revoga a sessão), limite ocioso de 14 dias e teto de 30, revogação conferida no banco a cada requisição, CSRF por cabeçalho e `Origin`. Limites no Redis: bloqueio progressivo da conta (igual para e-mail inexistente), limites por IP e por endereço de e-mail, `429` com `Retry-After` e `503` se o Redis cair. Resposta única para credencial inválida e conta bloqueada. Login com MFA devolve `mfa_required` (verificação no PR 5). 151 testes e 9 mutações manuais, todas detectadas. O CI ganhou o serviço Redis.
- Telas da Fase 1 no Penpot (PR 0 do plano), desktop e mobile: verificação de e-mail, recuperação de senha, ativação do MFA com códigos de recuperação, uso do código de recuperação, erro de login e bloqueio, Perfil de saúde, Segurança e Privacidade (incluindo a revogação de consentimento). Cinco fluxos novos no protótipo; elementos ligados aos tokens e selos como instâncias do componente.
- Cadastro e verificação de e-mail (PR 3 da Fase 1): `POST /v1/auth/register`, `/verify-email` e `/resend-verification`. Resposta idêntica exista a conta ou não (quem já tem conta recebe um aviso por e-mail), senha com mínimo de 12 caracteres e checagem de força (zxcvbn) e hash argon2id, dois consentimentos separados com a versão do texto, token de uso único com validade de 24 h e link com fragmento (`#token=`), envio por SMTP em segundo plano (Mailpit em desenvolvimento), IP guardado só como HMAC. Textos de consentimento em `catalog/consent/` como rascunho pendente de revisão jurídica. 94 testes, incluindo o envio real ao Mailpit no CI.
- Tabelas de identidade (PR 2 da Fase 1), migração `0002`: `users`, `profiles`, `consents`, `audit_logs`, `sessions`, `refresh_tokens`, `email_tokens` e `mfa_recovery_codes`, com RLS por usuário, privilégios mínimos para o `hb_app` (auditoria só acrescenta; consentimento só se revoga; usuário não é apagado pela API) e a função `auth_lookup_user` como única consulta por e-mail antes do login. Modelos SQLAlchemy em `models.py`, `alembic check` nos testes e 33 testes de isolamento contra o PostgreSQL real.
- Base da API para a Fase 1 (PR 1): conexão assíncrona com o PostgreSQL (SQLAlchemy 2.1, psycopg 3), Alembic com a migração `0001` (função `app_current_user_id()` das políticas de RLS), papéis `hb_migrator` (DDL) e `hb_app` (sem DDL, sem `BYPASSRLS`) criados por `infra/postgres/init/01-roles.sh`, `GET /ready`, erros em `application/problem+json` sem eco do valor enviado, logs JSON sem dados pessoais com `X-Request-ID`, e testes de RLS contra o PostgreSQL real. `make db-init` e `make migrate`.
- Licença Apache-2.0 (`LICENSE`, `NOTICE`) e campo de licença nos três apps.
- Plano da Fase 1 (identidade e cadastro): `docs/plans/fase-1-identidade-e-cadastro.md`, com as decisões D1 a D4 tomadas, desenho de sessão, MFA, RLS e limites, 11 PRs e critérios de pronto.
- Esqueleto dos três apps: `apps/web` (Next.js 16, React 19, Tailwind v4 com os tokens do design system, componente `StatusChip`, Vitest), `apps/api` (FastAPI com `GET /health`, ruff, mypy estrito, pytest) e `apps/worker` (Celery com Redis, tarefa `health_body.ping`).
- `make install`, `lint`, `typecheck`, `test`, `fixtures` e `fixtures-check`.
- CI: workflow `ci.yml` (web, api, worker, laudos sintéticos e Trivy), `codeql.yml` (JS/TS, Python e Actions) e Dependabot (npm, uv, GitHub Actions, docker compose).
- Gerador de laudos sintéticos `scripts/synthetic/generate_lab_pdfs.py` e 5 laudos fictícios com gabarito em `tests/fixtures/pdfs/`.
- ADR 0005: versões fixas e ferramentas de build.
- Tokens para o código: `design/tokens/health-body.tokens.json` (exportado do Penpot), `tokens.css` e `tailwind.css` gerados por `scripts/design/build_tokens.py`; alvos `make tokens` e `make tokens-check`; workflow `design.yml` que confere saídas e contraste AA.
- Design no Penpot: telas mobile de Cadastro, MFA e Revisão assistida; hover no protótipo desktop; selos de status das telas como instâncias do componente.
- Design no Penpot: telas de Cadastro, MFA e Revisão assistida; páginas Fundamentos e Componentes (8 conjuntos de variantes); ligações do protótipo para cadastro, MFA e revisão.
- Design no Penpot: telas mobile (Login, Resumo, Exames, Detalhe do analito, Documentos, Tendências) e protótipos clicáveis desktop e mobile, com transições de 200 ms (fade) e deslize para telas de detalhe.
- Design no Penpot: telas desktop de Exames, Detalhe do analito (LDL) e Tendências; coluna Laboratório em Documentos; requisito RF-15 (laboratório de origem visível e faixa de referência por laudo).
- Design no Penpot: tokens com temas Claro e Escuro e telas desktop de Resumo (dashboard), Login e Documentos (envio e lista com estados de processamento), com dados fictícios.
- Design: Penpot como ferramenta de design (ADR 0004), pasta `design/`, tarefas 0.7 a 0.10 no planejamento (design system base, telas-chave e exportação de tokens) e seção Design no README.
- Documentação inicial do projeto: visão e requisitos, arquitetura, modelo de dados, pipeline de IA, segurança e privacidade, planejamento em 9 fases e estrutura do projeto (`docs/01` a `docs/07`).
- Três ADRs: stack e arquitetura, IA híbrida (regras decidem, modelo explica) e armazenamento com criptografia por usuário.
- Diagramas animados de arquitetura e do fluxo do envio do PDF ao insight (`docs/diagrams`).
- Estrutura de pastas do monorepo (`apps/`, `packages/`, `catalog/`, `infra/`, `tests/`, `scripts/`).
- Infraestrutura local por `docker compose` (PostgreSQL, Redis, MinIO, ClamAV, Mailpit) e `Makefile`.
- CI de varredura de segredos (gitleaks), `SECURITY.md`, `CONTRIBUTING.md` e template de PR.

### Alterado
- ADRs 0001 a 0005 aceitas (24/12/2026). Fase 0 concluída; `main` protegida (PR obrigatório com CI verde, sem force push).
- Ações oficiais do GitHub atualizadas (checkout v7, setup-python v7); `HB_REDIS_URL` no `.env.example`.
- Token `color.text.muted` do tema claro passa de `ink.500` para o novo `ink.550` (#5F6C80): 4,9:1 sobre `bg.subtle`, antes 4,3:1, abaixo do mínimo AA.
- Ícones e textos das telas passam a usar tokens, para o tema escuro funcionar; dados de exemplo do Resumo alinhados às demais telas (coleta 12 dez 2026, Laboratório Vida Clara).
- Portas padrão do ambiente local: PostgreSQL 5433, console do MinIO 9101 e Mailpit 8125, para não colidir com um PostgreSQL local nem com o Penpot (9001 e 8025).
- Fase 0 passa a 1,5 semana e o MVP a cerca de 20 semanas.
