# tests/fixtures/pdfs

PDFs **sintéticos** de laudos para testes. **Nunca** adicionar exames reais aqui: o repositório é público.

Gerados por `make fixtures` (`scripts/synthetic/generate_lab_pdfs.py`, semente fixa, saída determinística). Cada `<nome>.pdf` tem um `<nome>.json` com o gabarito: laboratório, unidade, data da coleta e cada resultado como aparece no laudo (texto do valor, valor numérico, unidade, referência, marcação H/L e página).

| Layout | Laboratório (fictício) | Arquivos |
|---|---|---|
| Tabela | Laboratório Vida Clara | `vida-clara-tabela-*` |
| Blocos por exame | Diagnósticos Horizonte | `horizonte-blocos-*` |
| Duas colunas, várias páginas | LabSaúde Central | `labsaude-duas-colunas-*` |

O CI falha se os arquivos versionados não baterem com a geração. Para mudar os laudos, altere o script e rode `make fixtures`.
