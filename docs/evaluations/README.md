# Avaliações da leitura dos exames

Medição da leitura (texto ou OCR, remoção de identificação, extração por IA e normalização) contra o gabarito dos
laudos **sintéticos** (decisão D8 do [plano da Fase 3](../plans/fase-3-extracao-dos-exames.md)). Nenhum dado real.

## Como medir

| Onde | O quê | Como |
|---|---|---|
| CI, a cada PR | Respostas do modelo **gravadas** nos 36 laudos com texto (`tests/fixtures/llm/`), F1 por campo | `apps/worker/tests/test_evaluation.py` (falha se o valor, o analito, a unidade ou a faixa caírem de 98%) |
| Manual, a cada mudança de prompt ou de modelo | Modelo **real** nos 36 laudos com texto e nos 36 escaneados | Workflow **avaliacao-ia** (Actions, `workflow_dispatch`; segredos `HB_EVAL_LLM_ENDPOINT` e `HB_EVAL_LLM_API_KEY` no ambiente `avaliacao-ia`) ou `apps/worker/scripts/evaluate_llm.py` localmente (ver o README do worker) |

Métrica (`apps/worker/src/health_body_worker/evaluation.py`): precisão, cobertura e F1 por campo, somando todos os
laudos. Um resultado lido que não está no gabarito conta como erro (precisão); um do gabarito que não foi lido também
(cobertura). Na faixa, o rótulo ("VR:"), os parênteses e a unidade impressos junto não contam; na marcação, conta se o
resultado está marcado, não a direção (vários laudos marcam só com um asterisco, e a situação é decidida pelas regras
da Fase 4). Custo com os preços Data Zone de `pricing.py`.

## Resultados

| Data | Modelo | Laudos com texto: F1 do valor | Escaneados: F1 do valor | Custo por laudo (USD) | Relatório |
|---|---|---|---|---|---|
| 28/12/2026 | `gpt-4.1` (respostas gravadas) | 100% (494 de 494) | não medido | 0,0113 | `tests/fixtures/llm/2026-12-v1/` |
| 28/12/2026 | `gpt-4.1-mini` (real) | 100% | 74,2% | 0,0021 (texto), 0,0024 (escaneado) | [2026-12-28-gpt-4.1-mini.md](2026-12-28-gpt-4.1-mini.md) |

## O que a medição mostrou (28/12/2026)

- **Laudos com texto:** o `gpt-4.1-mini` cumpre a meta (valor, analito e faixa 100%, unidade 99,8%) por cerca de um
  quinto do custo do `gpt-4.1`. Erros reais: "mm³" no lugar de "/mm³" em 2 laudos (o valor vai para a revisão por
  unidade desconhecida), o laboratório não lido em 3 laudos de um layout e uma marcação errada.
- **Escaneados:** 74,2% no valor, abaixo da meta, e todos vão para a revisão (motivo `ocr`), como previsto na D7. O
  gargalo é o OCR, não o modelo: no layout com pontilhado entre o nome e o valor ("Ferritina ......"), o Tesseract
  devolve nomes ilegíveis e o F1 do valor cai para 35,9%; nos outros layouts fica entre 84% e 97%. O OCR também troca
  "µ" por "y", "p" ou "j" ("/yL"), o que derruba a unidade.
- **Modelos de raciocínio** (`gpt-5.6-sol`): funcionam com o adaptador (sem temperatura, `reasoning_effort=low`) e
  acertaram o laudo de teste, a US$ 0,0175 por laudo, oito vezes o `gpt-4.1-mini`.

## Pendências

- Comparação completa entre os modelos implantados no recurso de testes (`gpt-4.1`, `gpt-4.1-mini`, `gpt-4o`,
  `gpt-5.6-sol`) nos 72 laudos: cerca de US$ 3, aguardando autorização. Os candidatos da ADR 0008 (`gpt-5.4-mini`,
  `gpt-5.4`) não estão implantados nesse recurso.
- Melhorar o OCR dos escaneados (pré-processamento da imagem e troca das confusões conhecidas de "µ" na unidade) antes
  do beta; o resultado aparece aqui.
