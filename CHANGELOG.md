# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e [SemVer](https://semver.org/lang/pt-BR/).

## [Não lançado]

### Adicionado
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
- Portas padrão do ambiente local: PostgreSQL 5433, console do MinIO 9101 e Mailpit 8125, para não colidir com um PostgreSQL local nem com o Penpot (9001 e 8025).
- Fase 0 passa a 1,5 semana e o MVP a cerca de 20 semanas.
