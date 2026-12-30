# catalog

Dados versionados que a aplicação lê. Mudanças aqui passam por PR com revisão.

- `consent/`: textos dos consentimentos, um arquivo por tipo e versão (Fase 1).
- `analytes/`: catálogo de analitos (Fase 3, tarefa 3.1).
- `rules/`: regras da análise, uma versão por arquivo (Fase 4).
- `insights/`: termos proibidos dos guardrails dos insights, uma versão por arquivo (Fase 4, PR 11; em vigor a `guardrails-v2.yaml`, do PR 12b). Separados das regras para que mudar a lista não reprocesse o status de todo mundo; a rodada grava a versão junto com a do prompt.

## Analitos (`analytes/`)

Um arquivo por categoria (`hemograma`, `glicose`, `lipidios`, `figado`, `rins`, `tireoide`, `vitaminas-minerais`, `inflamacao`, `eletrolitos`), com 60 analitos nesta fase (decisão D4 do [plano da Fase 3](../docs/plans/fase-3-extracao-dos-exames.md)). O objetivo é chegar a 150 antes do beta.

**Os valores clínicos (faixas, limites críticos e intervalos plausíveis) são de referência geral para adultos e estão marcados `clinical_review: pending` até a revisão do profissional de saúde (Fase 4).** Não use este catálogo como referência clínica.

| Campo | O que é |
|---|---|
| `slug` | Identificador estável (minúsculas e hífens). Nunca muda depois de publicado |
| `loinc` | Código LOINC. Os 60 foram conferidos na [API de LOINC da NLM](https://clinicaltables.nlm.nih.gov/apidoc/loinc/v3/doc.html) em 27/12/2026; o teste confere o dígito verificador |
| `name_pt`, `synonyms` | Nome principal e outros nomes usados nos laudos. Depois de normalizados (sem acento, minúsculas, só letras, números, `+` e `%`), nenhum nome pode servir para dois analitos |
| `canonical_unit`, `decimals` | Unidade em que o valor é guardado e comparado, e casas decimais de exibição |
| `units` | Unidades aceitas e a conversão para a canônica: um número (fator) ou `{factor, offset}`. A canônica precisa estar na lista com fator 1 |
| `percent_of` | Para o leucograma diferencial: o laudo pode trazer o valor em %, convertido pelo total de leucócitos |
| `reference` | Faixas por sexo (`F`, `M` ou os dois) e idade (a partir de 18 anos). Pode ter só `low` ou só `high` |
| `critical` | Limites críticos (opcional). Precisam ficar além da faixa de qualquer sexo e idade; o valor no limite já é crítico e gera o aviso fixo "Procure atendimento médico". 15 analitos têm |
| `plausible` | Intervalo fisicamente possível. Valor fora dele vai para revisão |

### Como mudar

1. Edite o YAML.
2. `cd apps/api && uv run pytest tests/test_catalog.py` valida o formato, os nomes, as unidades e os laudos sintéticos contra o catálogo.
3. `make catalog` carrega no banco local (o `make migrate` também carrega). Pode repetir: só grava o que mudou.
4. Remover um analito exige migração revisada: o script avisa e termina com erro em vez de apagar.

Os códigos LOINC vêm do LOINC (aviso de direitos autorais no [`NOTICE`](../NOTICE)).

## Regras (`rules/`)

Parâmetros da análise da Fase 4, um arquivo por versão (`v1.yaml`, `v2.yaml`...), validados por `health_body_api.rules`. Vale a versão mais nova; cada resultado e cada nota guardam a versão com que foram calculados, e uma versão nova faz o worker reprocessar tudo. **Marcadas `clinical_review: pending` até a revisão clínica (antes do beta).** Não mude uma versão já publicada: crie a próxima. Em vigor: `v2.yaml` (Fase 5, PR 2), igual à v1 mais `score.labels`, a palavra ao lado da nota (85 a 100 "Ótimo", 70 a 84 "Bom", 50 a 69 "Atenção", abaixo de 50 "Precisa de cuidado"; decisão D3 do plano da Fase 5, a revisar). Mudar só os rótulos também sobe a versão, então a varredura reanalisa todo mundo uma vez, sem mudar nenhuma nota.

| Campo | O que é |
|---|---|
| `status.abnormal_margin` | Fora da faixa por até esta fração da largura `W`: Atenção; por mais: Alterado |
| `status.near_limit_margin` | Dentro da faixa e a menos desta fração de `W` de um limite, com a tendência indo na direção dele: Atenção |
| `trend.stable_margin` | Variação no período menor que esta fração de `W`: Estável |
| `trend.step_flat_margin` | Passo entre duas coletas menor que esta fração de `W` não conta na sequência |
| `trend.streak_min` | Coletas seguidas na mesma direção para o sinal "atenção à direção" |
| `score.boundary`, `quarter`, `far`, `critical` | Nota do resultado logo fora da faixa, a 25% de `W` fora, a 100% de `W` fora e quando é crítico (dentro da faixa: 100) |
| `score.tau_days`, `window_days` | Peso por tempo `exp(−dias / tau_days)` e janela das coletas que entram |
| `score.min_analytes`, `min_categories` | Mínimo de analitos para a nota da categoria e de categorias para a nota geral |
| `score.trend_adjust_max` | Ajuste máximo da categoria pela tendência (para mais ou para menos) |
| `score.weights` | Peso de relevância clínica por analito (`slug: peso`); sem entrada, 1. Só slugs do catálogo |

As fórmulas estão em [`docs/04-pipeline-de-ia.md`](../docs/04-pipeline-de-ia.md). Para validar: `cd apps/api && uv run pytest tests/test_rules.py`.
