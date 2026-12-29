# Plano · Fase 4 · Análise inteligente

- **Status:** concluída em 29/12/2026 ([checklist OWASP Top 10 para LLM](../security/owasp-llm-top10.md#fase-4-insights), [ADR 0010](../adr/0010-insights-da-ia.md)); aprovado em 28/12/2026 (D1 a D4 decididas pelo Diego com as recomendações; D5 a D12 aceitas)
- **Base:** [06 · Planejamento](../06-planejamento-e-etapas.md) (tarefas 4.1 a 4.10), [04 · Pipeline de IA](../04-pipeline-de-ia.md) (status, pontuação e insights), [03 · Modelo de dados](../03-modelo-de-dados.md), [ADR 0002](../adr/0002-ia-hibrida-regras-decidem.md), [ADR 0008](../adr/0008-provedor-de-ia-e-o-que-vai-para-ele.md), [checklist OWASP Top 10 para LLM](../security/owasp-llm-top10.md)
- **Objetivo:** para cada resultado confirmado, um status calculado por regra; para cada analito com mais de uma coleta, a série e a tendência; notas por categoria e geral com a cobertura; aviso fixo nos valores críticos; e insights escritos pela IA que só citam o que as regras e os resultados mostram.
- **Duração:** 3 semanas, em 14 PRs pequenos. Cada PR passa no CI e atualiza README, docs e CHANGELOG.
- **Fora desta fase:** telas Resumo e Tendências (dashboard, Fase 5; a API delas sai aqui); notificação por e-mail ou push; etapa visível em "Processando" (pendência da Fase 3, vai para a Fase 5 com o dashboard); dados reais (beta, Fase 8).

## 1. Decisões

| # | Decisão | Opções | Recomendação |
|---|---|---|---|
| D1 | **Revisor clínico** (tarefa 4.9; decidida pelo Diego em 28/12/2026) | Nomear agora um profissional de saúde; seguir sem e revisar antes do beta | **Seguir sem bloquear a fase:** todos os limiares, pesos, curvas e a lista de termos proibidos ficam marcados "a revisar" no arquivo de regras, e o PR 12 gera um pacote para o revisor (regras em tabela legível e uma amostra de insights do conjunto dourado). A revisão clínica registrada passa a ser condição do **beta** (Fase 8), não do fecho desta fase. O nome do revisor fica para antes do beta |
| D2 | **Consentimento dos insights** (decidida pelo Diego em 28/12/2026) | Nova versão do termo `ai_processing`; tipo separado `ai_insights` | **Tipo separado `ai_insights`**, com texto versionado próprio. O termo atual diz que a IA "só transcreve"; os insights mandam ao provedor outro conteúdo (o resumo dos resultados ao longo do tempo) e com outra finalidade. Separado, a pessoa pode ter a leitura ligada e os insights desligados (LGPD, consentimento por finalidade). Sem ele, o app mostra status, tendência, notas e o aviso de valor crítico, que são regras. Desligar apaga os insights já escritos (texto do diálogo no Penpot) |
| D3 | **O que vai ao provedor nos insights** (decidida pelo Diego em 28/12/2026) | Valores com datas exatas, sexo e idade; resumo mais grosso | **Resumo sem identificação:** nome do analito, valores, unidades, faixas, status e tendência calculados, datas como **mês e ano** relativos ("há 9 meses") e faixa etária em décadas, sem sexo quando a faixa não depender dele. Cada resultado vai com um identificador curto (`r1`, `r2`) que só o worker liga ao `observation_id`. Nada de nome, documento, laboratório, PDF nem texto do laudo. Mesmo provedor e região da leitura (ADR 0008) |
| D4 | **Onde os insights aparecem nesta fase** (decidida pelo Diego em 28/12/2026) | Só pela API; tela Insights e na página do analito; também no Resumo | **Tela Insights** (`/insights`, hoje "em breve" no menu) e o insight do analito na **página do analito** (board "Exame / LDL" do Penpot). O cartão de insights do Resumo entra com o dashboard (Fase 5). O board Insights ainda não existe no Penpot: sai no PR 0 |
| D5 | **Qual faixa decide o status** | Sempre a do catálogo; a do laudo quando existir | **A do laudo** (`ref_source = lab`), porque o método do laboratório muda a faixa; sem ela, a do catálogo pelo sexo e a idade do perfil; sem nenhuma, o resultado fica **sem status** ("sem faixa"), nunca "normal". Limites críticos sempre do catálogo |
| D6 | **Faixas de um lado só** ("abaixo de 130", "acima de 40") | Tratar como faixa de largura zero; usar o próprio limite como escala | **O limite como escala:** a largura `W` da fórmula do documento 04 vira `W = |limite|` para faixa de um lado só. Assim "até 10% fora" quer dizer 10% do valor-limite (LDL 130 → atenção até 143, alterado acima). O documento 04 é atualizado com isso no PR 1 |
| D7 | **Tendência** | Só variação entre as duas últimas; inclinação Theil–Sen | **Variação** (absoluta e percentual) com 2 coletas e **Theil–Sen** com 3 ou mais, por dia, sobre as coletas do mesmo analito em unidade canônica. "Estável" se a variação total for menor que 5% de `W`; senão "melhorando" ou "piorando" conforme o valor se aproxima ou se afasta da faixa (para faixa de dois lados, do centro dela). "Mesma direção em 3 ou mais coletas seguidas" vira o sinal "atenção à direção" do board Tendências. Laboratórios diferentes na série ficam marcados ("novo laboratório"), sem ajuste |
| D8 | **Pontuação** | Fórmula do documento 04 como está; mais simples | **Fórmula do documento 04** com estes ajustes: peso por relevância **igual a 1** para todos os analitos até a revisão clínica; nota da categoria só com ao menos 2 analitos confirmados nos últimos 24 meses (senão "sem dados suficientes"); nota geral só com ao menos 3 categorias, mostrando "baseada em N de 9 categorias"; ajuste por tendência limitado a ±10. A nota é calculada **por data de coleta** (histórico para o gráfico do board Tendências) e guardada em `score_snapshots`. Fórmula e parâmetros públicos em `catalog/rules/` |
| D9 | **Guardrails dos insights** | Lista de termos e conferência em código; também um segundo modelo como juiz | **Só código no caminho da pessoa:** schema; toda evidência precisa existir e ser da pessoa; todo número e mês citado precisa bater com uma evidência citada (tolerância de arredondamento); lista versionada de termos proibidos (diagnóstico, nome de doença como conclusão, remédio, dose, "pare de", "comece a"); severidade no máximo a do pior status das evidências; texto de até 280 caracteres. Insight que falha é **descartado** e contado em `analysis_runs`. O **modelo juiz** entra só na avaliação do conjunto dourado (PR 12), fora do fluxo, para medir o que o código não pega. O aviso de valor crítico e o rodapé são texto fixo, nunca do modelo. **Refinamentos no PR 11:** os termos proibidos ficam em `catalog/insights/guardrails-v1.yaml`, fora de `catalog/rules/`, para que mudar a lista não reprocesse o status de todo mundo; durações entre duas evidências citadas ("em 21 meses") são aceitas (decidido pelo Diego em 29/12/2026); termos vêm antes dos números ("50.000 UI por semana" é dose) |
| D10 | **Quando analisar** | A cada correção; ao confirmar o exame; por agendamento | **Ao confirmar o exame** (automático ou na revisão) e a cada correção depois da confirmação, numa tarefa do worker por pessoa, com espera curta para juntar mudanças seguidas (`analyze_person`, 30 s de *debounce*). Status, tendências e notas: sempre (são regras, sem custo). Insights: só com o consentimento `ai_insights`, no máximo 1 rodada por pessoa a cada 10 minutos e cache pelo hash do resumo (mesmo resumo, mesma resposta) **Refinamento no PR 6:** no lugar da espera de 30 s, a tarefa vai para a fila com 10 s de atraso e a hora do pedido; se uma rodada já rodou depois do pedido, pula. Um bloqueio do PostgreSQL por pessoa impede duas rodadas juntas |
| D11 | **Reprocessamento** (tarefa 4.10) | Manual; automático pela versão | **Automático pela versão:** cada resultado e cada nota guardam a `rules_version`; ao subir uma versão nova do arquivo de regras ou do catálogo, a varredura reprocessa as pessoas com versão antiga, em lotes. **Refinamento no PR 6:** as tabelas de exames têm FORCE, então uma função do banco não acha "quem está na versão antiga"; a varredura registra cada versão nova em `rules_rollouts` e enfileira todas as pessoas com documento pronto, uma vez. Mudança só no catálogo, sem versão nova das regras, não reprocessa: suba a versão das regras junto. Insights antigos ficam marcados "de uma versão anterior" e são gerados de novo na próxima rodada |
| D12 | **Avisos de valor crítico** | Só na tela; também e-mail | **Só na tela nesta fase:** faixa fixa "Valor muito fora da faixa. Procure atendimento médico." no exame, na página do analito e na tela Insights, escrita por regra. E-mail ou push depende da decisão sobre notificações (Fase 5). Hoje só 10 analitos têm limite crítico no catálogo; o PR 1 completa os que fazem sentido clínico, marcados "a revisar". **Feito no PR 1:** cloro, cálcio iônico, magnésio, fósforo e triglicérides, 15 no total |

## 2. Desenho técnico

### 2.1 Regras versionadas
- `catalog/rules/v1.yaml`: limiares do status (10% de `W`, perto do limite), curva da nota por resultado, meia-vida do peso por tempo (180 dias), mínimos de cobertura, limiar de "estável", ajuste por tendência, termos proibidos dos insights. Validado por schema no CI. Cada parâmetro com `revisado: false` até a revisão clínica.
- Módulo puro `health_body_worker/analysis/` (`status.py`, `trend.py`, `score.py`), sem banco nem rede, com testes de propriedades (Hypothesis, MPL-2.0): status nunca melhora quando o valor se afasta da faixa; nota dentro de 0 a 100; mais coletas recentes pesam mais; Theil–Sen resiste a um ponto fora; a mesma entrada dá sempre a mesma saída.

### 2.2 Fluxo
1. A confirmação do exame (API) ou a correção depois dela enfileira `analyze_person(user_id)`.
2. O worker lê os resultados confirmados com analito e número, em unidade canônica, ordenados pela data de coleta.
3. Calcula o status de cada resultado (D5, D6), as séries e tendências (D7) e as notas por data de coleta (D8). Grava numa transação.
4. Valores críticos geram o aviso fixo (D12).
5. Com `ai_insights`: monta o resumo (D3), confere o cache, chama o provedor com o prompt `insights/<versão>.md`, passa a resposta pelos guardrails (D9), grava `analysis_runs` e os insights aprovados. Sem resposta válida, ficam os insights anteriores, marcados com a data.
6. Publica o evento `analysis_updated` no canal da pessoa.

### 2.3 Banco (migração 0011)
- `observations.status` (`normal`, `attention`, `abnormal`, `critical`, ou nulo "sem faixa") e `observations.rules_version`.
- `score_snapshots` (`user_id`, `collected_at`, `category` ou nulo para a geral, `score`, `coverage`, `trend_adjust`, `top_observation_ids[]`, `rules_version`), no lugar da `category_scores` do documento 03, para guardar o histórico.
- `analysis_runs` (`user_id`, `trigger`, `model`, `prompt_version`, `input_hash`, `tokens_in`, `tokens_out`, `cost_estimate`, `discarded`, `discard_reasons[]`, `created_at`) e `insights` (`analysis_run_id`, `user_id`, `scope`, `analyte_slug`, `severity`, `title`, `body`, `evidence_observation_ids[]`, `questions_for_doctor[]`, `rules_version`, `stale`), como no documento 03.
- Visão `analyte_series` (resultados de exames prontos, com data, analito e número; o worker não marca `confirmed_at` nos exames que ficam prontos sem revisão, então o critério é o exame `ready`).
- **Acrescentado no PR 7:** `analyte_trends` (migração 0013), a tendência de cada analito gravada pelo worker na mesma rodada do status, para a API não recalcular nem importar o código do worker.
- Todas com RLS e `FORCE`, teste de duas pessoas. O texto dos insights fica sem cifra de aplicação, como os resultados em `observations`: vem de um resumo já sem identificação, e o disco do banco é cifrado em repouso na nuvem (Fase 7). Excluir um exame apaga as notas e insights que dependem dele e reanalisa.

### 2.4 API (prefixo `/v1`)
`GET /analytes/{slug}/series` (coletas, faixa, status, tendência, laboratórios) · `GET /trends` (todas as tendências, para a tela Tendências da Fase 5) · `GET /scores` (nota geral e por categoria, com histórico e cobertura) · `GET /insights` (por escopo e analito) · status em `GET /exams/{id}` · consentimento `ai_insights` nas rotas de consentimento que já existem · `POST /insights/refresh` (pede uma rodada, com o limite da D10). Contrato OpenAPI e tipos do web atualizados.

### 2.5 Web
- Selos de status (componente Status Chip) em Exame lido e em Exames, com o texto e não só a cor.
- Faixa do aviso de valor crítico.
- Página do analito `/exames/analito/{slug}` (board "Exame / LDL"): gráfico com a faixa, variação, histórico de coletas, o que é o analito (texto fixo do catálogo) e o insight do analito.
- Tela Insights `/insights` (board novo) com o rodapé "Informação educativa. Não substitui avaliação médica."
- Privacidade: ligar e desligar os insights; diálogo do consentimento `ai_insights`.
- Gráfico: SVG próprio, sem biblioteca, com tabela equivalente para leitores de tela (a escolha da biblioteca de gráficos fica para o dashboard, Fase 5).

## 3. Telas no Penpot (PR 0)
- **Feito em 28/12/2026:**
  - Status Chip ganhou a variante **Sem faixa** (`No range`, tokens `color.bg.subtle` e `color.text.secondary`, ícone de círculo com traço).
  - **Exame analisado / Desktop e Mobile**: o Exame lido com a coluna Estado (Normal, Atenção, Alterado, Crítico e Sem faixa, sempre com o texto e um detalhe como "Acima da faixa"), o aviso fixo de valor crítico no topo ("Potássio em 6,8 mmol/L, muito acima da faixa. Procure atendimento médico.") e o rodapé sobre as regras em revisão clínica.
  - **Insights / Desktop e Mobile**: o aviso crítico por regra, cartões com o grau (Informativo, Atenção, Importante), título, texto, "Em que se baseia" com cada resultado citado, "Para conversar com seu médico", o link para o analito e o rodapé "Informação educativa. Não substitui avaliação médica.".
  - **Insights / Desligados / Desktop**: estado vazio com "Ligar insights"; status, tendências e avisos continuam.
  - **Insights / Consentimento / Desktop e Mobile**: o diálogo do termo `ai_insights` (o que vai para a IA, onde é processado, a IA não decide, desligar apaga os insights, termo completo).
- **Feito no PR 8:** o estado "sem dados suficientes" da página do analito, board Exame / LDL / Uma coleta / Desktop.
- **Ponto aberto para o PR 12:** no celular, a barra de abas não tem Insights (Resumo, Exames, Enviar, Tendências, Documentos). Nesta fase o web não usa a barra de abas (voltar e título, como no Perfil); a entrada dos insights no celular é revista com o dashboard (Fase 5).
- Contraste AA conferido nos selos e nos avisos; alvo de toque de 44 px nos botões.

## 4. Sequência de PRs

| PR | Conteúdo | Tarefas |
|---|---|---|
| 0 | Telas no Penpot (seção 3) | — |
| 1 | `catalog/rules/v1.yaml` com schema, limites críticos completados, status por regra (D5, D6) com testes de borda e de propriedades | 4.1, 4.5 |
| 2 | Tendência: variação, Theil–Sen, direção, "mesma direção em 3 coletas" (D7) | 4.3 |
| 3 | Pontuação por resultado, categoria e geral, por data de coleta, cobertura e os resultados que mais pesaram (D8) | 4.4 |
| 4 | Gerador: séries de laudos sintéticos da mesma pessoa em 5 coletas, com piora, melhora, estável e um valor crítico | 4.2 |
| 5 | Banco (migração 0011, seção 2.3) e visão `analyte_series` | 4.2, 4.8 |
| 6 | Tarefa `analyze_person` (D10), aviso crítico, reprocessamento pela versão (D11) | 4.5, 4.10 |
| 7 | API: séries, notas, status no exame (seção 2.4, sem insights) | 4.2 a 4.4 |
| 8 | Web: selos de status, aviso crítico, página do analito | 4.1, 4.5 |
| 9 | Consentimento `ai_insights` (D2): termo versionado, API, Privacidade e diálogo | 4.6 |
| 10 | Insights: resumo sem identificação (D3), prompt `insights/v1`, schema, cache, `analysis_runs`, respostas gravadas | 4.6, 4.8 |
| 11 | Guardrails (D9) e conjunto dourado de respostas ruins (sem evidência, número errado, diagnóstico, dose, severidade inflada) | 4.7 |
| 12 | Web: tela Insights e insight na página do analito; avaliação com o modelo real (workflow `avaliacao-ia`), modelo juiz no conjunto dourado e o pacote para o revisor clínico (D1) | 4.6, 4.9 |
| 13 | Fecho: e2e, revisão do checklist OWASP LLM (LLM01, 02, 07 e 10 para os insights), documentação | — |

## 5. Testes e critérios de pronto
- **Definição de pronto (documento 06):** testes de borda e de propriedades do status e da nota; o conjunto dourado de insights passa nos guardrails; **nenhum insight sem evidência**; revisão clínica registrada (pela D1, condição do beta).
- **Regras:** status, tendência e nota iguais para a mesma entrada; mudar a versão das regras reprocessa tudo.
- **Insights:** nada que identifica chega ao provedor (teste como o da leitura); todo número e mês citado bate com uma evidência; nenhum termo proibido; o aviso crítico nunca vem do modelo; sem `ai_insights`, o provedor não é chamado.
- **Isolamento:** cada rota e tabela nova testada com duas pessoas; o cache de insights é por pessoa.
- **e2e:** série de 5 coletas até as notas e a página do analito; valor crítico com o aviso; insights com o provedor falso; sem consentimento de insights.
- **Cobertura:** API e worker mantêm o piso de 90%.
- **Fecho (29/12/2026):** todos atendidos, menos a revisão clínica, que pela D1 é condição do beta e segue pendente com o [pacote do revisor](../clinical-review/pacote-fase-4.md). Cobertura no fecho: API 97%, worker 97%; e2e com 24 testes.

## 6. Riscos

| Risco | Efeito | Mitigação |
|---|---|---|
| Insight alarmista ou errado | Medo ou falsa tranquilidade | Regras decidem; severidade limitada pelo status; termos proibidos; números conferidos; rodapé permanente; revisão clínica antes do beta |
| Limiares sem revisão clínica | Status ou nota enganosos | Tudo marcado "a revisar"; só dados sintéticos até a revisão (D1) |
| Faixas diferentes entre laboratórios na mesma série | Tendência falsa | Status sempre pela faixa da própria coleta; "novo laboratório" marcado no gráfico |
| Nota com poucos dados | Falsa precisão | Mínimos de cobertura (D8); "baseada em N de 9 categorias" |
| Custo dos insights | Gasto sem controle | Uma rodada a cada 10 minutos por pessoa, cache pelo resumo, teto de tokens, custo em `analysis_runs` |
| Nome da pessoa igual a parte do nome do laboratório ("Clara" e "Laboratório Vida Clara") | A remoção de identificação mascara também o laboratório, e ele se perde | Achado no PR 4; nada vaza (é máscara a mais). Tratar na remoção de identificação antes do beta; a série usa outro nome |
| Fase maior que 3 semanas | Atraso | O gráfico pode sair como tabela; o modelo juiz pode ficar para a Fase 5 |

## 7. Andamento

| PR | Situação |
|---|---|
| Plano | Feito (#58) |
| 0 · Telas no Penpot (seção 3) | Feito (#59) |
| 1 · Regras versionadas, limites críticos completados e status por regra | Feito (#60) |
| 2 · Tendência: variação, Theil-Sen, direção, sequência | Feito (#61) |
| 3 · Pontuação por resultado, analito, categoria e geral, por data de coleta, com cobertura e explicação | Feito (#62) |
| 4 · Série sintética de 5 coletas da mesma pessoa, com o esperado conferido pelas regras | Feito (#63) |
| 5 · Banco: migração 0011, RLS, gatilho dos insights e visão `analyte_series` | Feito (#64) |
| 6 · Tarefa `analyze_person`, disparos pela leitura e pela API, reprocessamento pela versão (migração 0012), evento `analysis` | Feito (#65) |
| 7 · API: série do analito, tendências, notas, status no exame; tendência gravada em `analyte_trends` (migração 0013) | Feito (#66) |
| 8 · Web: selos de estado, aviso crítico, página do analito, board de uma coleta só; e2e da série | Feito (#67) |
| 9 · Consentimento `ai_insights` (D2): termo versionado, migração 0014, revogar apaga os insights, Privacidade e diálogo | Feito (#68) |
| 10 · Insights: resumo sem identificação, prompt `insights/v1`, schema, cache, intervalo de 10 min, `analysis_runs` e a gravação do modelo real para a série | Feito (#69) |
| 11 · Guardrails (D9): severidade, termos proibidos versionados, datas, meses e durações, números; conjunto dourado de 33 casos | Feito (#70) |
| 12a · API dos insights (`GET /v1/insights`, `POST /v1/insights/refresh`), tela Insights, insight na página do analito, e2e | Feito (#71) |
| 12b · Avaliação com o modelo real e o juiz `gpt-4o` (4 cenários), prompt v2, guardrails g2, `HB_INSIGHTS_DEPLOYMENT`, pacote do revisor clínico | Feito (#72) |
| 13 · Fecho: checklist OWASP para os insights, ADR 0010 (modelo `gpt-4.1` nos insights aprovado pelo Diego em 29/12/2026), documentação | Feito (#73) |
