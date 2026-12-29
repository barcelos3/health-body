# scripts

Utilitários de desenvolvimento.

| Script | O que faz | Como rodar |
|---|---|---|
| `design/build_tokens.py` | Gera `design/tokens/tokens.css` e `tailwind.css` a partir dos tokens do Penpot e confere contraste AA | `make tokens` / `make tokens-check` |
| `synthetic/generate_lab_pdfs.py` | Gera 36 laudos laboratoriais fictícios em PDF (5 layouts) com gabarito em JSON em `tests/fixtures/pdfs/` e a série de 5 coletas da mesma pessoa em `tests/fixtures/series/` | `make fixtures` / `make fixtures-check` |
| `synthetic/scan_lab_pdfs.py` | Gera a versão escaneada (só imagem) de cada laudo em `tests/fixtures/pdfs-scanned/`, fora do git | `make fixtures-scanned` / `make fixtures-check` |

Nada aqui usa dados reais. O repositório é público.
