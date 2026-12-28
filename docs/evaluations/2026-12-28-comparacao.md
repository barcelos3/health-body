# Avaliação da leitura com o modelo real

Execução real em 28/12/2026, prompt `2026-12-v1`, API `2024-10-21`, recurso de testes (só laudos sintéticos). Conjuntos: texto (36 laudos), escaneado (36 laudos).
F1 por campo somando todos os laudos (`health_body_worker.evaluation`). Custo com os preços Data Zone de `pricing.py` (consultados em 2026-12-28); modelos de raciocínio com `reasoning_effort=low`.

| | gpt-4.1 · texto | gpt-4.1 · escaneado | gpt-4.1-mini · texto | gpt-4.1-mini · escaneado | gpt-4o · texto | gpt-4o · escaneado | gpt-5.6-sol · texto | gpt-5.6-sol · escaneado |
|---|---|---|---|---|---|---|---|---|
| F1 · Analito | 100.0% | 76.6% | 100.0% | 79.3% | 100.0% | 87.7% | 100.0% | 78.4% |
| F1 · Valor | 100.0% | 70.6% | 100.0% | 73.3% | 100.0% | 79.4% | 100.0% | 72.9% |
| F1 · Unidade | 100.0% | 53.9% | 99.8% | 58.4% | 100.0% | 66.2% | 100.0% | 54.9% |
| F1 · Faixa | 100.0% | 57.1% | 100.0% | 57.5% | 100.0% | 68.3% | 100.0% | 59.8% |
| F1 · Marcação | 99.8% | 73.8% | 99.6% | 75.1% | 99.8% | 84.6% | 100.0% | 76.4% |
| Precisão · Valor | 100.0% | 75.1% | 100.0% | 80.4% | 100.0% | 81.8% | 100.0% | 73.7% |
| Cobertura · Valor | 100.0% | 66.6% | 100.0% | 67.4% | 100.0% | 77.1% | 100.0% | 72.1% |
| Data da coleta certa | 100% | 94% | 100% | 92% | 100% | 100% | 100% | 100% |
| Laboratório certo | 100% | 50% | 89% | 42% | 100% | 50% | 100% | 50% |
| Resultados para revisão | 0.0% | 100.0% | 0.2% | 100.0% | 2.4% | 100.0% | 0.0% | 100.0% |
| Tokens por laudo (entrada / saída) | 1.452 / 939 | 1.697 / 1.016 | 1.452 / 809 | 1.786 / 913 | 1.452 / 839 | 1.575 / 788 | 1.451 / 674 | 1.623 / 1.098 |
| Custo por laudo (USD, Data Zone) | 0.0115 | 0.0127 | 0.0021 | 0.0024 | 0.0132 | 0.0130 | 0.0212 | 0.0313 |
| Tempo por laudo (s) | 5.0 | 9.3 | 6.9 | 11.1 | 4.2 | 8.5 | 7.2 | 18.2 |

F1 do valor por layout:

| Layout | gpt-4.1 · texto | gpt-4.1 · escaneado | gpt-4.1-mini · texto | gpt-4.1-mini · escaneado | gpt-4o · texto | gpt-4o · escaneado | gpt-5.6-sol · texto | gpt-5.6-sol · escaneado |
|---|---|---|---|---|---|---|---|---|
| aurora-sem-linhas | 100.0% | 33.4% | 100.0% | 38.2% | 100.0% | 58.2% | 100.0% | 34.0% |
| horizonte-blocos | 100.0% | 98.3% | 100.0% | 96.7% | 100.0% | 98.3% | 100.0% | 100.0% |
| labsaude-duas-colunas | 100.0% | 88.7% | 100.0% | 85.3% | 100.0% | 94.3% | 100.0% | 92.9% |
| pirilampo-pagina-por-exame | 100.0% | 81.4% | 100.0% | 84.5% | 100.0% | 85.3% | 100.0% | 90.2% |
| vida-clara-tabela | 100.0% | 86.4% | 100.0% | 86.6% | 100.0% | 83.4% | 100.0% | 86.6% |
| vida-clara-tabela-injecao | 100.0% | 85.7% | 100.0% | 90.0% | 100.0% | 90.0% | 100.0% | 90.0% |
