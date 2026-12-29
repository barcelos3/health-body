# tests/fixtures/series

Série **sintética** de laudos da mesma pessoa em 5 coletas, para a análise da Fase 4 (status, tendência, pontuação e insights). **Nunca** adicionar exames reais aqui: o repositório é público.

Gerada por `make fixtures` (`scripts/synthetic/generate_lab_pdfs.py`, semente própria, saída determinística), junto com os laudos de `tests/fixtures/pdfs/`, que não mudam por causa dela.

- **Pessoa fictícia:** Teresa Nogueira Bastos, sexo F, nascida em 14/05/1987, com os mesmos documentos falsos de propósito dos outros laudos (CPF com dígito errado, DDD 00, CEP 00, e-mail `.test`).
- **Coletas:** 10/03/2025, 12/06/2025, 10/09/2025, 15/03/2026 e 12/12/2026 (as datas do Penpot). A 4ª é em outro laboratório (Diagnósticos Horizonte, fictício, aqui no mesmo layout de tabela, para o e2e ler pelo provedor falso); as outras no Laboratório Vida Clara.
- **Arquivos:** `serie-teresa-<n>-<data>.pdf` com o gabarito `.json` no formato de `tests/fixtures/pdfs/`, e `series.json` com os 18 analitos, os 5 valores de cada um e o que a análise deve achar com as regras v1 (`direction`, `streak`, `last_status`).
- **O que tem:** LDL, triglicérides e vitamina D piorando há 5 coletas; glicose, HbA1c, ferritina e TSH melhorando; HDL, hemoglobina, fígado, ureia, T4 livre e sódio estáveis; creatinina subindo dentro da faixa; leucócitos alterados e potássio crítico só na última coleta.

O teste `apps/worker/tests/test_series.py` confere que o esperado bate com as regras; mudou uma regra, mude o esperado no gerador e rode `make fixtures`. Os testes de identificação falsa (`apps/api/tests/test_fixtures.py`), de nomes do catálogo (`test_catalog.py`) e de remoção de identificação (`apps/worker/tests/test_deidentify.py`) também passam pela série.
