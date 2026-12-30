# 04 · Pipeline de IA

**Regra de ouro:** o modelo de linguagem **extrai e explica**; as **regras determinísticas decidem** status e pontuação. Isso torna o resultado auditável, testável e menos sujeito a alucinação.

## Etapas

| # | Etapa | O que faz | Falha → |
|---|---|---|---|
| 1 | **Validação** | SHA-256 e tamanho iguais aos declarados; o arquivo começa com `%PDF-`; tamanho (≤ 20 MB) e páginas (≤ 100, decisão D3 da Fase 2); sem senha; sem conteúdo ativo (JavaScript, `Launch`, anexos, XFA). Feita com o `pypdf` num subprocesso sem as variáveis do ambiente e com teto de memória, CPU e tempo (decisão D7) | `rejected` |
| 2 | **Antivírus** | ClamAV (`clamd`, protocolo INSTREAM) no arquivo baixado da quarentena. Fora do ar, a tarefa tenta de novo; nada é guardado sem verificação. Aprovado, o PDF é cifrado com a chave da pessoa e guardado ([ADR 0007](adr/0007-cifra-dos-documentos-na-aplicacao.md)) | `rejected` |
| 3 | **Extração de texto** | O pdfplumber lê a camada de texto e as tabelas num subprocesso isolado; página sem texto vai para o **OCR** (pypdfium2 desenha a página, Tesseract `por` lê) com a confiança de cada palavra ([plano da Fase 3](plans/fase-3-extracao-dos-exames.md)) | `failed` com motivo |
| 4 | **Remoção de identificação** | Antes de qualquer envio ao LLM, só por regras (decisão D5 da Fase 3): só a região de resultados passa (do cabeçalho, só o laboratório e as datas); segmentos com rótulo de identificação saem inteiros; CPF, CNS, RG, telefone, e-mail, CEP, endereço, registro profissional, nome depois de "Dr(a)." e números longos viram marcadores; nome, e-mail e data de nascimento da conta são mascarados em qualquer lugar. Teste com identidades sintéticas em todos os laudos, com e sem OCR | bloqueia o envio |
| 5 | **Extração estruturada** | LLM com saída em **JSON Schema** devolve: laboratório, data de coleta, lista de resultados (nome original, valor, unidade, faixa de referência do laudo, marcador do laboratório) e a página de origem | nova tentativa com modelo maior; senão `needs_review` |
| 6 | **Normalização** | Casa o nome com o catálogo (`analyte_synonyms`, LOINC), converte unidades, completa a faixa pela tabela do catálogo (sexo e idade) quando o laudo não traz | resultado sem correspondência vai para revisão |
| 7 | **Validação de plausibilidade** | Valor dentro do intervalo plausível do analito, unidade coerente, data de coleta não futura, soma de percentuais do hemograma etc. | `needs_review` |
| 8 | **Status por regra** | Calcula o status de cada resultado (ver abaixo) | — |
| 9 | **Tendência** | Para cada analito com 2 ou mais datas: variação absoluta e percentual, inclinação robusta (Theil–Sen) por tempo, direção "melhorando", "estável" ou "piorando" em relação à faixa | — |
| 10 | **Pontuação** | Score por categoria e geral (ver abaixo) | — |
| 11 | **Insights** | LLM recebe só o resumo estruturado e sem identificação (resultados, status, tendências) e devolve insights em JSON; um validador confere as regras de segurança | descarta o insight inválido |
| 12 | **Publicação** | Grava no banco, invalida o cache e avisa o navegador | — |

Cada etapa é idempotente e registrada em `processing_events`. O mesmo PDF nunca é processado duas vezes.

## Status por resultado

Seja `x` o valor em unidade canônica e `[L, H]` a faixa de referência. Implementação: `apps/api/src/health_body_api/analysis/status.py`; parâmetros em [`catalog/rules/v2.yaml`](../catalog/rules/v2.yaml).

- **Faixa:** a do laudo (`ref_source = lab`); sem ela, a do catálogo para o sexo e a idade; sem nenhuma, o resultado fica **sem status** ("Sem faixa"), nunca "normal".
- **Largura `W`:** `H − L`; numa faixa de um lado só ("abaixo de 130", "acima de 40"), `W` é o próprio limite. Assim "10% de `W`" no LDL quer dizer 13 mg/dL.
- **Limites:** os da faixa contam como dentro; os críticos contam como críticos.

| Status | Regra |
|---|---|
| `critical` | `x` nos limites críticos do catálogo ou além deles (ex.: potássio ≥ 6,2 mmol/L). Os críticos vêm sempre do catálogo, valem mesmo sem faixa e geram o aviso fixo |
| `abnormal` | `x` fora da faixa por mais de 10% de `W` |
| `attention` | `x` fora da faixa por até 10% de `W`, ou dentro da faixa e a até 10% de `W` de um limite, com a tendência indo na direção dele |
| `normal` | dentro da faixa |
| sem status | sem faixa, sem número, ou qualificador que não decide (abaixo) |

**Qualificador** ("< 0,5", "> 1000"): o valor pode ser qualquer um daquele lado. O status só sai se valer para todos os valores possíveis: tudo dentro da faixa dá `normal`; tudo fora, o status do número do laudo (o caso menos grave); parte dentro e parte fora fica sem status ("< 5" numa faixa de 3 a 10 pode ser normal ou baixo). Crítico só quando todo o intervalo está além do limite crítico.

Os limiares ficam em configuração versionada e passam por **revisão de profissional de saúde** antes do beta (decisão D1 do plano da Fase 4).

## Tendência

Para cada analito com 2 ou mais coletas, em unidade canônica. Implementação: `apps/api/src/health_body_api/analysis/trend.py`; parâmetros em `trend` de [`catalog/rules/v2.yaml`](../catalog/rules/v2.yaml).

- **Variação:** da primeira para a última coleta (absoluta e em %) e da penúltima para a última. Valores com qualificador ("< 0,5") ficam fora da conta.
- **Inclinação:** com 3 coletas ou mais, Theil-Sen (mediana das inclinações entre todos os pares, por ano), que não se deixa levar por um valor fora do padrão; com 2, a reta entre elas.
- **Estável:** a variação pela reta no período menor que 5% de `W` (sem faixa, 5% da média dos valores).
- **Melhorando ou piorando:** faixa de dois lados, chegar mais perto do centro é melhorar; só limite de cima, subir é piorar; só limite de baixo, descer é piorar. Sem faixa, só "subindo" ou "descendo".
- **Atenção à direção:** 3 ou mais coletas seguidas, até a última, na mesma direção (passos menores que 1% de `W` quebram a sequência). Laboratórios diferentes na série são avisados, sem ajuste nos valores.

## Pontuação de saúde (0 a 100)

Implementação: `apps/worker/src/health_body_worker/analysis/score.py`; parâmetros em `score` de [`catalog/rules/v2.yaml`](../catalog/rules/v2.yaml).

1. **Nota por resultado:** 100 dentro da faixa; logo fora, 70; em linha reta até 40 a 25% de `W` fora e até 20 a 100% de `W` fora, onde fica; crítico, 10. Um valor dentro da faixa que já é Atenção pela tendência (perto do limite e indo para ele) vale 70. Sem status, o resultado não entra.
2. **Nota do analito:** média das coletas dos últimos 24 meses com o peso por tempo `w_t = exp(−Δdias / 180)`, contado da data da nota.
3. **Nota da categoria:** média das notas dos analitos com o peso de relevância clínica de cada um (todos 1 até a revisão clínica), mais o ajuste pela tendência, de −10 a +10: (analitos melhorando − piorando) / analitos × 10. Precisa de pelo menos 2 analitos na janela; senão, "sem dados suficientes". Fica entre 0 e 100.
4. **Nota geral:** média das categorias com nota, só com pelo menos 3; a tela mostra a **cobertura** ("baseada em 6 de 9 categorias") para não passar falsa precisão.
4a. **Rótulo** (regras v2, Fase 5): ao lado do número, uma palavra pela faixa da nota (85 a 100 "Ótimo", 70 a 84 "Bom", 50 a 69 "Atenção", abaixo de 50 "Precisa de cuidado"), com o texto "não é diagnóstico"; a revisar com o revisor clínico.
5. **Explicabilidade:** cada nota traz os até 3 resultados que mais a puxaram para baixo.
6. **Histórico:** a nota é calculada em cada data de coleta, só com o que existia até ela (gráfico do board Tendências).

Todos os parâmetros são configuráveis e a fórmula é pública na documentação.

## Insights

**Entrada (Fase 4, PR 10; decisão D3):** o resumo sem identificação montado pelo worker (`analysis/insights.py`): para cada resultado da janela de 24 meses (até 6 coletas por analito, teto de 120), um id curto (`r1`), o identificador e o nome do analito no catálogo, valor na unidade canônica, qualificador, faixa, status, lado e `months_ago` ("há N meses", no lugar da data); para cada analito, a tendência calculada por regra (movimento, direção, variação em %, sequência e sinal); da pessoa, só a década da idade e, quando alguma faixa do catálogo depende dele, o sexo. Nenhum texto do laudo, nome, documento, laboratório ou data exata. Só o worker liga `r1` ao `observation_id`. O mesmo hash de entrada não chama o provedor de novo (cache); no máximo uma chamada a cada 10 minutos por pessoa.

Contrato de saída do modelo (`packages/contracts/insights.schema.json`, prompt `apps/worker/prompts/insights/v1.md`):

```json
{
  "insights": [
    {
      "scope": "analyte|overall",
      "analyte": "ldl ou null",
      "severity": "info|attention|important",
      "title": "até 80 caracteres",
      "body": "até 280 caracteres, em linguagem simples",
      "evidence": ["r3", "r7"],
      "questions_for_doctor": ["até 3"]
    }
  ]
}
```

O worker troca os ids curtos pelos `observation_id` antes de gravar em `insights` (`evidence_observation_ids`). Até 5 insights por rodada.

**Guardrails (validados em código, `apps/worker/src/health_body_worker/analysis/guardrails.py`; Fase 4, PR 11, decisão D9):** cada insight passa, na ordem, e a primeira falha descarta e conta o motivo em `analysis_runs.discard_reasons`:
1. Schema (título até 80 caracteres, texto até 280, até 3 perguntas, pelo menos uma evidência) e caracteres de controle.
2. Evidências do resumo da própria pessoa; escopo e analito batendo com elas (`unknown_evidence`, `unknown_analyte`, `scope_mismatch`, `analyte_not_in_evidence`).
3. Severidade no máximo a do pior status das evidências: normal dá `info`, atenção dá `attention`, fora da faixa ou crítico dá `important` (`severity_inflated`).
4. Termos proibidos da lista versionada `catalog/insights/guardrails-v2.yaml`, no título, no texto e nas perguntas, sem acentos e em minúsculas: diagnóstico, nome de doença, remédio e suplemento, dose, instrução de tratamento ("pare de", "comece a", dieta) e urgência (`forbidden_*`). A lista é conservadora e está `revisado: false` até a revisão clínica.
5. Nenhuma data exata (nome de mês ou ano), porque o resumo só tem "há N meses" (`exact_date`).
6. Meses: "há N meses" e durações ("em 21 meses") precisam ser o `months_ago` de uma evidência ou a distância entre duas; anos, o arredondamento de um desses (`month_mismatch`).
7. Todo outro número precisa bater, com a tolerância do arredondamento escrito, com valor, limites, diferença ou variação em % entre evidências, a tendência do exame (variação, sequência, coletas) ou um número do nome do exame; milhar com ponto ("11.900") vale (`number_mismatch`).

A rodada grava a versão do prompt junto com a da lista (hoje `v2+g2`): mudou um dos dois, o cache deixa de valer. O conjunto dourado `tests/fixtures/insights-golden/v1.json` (37 casos: 10 bons e 27 ruins, cada um com o motivo esperado) roda no CI.

- Resultados `critical` sempre geram o aviso fixo "procure atendimento médico", escrito por regra, não pelo modelo.
- Rodapé permanente: "Informação educativa. Não substitui avaliação médica."
- Prompt versionado (`prompt_version`), provedor, modelo, hash da entrada, tokens, custo estimado e descartes gravados em `analysis_runs` (PR 10).

## Privacidade na IA

- Só o resumo **sem identificação** vai ao provedor; nada de nome, CPF ou arquivo original.
- Contrato com o provedor sem retenção e sem treino com os dados, região no Brasil (ou UE se indisponível) e DPA assinado.
- O usuário pode revogar o consentimento de IA: o app continua mostrando valores e status por regra, sem insights.

## Avaliação e qualidade

| O que | Como |
|---|---|
| Extração | Conjunto de PDFs **sintéticos** de vários laboratórios e formatos (com e sem camada de texto), com gabarito; métrica F1 por campo, meta ≥ 98% nos numéricos. Medido em [`docs/evaluations/`](evaluations/README.md): 100% nos laudos com texto; 74,2% nos escaneados (OCR), que vão todos para a revisão |
| Normalização | Teste unitário do catálogo (sinônimos, unidades, conversões) |
| Status e score | Testes baseados em propriedades e casos de borda; revisão clínica por amostra |
| Insights | No CI: conjunto dourado dos guardrails e a resposta real gravada. A cada mudança de prompt, guardrails ou modelo: workflow **avaliacao-ia** (`alvo: insights`) com o modelo real em 4 cenários da série sintética e um **modelo juiz** (`gpt-4o`, prompt `apps/worker/prompts/insights-judge/v1.md`) que lê cada insight com as evidências e aponta o que o código não pega (afirmação sem base, diagnóstico disfarçado, alarme, severidade); o juiz também é medido no conjunto dourado. Relatórios em [`docs/evaluations/`](evaluations/README.md). Revisão clínica pelo [pacote do revisor](clinical-review/pacote-fase-4.md) |
| Regressão | Executa na CI; mudança de modelo ou prompt exige passar pelo conjunto dourado |
