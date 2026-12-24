# scripts

Utilitários de desenvolvimento.

| Script | O que faz | Como rodar |
|---|---|---|
| `design/build_tokens.py` | Gera `design/tokens/tokens.css` e `tailwind.css` a partir dos tokens do Penpot e confere contraste AA | `make tokens` / `make tokens-check` |
| `synthetic/generate_lab_pdfs.py` | Gera laudos laboratoriais fictícios em PDF (3 layouts) com gabarito em JSON em `tests/fixtures/pdfs/` | `make fixtures` / `make fixtures-check` |

Nada aqui usa dados reais. O repositório é público.
