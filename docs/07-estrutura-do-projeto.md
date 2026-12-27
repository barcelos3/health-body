# 07 · Estrutura do Projeto

## Árvore de pastas

```
health-body/
├── README.md                  # visão, status e como rodar (mantido a cada mudança)
├── CHANGELOG.md               # histórico de mudanças por versão
├── CONTRIBUTING.md            # fluxo de trabalho, commits, checklist de PR
├── SECURITY.md                # como reportar vulnerabilidade
├── Makefile                   # atalhos: up, down, test, lint
├── docker-compose.yml         # PostgreSQL, Redis, SeaweedFS, ClamAV, Mailpit (dev)
├── .env.example               # variáveis de ambiente (sem segredos reais)
├── apps/
│   ├── web/                   # Next.js (interface e dashboard)
│   ├── api/                   # FastAPI (API, auth, regras de negócio)
│   └── worker/                # Celery (pipeline de IA)
├── packages/
│   └── contracts/             # OpenAPI e tipos gerados, compartilhados
├── catalog/                   # catálogo de analitos, sinônimos e faixas (versionado)
├── design/                    # tokens e exports do Penpot (o arquivo de design vive no Penpot)
├── infra/
│   ├── terraform/             # nuvem (rede, banco, armazenamento, KMS)
│   ├── k8s/                   # manifestos/Helm do app
│   └── argocd/                # Applications do Argo CD
├── tests/
│   ├── fixtures/pdfs/         # PDFs SINTÉTICOS de exemplo
│   └── e2e/                   # Playwright
├── scripts/                   # design/build_tokens.py (tokens) e synthetic/generate_lab_pdfs.py (laudos fictícios)
├── docs/
│   ├── 01..07-*.md            # documentação do projeto
│   ├── adr/                   # decisões de arquitetura
│   └── diagrams/              # SVGs animados (specs em diagrams-specs/)
└── .github/
    ├── workflows/             # CI de segurança e qualidade
    └── PULL_REQUEST_TEMPLATE.md
```

## Convenções

| Tema | Padrão |
|---|---|
| **Branches** | `main` protegida; trabalho em `feat/…`, `fix/…`, `docs/…`; merge por PR com revisão e CI verde |
| **Commits** | Conventional Commits (`feat:`, `fix:`, `docs:`, `chore:`, `refactor:`, `test:`) |
| **Versionamento** | SemVer; `CHANGELOG.md` atualizado a cada release |
| **Código** | Python: `ruff` + `mypy` (estrito) + `pytest`; TypeScript: `eslint` + `tsc --noEmit` + `vitest`; formatação automática |
| **API** | OpenAPI como contrato; tipos do frontend gerados a partir dele; versão na URL (`/v1`) |
| **Testes** | Pirâmide: unitário (regras, catálogo, score), integração (API + banco + SeaweedFS), e2e (Playwright); cobertura mínima 80% nas regras de negócio |
| **Design** | Design system e telas no Penpot; tokens exportados para `design/` e consumidos pelo `apps/web`; mudança de token entra por PR |
| **Dados de teste** | Apenas sintéticos; nunca PDFs reais |
| **Documentação** | Toda mudança de comportamento atualiza `README.md`, `docs/` e `CHANGELOG.md` no mesmo PR |

## Como o README é mantido

O `README.md` é parte do produto. Ele deve refletir, a cada PR:
1. a **fase atual** e a tabela de status das funcionalidades;
2. os **comandos reais** para rodar (testados);
3. as **decisões** que mudaram a stack ou a arquitetura (com link para a ADR);
4. o **CHANGELOG** da versão.

O checklist do PR (`.github/PULL_REQUEST_TEMPLATE.md`) exige essa atualização. As notas do vault em `Projetos/Health Body/` acompanham o mesmo ritmo.

## Fluxo de entrega (CI/CD)

1. **PR:** lint, testes, SAST (CodeQL), varredura de segredos (gitleaks), auditoria de dependências, build das imagens e varredura (Trivy).
2. **Merge em `main`:** build e push das imagens com tag do commit, assinatura, SBOM e atualização da tag no repositório de manifestos; Argo CD sincroniza o **staging**.
3. **Release:** tag SemVer; promoção para produção por PR de aprovação no repositório de manifestos.
4. **Rollback:** reverter o commit no repositório de manifestos; migrações compatíveis com a versão anterior (expandir, migrar, contrair).
