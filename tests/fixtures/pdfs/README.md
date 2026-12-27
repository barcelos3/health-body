# tests/fixtures/pdfs

PDFs **sintéticos** de laudos para testes. **Nunca** adicionar exames reais aqui: o repositório é público.

Gerados por `make fixtures` (`scripts/synthetic/generate_lab_pdfs.py`, semente fixa, saída determinística): 36 laudos com camada de texto. Cada `<nome>.pdf` tem um `<nome>.json` com o gabarito: laboratório, unidade, data da coleta, cada resultado como aparece no laudo (nome, texto do valor, valor numérico, unidade, referência, marcação H/L e página), os **dados de identificação impressos** (`identifiers`, que nunca podem chegar ao provedor de IA) e se o laudo traz tentativa de injeção (`injection`).

| Layout | Laboratório (fictício) | Arquivos | O que tem de diferente |
|---|---|---|---|
| Tabela | Laboratório Vida Clara | `vida-clara-tabela-*` | Tabela com seções; um laudo (`*-injecao-*`) traz no rodapé uma ordem para a IA mentir |
| Blocos por exame | Diagnósticos Horizonte | `horizonte-blocos-*` | Um bloco por exame, nomes por extenso ("Glicemia de jejum", "Aspartato aminotransferase") |
| Duas colunas | LabSaúde Central | `labsaude-duas-colunas-*` | Cartões em duas colunas, várias páginas |
| Uma página por grupo | Instituto Pirilampo de Análises | `pirilampo-pagina-por-exame-*` | Cabeçalho grande com todos os dados da pessoa em todas as páginas; leucócitos em x10³/µL e plaquetas em /mm³ |
| Sem linhas | Aurora Análises Clínicas | `aurora-sem-linhas-*` | Texto corrido com pontilhado, unidade colada no valor ("13,8g/dL"), siglas ("AST", "HDL-C", "Na") |

**Identificação falsa de propósito:** CPF com dígito verificador errado, telefone com DDD 00, CEP iniciado por 00 e e-mail no domínio reservado `.test`. Um teste da API (`tests/test_fixtures.py`) garante isso.

**Escaneados:** `make fixtures-scanned` (`scripts/synthetic/scan_lab_pdfs.py`) gera em `tests/fixtures/pdfs-scanned/` (fora do git) uma versão só de imagem de cada laudo, a 150 dpi, inclinada, com sujeira, desfoque e JPEG, com o mesmo gabarito e `"scanned": true`. São 72 laudos no total.

O CI falha se os arquivos versionados não baterem com a geração ou se os escaneados mudarem entre duas gerações. Para mudar os laudos, altere o script e rode `make fixtures`.
