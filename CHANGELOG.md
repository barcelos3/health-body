# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e [SemVer](https://semver.org/lang/pt-BR/).

## [Não lançado]

### Adicionado
- Documentação inicial do projeto: visão e requisitos, arquitetura, modelo de dados, pipeline de IA, segurança e privacidade, planejamento em 9 fases e estrutura do projeto (`docs/01` a `docs/07`).
- Três ADRs: stack e arquitetura, IA híbrida (regras decidem, modelo explica) e armazenamento com criptografia por usuário.
- Diagramas animados de arquitetura e do fluxo do envio do PDF ao insight (`docs/diagrams`).
- Estrutura de pastas do monorepo (`apps/`, `packages/`, `catalog/`, `infra/`, `tests/`, `scripts/`).
- Infraestrutura local por `docker compose` (PostgreSQL, Redis, MinIO, ClamAV, Mailpit) e `Makefile`.
- CI de varredura de segredos (gitleaks), `SECURITY.md`, `CONTRIBUTING.md` e template de PR.
