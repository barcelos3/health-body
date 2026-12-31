# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e [SemVer](https://semver.org/lang/pt-BR/).

## [Não lançado]

### Adicionado
- Fase 6, PR 6 (D8): filtros na Atividade da conta. `GET /v1/me/audit` aceita `category` (acessos, documentos, privacidade, segurança) e `days`, e devolve o grupo de cada evento e o nome do PDF nos eventos de documento, exame e resultado. O envio de um laudo entra na atividade (`document_uploaded`). Em Privacidade, os grupos e o período da prancha do Penpot, com nomes em pt-BR para os eventos de documentos e exames.

### Adicionado
- Fase 6, PR 5 (D2): excluir a conta na tela. Em Privacidade, "Excluir conta e dados" abre o diálogo em dois passos do Penpot: o que é apagado e o que fica nos backups (com "Exportar meus dados antes"), depois a senha, o código da verificação em duas etapas (se ativa, ou um código de recuperação) e digitar EXCLUIR. Excluída, a tela vai para a página pública `/conta-excluida`. e2e desktop e celular, com axe.

### Corrigido
- Exportar no celular podia ficar em "Exportar meus dados" depois do pedido: a lista vinha antes de o pedido aparecer no banco (o commit das rotas autenticadas acontece depois da resposta; correção geral no PR 7). A tela agora usa o pedido devolvido. O diálogo de exclusão fecha antes de trocar de página (um modal aberto deixava a página seguinte sem cliques).

### Adicionado
- Fase 6, PR 4 (D2): exclusão da conta na API e no worker. `POST /v1/me/delete` pede a senha, o código da verificação em duas etapas (se ativa) e a palavra "EXCLUIR"; grava um recibo pseudônimo (`deletion_receipts`, migração 0017), destrói a chave da pessoa, apaga a conta com tudo em cascata, inclusive a atividade, e encerra as sessões. Depois, o worker apaga a pasta da pessoa nos buckets (`health_body.delete_account_objects`), os contadores dela somem do Redis e um e-mail confirma a exclusão.

### Adicionado
- Fase 6, PR 3 (D1): exportar os dados em Privacidade. "Exportar meus dados" pede a senha num diálogo, mostra "Preparando" e consulta a lista até ficar pronta; "Baixar exportação (ZIP)" usa o link de uso único; a expirada pede outra e a falha explica o motivo. "Relatório para a consulta (PDF)" leva a `/relatorio`. A atividade da conta nomeia o pedido e o download da exportação. e2e da exportação (desktop e celular, com axe).

### Corrigido
- O e-mail "Sua exportação está pronta" apontava para `/privacidade`; agora leva a `/perfil/privacidade`.

### Adicionado
- Fase 6, PR 2 (D1): exportação dos dados na API e no worker. `POST /v1/me/exports` pede com a senha (um por hora, um em andamento); o worker monta um ZIP com `dados.json` (formato em `packages/contracts/export.schema.json`), os PDFs originais e um `LEIA-ME.txt`, cifra com a chave da pessoa, guarda por 24 horas no bucket `hb-exports` e avisa por e-mail sem nenhum dado; o download é por link de uso único e fica na atividade da conta. A varredura apaga as vencidas e reenfileira as paradas. Migração 0016 (`exports`); o worker passa a ler as colunas sem segredo da conta, o perfil e a atividade, sempre da pessoa declarada.

### Adicionado
- Fase 6, PR 1 (D7): fim da guarda depois de revogar. Revogar o consentimento de saúde agenda a exclusão em 30 dias (migração 0015, `health_data_purges`); reaceitar cancela. A varredura do worker apaga documentos, arquivos, exames, resultados, notas, tendências, insights e os campos de saúde do perfil e grava `health_data_purged` na atividade da conta. Quem já tinha revogado entra na fila com a data da revogação mais 30 dias.

### Adicionado
- Fase 6, PR 0: pranchas do Penpot para exportar os dados (confirmar com a senha, preparando, pronta, expirada), excluir a conta (dois passos), conta excluída, atividade com filtros e a política de privacidade (rascunho), desktop e celular.

### Adicionado
- Plano da Fase 6 · Segurança e LGPD (`docs/plans/fase-6-seguranca-e-lgpd.md`): 10 decisões (D1 a D5 aprovadas com as recomendações; D6: o Diego, pessoa física, é controlador e encarregado), desenho técnico da exportação, da exclusão da conta e do fim da guarda depois de revogar, telas do Penpot e 13 PRs; diagramas da exportação e da exclusão.

### Adicionado
- Fase 5, PR 12 (D9): e2e de desempenho com LCP e CLS no Resumo, em Tendências e na página do analito, desktop e celular, em 4G lento com CPU 4×; link "Pular para o conteúdo" em todas as páginas; e2e só com teclado do Resumo ao analito; axe no relatório e em Exames filtrado no celular; o e2e do relatório confere as linhas com a API. **Fase 5 concluída.**

### Corrigido
- No celular, o "Sair da conta" era empurrado quando os dados chegavam (CLS 0,155); fechar "Comparar datas" ou a busca do celular perdia o foco; a tabela do relatório passava da largura no celular, e a área com rolagem não era alcançável pelo teclado.

### Adicionado
- Fase 5, PR 11 (D1): relatório para a consulta em `/relatorio`, uma folha A4 com nota, categorias, resultados da última coleta, sinais e insights, para imprimir ou salvar em PDF pelo navegador. Nada é gerado nem guardado no servidor. Link no fim do Resumo.

### Adicionado
- Fase 5, PR 10: filtros em Exames (fora da faixa, laboratório, período), guardados na URL (D10); a etapa da leitura (D12): o worker grava os eventos `extracting` e `analyzing`, a API devolve `step` nos documentos e `reading_step` no Resumo, Documentos mostra "etapa N de 5" e o Resumo, as 5 etapas, atualizando a cada 5 s durante a leitura.

### Corrigido
- Teste do Resumo "carregando e erro" que às vezes respondia antes de o pedido sair; teste do Resumo na API que mudava documentos das duas pessoas.

### Adicionado
- Fase 5, PR 9 (D4): busca nos exames e laudos da própria pessoa, no topo do desktop e por um botão no celular. Sugestões agrupadas (exames e laudos), sem acento nem maiúsculas, no padrão combobox (setas, Enter, Esc).

### Adicionado
- Fase 5, PR 8 (D11): em Tendências, "Comparar datas" (diálogo com De e Até entre as datas de coleta, prévia de quantos exames entram e a comparação no lugar de "Desde a última coleta") e "Comparar analitos" (até 4 exames da mesma unidade num gráfico, com tabela; unidades diferentes são explicadas, e escalas muito diferentes, avisadas).

### Adicionado
- Fase 5, PR 7: tela Tendências (`/tendencias`) com a evolução da nota geral e de 3 categorias (gráfico com tabela equivalente), "Desde a última coleta", "O que mudou" com filtros e "Atenção à direção"; estados de uma coleta só e sem coletas. Tendências ganhou link no menu e na barra de abas.

### Adicionado
- Fase 5, PR 6: Resumo em `/` (substitui a página inicial provisória), com `GET /v1/dashboard`: pontuação geral com rótulo e diferença, categorias, exame em destaque com gráfico, até 3 insights, resultados do último exame e os estados vazio, lendo o primeiro exame e carregando. No celular, "Olá, {nome}" com o dia da semana. A série sintética dos e2e foi para `e2e/series.ts`, usada pelas Fases 4 e 5.

### Adicionado
- Fase 5, PR 5 (D2): navegação no celular. Barra de abas fixa (Resumo, Exames, Tendências, Documentos e o botão central "Enviar exames"), avatar que abre o Perfil, "Voltar" só nas telas de dentro, levando à aba de origem. e2e `fase-5.spec.ts` no Pixel 7: abas, alvos de 48 px, axe, nada escondido atrás da barra, sem rolagem lateral.

### Adicionado
- Fase 5, PR 4: `GET /v1/compare` (duas datas de coleta, direção pela regra da tendência, mesmo código do worker), `GET /v1/analytes/mine` (exames da pessoa, para a busca e "Comparar analitos"; `GET /v1/analytes` segue sendo o catálogo) e os filtros `from`, `to`, `lab` e `out_of_range` em `GET /v1/exams`.

### Adicionado
- Fase 5, PR 3: `GET /v1/dashboard` (D7, D8), a tela Resumo numa ida: nota com rótulo e diferença, exame em destaque por regra, 3 primeiros insights, último exame com estado e direção, aviso crítico e documentos em leitura. Contrato OpenAPI e tipos do web atualizados.

### Adicionado
- Fase 5, PR 2 (D3): regras `catalog/rules/v2.yaml`, iguais à v1 mais `score.labels` (Ótimo, Bom, Atenção, Precisa de cuidado), com `ScoreRules.label_for` e validação da ordem. A versão nova reanalisa todo mundo uma vez; teste confere que v1 e v2 dão os mesmos estados e notas na série sintética. Pacote do revisor com os rótulos e uma pergunta aberta sobre eles.

### Alterado
- Fase 5, PR 1 (D6): `status.py` e `trend.py` passaram de `health_body_worker.analysis` para `health_body_api.analysis`, com os testes de propriedades (Hypothesis agora também na API). O worker importa de lá; nenhum comportamento muda.

### Adicionado
- Fase 5, PR 0: pranchas do Penpot para os estados do Resumo (vazio, lendo, carregando), Tendências (comparar datas, uma coleta só), busca, relatório A4, filtros em Exames e a etapa no "Processando"; sino ocultado nas pranchas (D5).

### Adicionado
- Plano da Fase 5 · Dashboard (`docs/plans/fase-5-dashboard.md`): 12 decisões (D1 a D4 decididas pelo Diego com as recomendações), desenho técnico, telas no Penpot e 13 PRs.

### Adicionado
- Fase 4, PR 13 (fecho da fase): [ADR 0010](docs/adr/0010-insights-da-ia.md) (resumo sem identificação, guardrails em código, juiz só na avaliação, `gpt-4.1` nos insights); [checklist OWASP Top 10 para LLM](docs/security/owasp-llm-top10.md#fase-4-insights) revisto para os insights (LLM01, 02, 04, 06, 07, 08 e 10). Plano da Fase 4 concluído; a revisão clínica segue pendente como condição do beta.

### Corrigido
- e2e da Fase 3 ("envio até Pronto"): espera de até 15 s pelo exame, que às vezes passava dos 5 s com os e2e em paralelo.

### Adicionado
- Fase 4, PR 12b: avaliação dos insights com o modelo real e um modelo juiz (`insights_evaluation.py`, `scripts/evaluate_insights.py`, prompt do juiz `prompts/insights-judge/v1.md`), em 4 cenários da série sintética; workflow `avaliacao-ia` com `alvo: insights`. Relatório de 29/12/2026 em `docs/evaluations/2026-12-29-insights.md`: `gpt-4.1` com 100% aprovados pelo juiz e `gpt-4.1-mini` com 85%. `HB_INSIGHTS_DEPLOYMENT` (modelo só dos insights; recomendado `gpt-4.1`). Pacote do revisor clínico `docs/clinical-review/pacote-fase-4.md`, gerado das regras, do catálogo, dos guardrails, do prompt e da gravação real, com teste de que está em dia.

### Alterado
- Prompt dos insights `v2`: de 1 a 6 evidências por insight (com a v1, um insight geral citava 14 e saía do schema). Gravação nova em `tests/fixtures/llm/insights-v2/` (a da v1 saiu).
- Guardrails `g2` (`catalog/insights/guardrails-v2.yaml`): "pode indicar", "indicando", "deficiência" e "carência", que o juiz apontou como diagnóstico disfarçado; meses citados valem como número solto. Conjunto dourado com 4 casos novos (37). A rodada grava `v2+g2`.

### Adicionado
- Fase 4, PR 12a: insights nas telas. API `GET /v1/insights` (todos ou por analito, com as evidências resolvidas, a base em coletas, quando foram atualizados, quando dá para atualizar e o aviso crítico) e `POST /v1/insights/refresh` (consentimento obrigatório e intervalo de 10 minutos, `429` com `Retry-After`). Web: tela `/insights` (Penpot Insights, Desligados e Consentimento), com os cartões de severidade, "Em que se baseia", perguntas para o médico, o aviso fixo de valor crítico e o rodapé; ligar e atualizar consultam de novo até a rodada terminar. Página do analito com "O que a IA notou". Item Insights do menu com link. e2e: ligar na tela até os insights escritos, axe, botão desligado no intervalo, a página do analito e o celular sem rolagem lateral.

### Adicionado
- Fase 4, PR 11: guardrails dos insights (`analysis/guardrails.py`; D9, tarefa 4.7). Cada insight passa por caracteres de controle, evidência do mesmo exame, severidade no máximo a do pior status das evidências, termos proibidos da lista versionada `catalog/insights/guardrails-v1.yaml` (diagnóstico, doença, remédio e suplemento, dose, instrução de tratamento, urgência), datas exatas, meses e durações entre evidências e números (com tolerância de arredondamento e milhar com ponto). A primeira falha descarta e conta o motivo. A rodada grava `v1+g1` (prompt e lista) e o cache depende dos dois. Conjunto dourado `tests/fixtures/insights-golden/v1.json` com 33 casos (9 bons, 24 ruins); a gravação real da série passa sem descartes. O worker declara `pyyaml`.

### Adicionado
- Fase 4, PR 10: geração dos insights no worker (`analysis/insights.py`; tarefas 4.6 e 4.8). Resumo sem identificação (D3): analito, valor, faixa, status e tendência, "há N meses" no lugar das datas, idade em décadas e sexo só quando a faixa do catálogo depende dele; ids curtos (`r1`) ligados aos resultados só no worker. Prompt versionado `prompts/insights/v1.md` e schema `packages/contracts/insights.schema.json`. Só com o consentimento `ai_insights`; cache pelo hash da entrada (desde o último aceite) e no máximo uma chamada a cada 10 minutos por pessoa (`HB_INSIGHTS_MIN_INTERVAL_SECONDS`), com nova rodada agendada depois do intervalo. `analysis_runs` guarda provedor, modelo, versão do prompt, hash, tokens, custo e descartes; sem resposta válida, ficam os insights anteriores. Ligar os insights pede uma análise (gatilho `consent`). Gravação do `gpt-4.1` para a série sintética (`scripts/record_insights.py`, `tests/fixtures/llm/insights-v1/`); `HB_LLM_RECORDINGS_DIR` aceita várias pastas separadas por ":". A conferência de números, meses, termos proibidos e severidade (D9) vem no PR 11, antes de qualquer tela.

### Adicionado
- Fase 4, PR 9: consentimento `ai_insights` (decisão D2), separado da leitura. Termo versionado `catalog/consent/ai_insights/2026-12-28.md` (rascunho, pendente de revisão jurídica); migração `0014` aceita o tipo; depende só de `health_data`. Revogar `ai_insights`, direto ou pela revogação dos dados de saúde, apaga os insights já escritos na mesma transação. Privacidade: linha Insights da IA, ligada pelo diálogo do Penpot Insights / Consentimento, e efeitos de cada revogação no diálogo. e2e: ligar e desligar em Privacidade, com axe.

### Alterado
- Privacidade: a linha do consentimento de leitura passou a se chamar "Leitura automática por IA" (a finalidade antiga, "Explicações geradas por IA", agora é a dos insights) e o diálogo de revogação dela diz o efeito real (PDFs novos ficam sem leitura).

### Adicionado
- Fase 4, PR 8: web do estado por regra. Selos de estado (com a variante Sem faixa) e o detalhe de cada resultado no exame pronto, aviso fixo de valor crítico no exame, na página do analito e "N valores críticos" na lista de exames. Página do analito `/exames/analito/{slug}` (board Exame / LDL): última coleta, gráfico em SVG próprio com a faixa e o laboratório novo, períodos, sinal de mesma direção, resumo do período e histórico; "sem dados suficientes" com uma coleta só. Penpot: board Exame / LDL / Uma coleta / Desktop. e2e `fase-4.spec.ts`: os 5 laudos da série passam pela pipeline de verdade até a página do analito e o aviso crítico, com axe e sem rolagem lateral no celular.

### Alterado
- Série sintética: a 4ª coleta (Diagnósticos Horizonte, fictício) agora usa o layout de tabela. O e2e lê a série com o provedor falso pelas colunas do texto, e o layout em blocos não sai assim; os 36 laudos da Fase 3, com os 5 layouts, não mudaram.

### Adicionado
- Fase 4, PR 7: API da análise. `GET /v1/analytes/{slug}/series` (coletas com faixa e status, e a tendência), `GET /v1/trends` (todas as tendências com o status da última coleta) e `GET /v1/scores` (nota atual com cobertura, categorias e os resultados que mais pesaram, e o histórico). Os exames trazem `status`, `status_side` e `status_reason` em cada resultado e `critical` no resumo. A tendência passa a ser gravada pelo worker em `analyte_trends` (migração `0013`), na mesma rodada do status. Contrato OpenAPI e tipos do web atualizados.

### Adicionado
- Fase 4, PR 6: tarefa `health_body.analyze_person` (`health_body_worker.analysis.run`). Grava status, lado e motivo de cada resultado, troca as notas por data e categoria, marca insights de versões anteriores e registra a rodada, numa transação com bloqueio por pessoa; pedidos seguidos viram uma rodada. Dispara quando a leitura termina pronta e quando a pessoa confirma um exame, corrige um resultado ou a data de um exame pronto ou exclui um documento pronto. Regras novas reanalisam todo mundo uma vez (migração `0012`: `rules_rollouts` e `analysis_users()`), o que também analisa os dados anteriores. O SSE de documentos repassa `event: analysis`.

### Corrigido
- Pontuação: o desempate das coletas no mesmo dia não tinha entrado no PR 3 (a ordem da entrada ainda mudava o status de "perto do limite"); agora a série é classificada em ordem de data e id.

### Adicionado
- Fase 4, PR 5: banco da análise (migração `0011`). `observations` ganha `status_side`, `status_reason` e `rules_version`, gravados pelo worker. Tabelas `score_snapshots` (nota geral e por categoria em cada data de coleta), `analysis_runs` e `insights` (evidência obrigatória, título até 80 e texto até 280 caracteres, no máximo 3 perguntas, sem grau "crítico"), com RLS e FORCE; a API lê e só apaga insights. Gatilho que apaga os insights de um resultado apagado. Visão `analyte_series` (`security_invoker`) com os resultados que entram na análise.

### Adicionado
- Fase 4, PR 4: série sintética de 5 coletas da mesma pessoa (`tests/fixtures/series/`), com 18 analitos piorando, melhorando, estáveis, um alterado e um crítico na última coleta, e um laboratório diferente na 4ª. `series.json` traz o que a análise deve achar; `apps/worker/tests/test_series.py` confere com as regras. Os 36 laudos de `tests/fixtures/pdfs/` não mudaram.

### Adicionado
- Fase 4, PR 3: pontuação de 0 a 100 (`health_body_worker.analysis.score`). Nota por resultado (100 dentro, 70 logo fora, 40 a 25% da largura, 20 a partir de 100%, 10 crítico), por analito (coletas dos últimos 24 meses com peso por tempo), por categoria (mínimo de 2 analitos, ajuste de até ±10 pela tendência) e geral (mínimo de 3 categorias, com a cobertura), os até 3 resultados que mais pesaram e o histórico por data de coleta. Parâmetros em `score` de `catalog/rules/v1.yaml`, pesos de relevância todos 1 até a revisão clínica.

### Adicionado
- Fase 4, PR 2: tendência por analito (`health_body_worker.analysis.trend`): variação total, em % e contra a coleta anterior; inclinação Theil-Sen com 3 coletas ou mais; estável abaixo de 5% da largura da faixa; melhorando ou piorando em relação à faixa; sequência de coletas na mesma direção (sinal a partir de 3); aviso de laboratório diferente. Parâmetros em `trend` de `catalog/rules/v1.yaml`. O status recebe de que limite a tendência se aproxima (`approaching`) no lugar de um "piorando" genérico.

### Adicionado
- Fase 4, PR 1: status por regra. `catalog/rules/v1.yaml` com os parâmetros versionados e marcados para revisão clínica, validado por `health_body_api.rules`. `health_body_worker.analysis.status`: faixa do laudo, senão a do catálogo pelo sexo e a idade, senão sem status; largura da faixa de um lado só pelo próprio limite (D6); crítico pelo catálogo; qualificador ("< 0,5") só decide quando todos os valores possíveis concordam. Testes de borda e de propriedades com Hypothesis (6.179.0, MPL-2.0, só nos testes).

### Alterado
- Catálogo: limites críticos de cloro, cálcio iônico, magnésio, fósforo e triglicérides (15 analitos com limite crítico), a revisar; a validação exige o limite crítico além da faixa.

### Alterado
- Fase 4, PR 0: telas no Penpot. Status Chip com a variante Sem faixa; boards Exame analisado (coluna Estado e aviso de valor crítico), Insights, Insights desligados e o diálogo do consentimento de insights, desktop e celular. Plano da Fase 4 aprovado: D1 a D4 decididas pelo Diego com as recomendações.

### Corrigido
- Teste da auditoria de correção que falhava por acaso: procurava o valor no JSON inteiro da entrada, inclusive no horário.
- Teste do convite de MFA que falhava por acaso: conferia o foco antes do efeito que o move.

### Adicionado
- Plano da Fase 4 (análise inteligente) em `docs/plans/fase-4-analise-inteligente.md`: status por regra, tendência, pontuação, aviso de valor crítico e insights da IA com guardrails, em 14 PRs, com as decisões D1 a D12.

### Adicionado
- Fase 3, PR 12 (fecho da fase): e2e do fluxo inteiro em `apps/web/e2e/fase-3.spec.ts` (envio até Pronto, laudo com tentativa de injeção, laudo escaneado com OCR, sem consentimento de IA e isolamento entre duas pessoas), com o worker no provedor falso e as respostas gravadas; no CI, o job e2e instala o Tesseract e gera os escaneados. `HB_LLM_FAKE_FALLBACK` (só nos e2e): sem gravação, o provedor falso responde pelas colunas do texto. [Checklist OWASP Top 10 para LLM (2026)](docs/security/owasp-llm-top10.md). Pendência A1 do checklist ASVS V5 marcada como resolvida.

### Corrigido
- Revisão assistida: a rota do proxy da web não repassava `PATCH`, e o Next respondia 405; corrigir um valor ou usar "Não consigo ler" falhava com "Não foi possível concluir". O e2e da revisão simulava a API e não pegou; o e2e do escaneado, que usa a API de verdade, pegou. Teste novo trava os métodos da rota.
- O worker não publicava os eventos no Redis, e a tela Documentos só mudava de estado pela consulta periódica. Agora cada evento vai para o canal da pessoa e chega por SSE.
- Documentos: uma resposta antiga não sobrescreve mais o estado novo de um documento, e depois de pedir a leitura a tela busca o documento de novo em vez de usar a resposta do pedido.

### Alterado
- Modelo de produção decidido (ADR 0008): `gpt-4.1-mini` principal e `gpt-4o` reserva, pela comparação de 28/12/2026. `.env.example` e o guia local com esses deployments.

### Adicionado
- Comparação dos modelos implantados no recurso de testes (`gpt-4.1`, `gpt-4.1-mini`, `gpt-4o`, `gpt-5.6-sol`) pelo workflow `avaliacao-ia`, em `docs/evaluations/2026-12-28-comparacao.md`: com texto, os quatro com 100% no valor; nos escaneados, `gpt-4o` com 79,4% e os outros entre 70,6% e 73,3%. Ambiente `avaliacao-ia` criado no GitHub (só a `main`), com os segredos do recurso de testes.

### Adicionado
- Fase 3, PR 11: avaliação da leitura (decisão D8). `evaluation.py` calcula precisão, cobertura e F1 por campo (analito, valor, unidade, faixa, marcação), data, laboratório e a parte que vai para revisão; `tests/test_evaluation.py` mede as respostas gravadas no CI e falha abaixo de 98%. `scripts/evaluate_llm.py` e o workflow manual `avaliacao-ia` rodam o modelo real nos laudos sintéticos com texto e escaneados e geram o relatório em `docs/evaluations/`. Custo estimado de cada leitura em `extraction_runs.cost_estimate` (`pricing.py`, preços Data Zone da API de preços do Azure). O adaptador do Azure passa a chamar modelos de raciocínio (GPT-5) sem temperatura e com `HB_LLM_REASONING_EFFORT`. Primeira medição real: com texto, `gpt-4.1-mini` com 100% no valor a US$ 0,0021 por laudo; escaneados com 74,2%, limitados pelo OCR, todos em revisão.

### Adicionado
- Fase 3, PR 10: tela Revisão assistida (`/exames/{id}/revisar`), igual ao Penpot. O laudo é desenhado no navegador com o pdf.js (`pdfjs-dist` 6.5.438, só nessa tela, sem WebAssembly nem XFA, CSP sem mudança; ADR 0009) e a linha do valor fica destacada, com zoom e troca de página. Na fila só o que precisa de conferência (e a data da coleta, se faltar); corrigir valor, unidade ou analito grava só o que mudou; "Não consigo ler" deixa o valor fora das análises; "Salvar revisão" confirma o exame. No celular, um valor por vez com o trecho do laudo ampliado. Números em pt-BR ("13,8", "4.500", "< 0,5"). Rota `GET /v1/analytes` com o catálogo para a revisão. Links para a revisão em Documentos, Exames e no exame. e2e `fase-3-revisao.spec.ts`: o pdf.js de verdade desenha um laudo sintético no build de produção, sem violar a CSP, com axe e teclado.

### Alterado
- Penpot: boards Exame lido / Desktop e Mobile (um laudo lido, por categoria, com página, faixa e conferência) e a linha sobre o processamento nos EUA no diálogo de consentimento de IA (desktop e celular). README do web sem as diferenças que deixaram de existir.

### Adicionado
- Fase 3, PR 9: web da leitura. Em Documentos, igual ao Penpot (Documentos, Leitura desligada e Consentimento de IA): colunas Laboratório e Data da coleta, abas Todos, Processando, Revisar e Concluídos, estados novos com a ação certa para cada um (revisar, tentar ler de novo, baixar) e "Mais ações"; aviso de leitura desligada, "Ligar leitura" e o pedido de consentimento depois do envio, que registra o termo mostrado e pede a leitura dos documentos parados. Telas `/exames` (laudos lidos) e `/exames/{id}` (resultados por categoria, com a página, a faixa e o que confirmar, "Ver laudo em PDF" e o aviso de informação educativa). Exames no menu. A API devolve o resumo do exame (`exam`) em cada documento. e2e novo: leitura desligada com axe no diálogo.

### Alterado
- Termo de consentimento de IA na versão `2026-12-28` (`catalog/consent/ai_processing/2026-12-28.md`), ainda rascunho para revisão jurídica: a leitura acontece na Microsoft nos EUA (ADR 0008) e a Microsoft pode guardar o pedido por até 30 dias para detectar abuso. A versão anterior dizia que o provedor não guardava o conteúdo, o que não vale sem o *Modified Abuse Monitoring*. Quem aceitou a versão antiga vê o pedido de novo.

### Adicionado
- Fase 3, PR 8: API dos exames. `GET /v1/exams` e `GET /v1/exams/{id}` (resultados na ordem do laudo, com página e caixa), `PATCH /v1/exams/{id}` (data da coleta), `PATCH /v1/observations/{id}` (valor, qualificador, unidade ou analito, com a conversão recalculada e recusa de unidade desconhecida e de valor impossível), `POST /v1/exams/{id}/confirm` (exame e documento prontos; resultados sem analito ou sem número ficam fora das análises) e `POST /v1/documents/{id}/extract` (começa a leitura depois do consentimento de IA ou tenta de novo depois de uma falha, com limite por hora). Correções e confirmações vão para a auditoria sem o valor. Migração `0010`: a API corrige e confirma, sem criar nem apagar, e `observations.corrected_at`. Contrato OpenAPI e tipos do web atualizados.

### Corrigido
- Depois do PR 7b, documentos lidos (`extracting`, `review`, `ready`, `failed`) quebravam a lista de documentos (estado fora do contrato) e não abriam mais o PDF. O contrato ganhou os estados novos e o `fail_reason`, e ver e baixar valem em qualquer etapa da leitura.

### Adicionado
- Fase 3, PR 7b: leitura ligada ao processamento. Tarefa `health_body.read_document` (`reading.py`), enfileirada depois de `stored`: sem consentimento de IA o documento fica `stored` com o evento `awaiting_ai_consent` (D6); com consentimento, texto e OCR isolados, remoção de identificação, extração, normalização e gravação de exame, resultados e execução numa transação, terminando em `ready`, `review` ou `failed`. Cache por pessoa (D9): execução `ok` com a mesma entrada não chama o provedor de novo. Função `stuck_extractions` (migração `0009`) e varredura de leituras paradas (`HB_STUCK_EXTRACTING_MINUTES`). Com `HB_LLM_PROVIDER=none` (padrão), nada muda para quem testa localmente.
- Fase 3, PR 7a: tabelas `exams`, `observations` e `extraction_runs` (migração `0008`) com RLS e FORCE; a API só lê, o worker grava. Estados novos do documento (`extracting`, `review`, `ready`, `failed`) e `fail_reason`. Função `worker_person()` (`SECURITY DEFINER`): o worker recebe só nome, e-mail, nascimento cifrado e sexo da pessoa declarada, sem acesso a `users` e `profiles`. Normalização no worker (`normalize.py`, RapidFuzz 4.0.1): catálogo, números brasileiros, unidades, faixas e motivos de revisão (D7); os 494 resultados das respostas gravadas casam e convertem certo.
- Guia para testar o app no computador (`docs/como-testar-localmente.md`), `make dev` (API, worker com a varredura periódica e web juntos, com os logs prefixados e Ctrl+C parando o grupo inteiro) e `make smoke` (cadastro, confirmação do e-mail pelo Mailpit, login e envio de um laudo sintético pelo web até ser guardado).

### Adicionado
- Fase 3, PR 6: extração por IA no worker. Interface `LLMProvider` com o adaptador do Azure OpenAI (SDK `openai` 3.76.1, temperatura 0, sem ferramentas, resposta em JSON) e o `FakeProvider` com respostas gravadas; schema `packages/contracts/extraction.schema.json`; prompt versionado `prompts/extraction/2026-12-v1.md`; até 3 tentativas com modelo de reserva; anti-invenção (todo valor precisa estar no texto da linha indicada); `scripts/record_llm.py` grava as respostas reais dos 36 laudos sintéticos (494 de 494 valores certos com o `gpt-4.1`). ADR 0008: Azure OpenAI em Data Zone EUA em produção (Brazil South não tem implantação regional paga por token), recurso de testes só com laudos sintéticos, *Modified Abuse Monitoring* e revisão jurídica da transferência antes do beta. Variáveis `HB_LLM_*` no `.env.example`. Achados que viraram regra: o texto vai por linha visual da página, com as colunas separadas por " | " (com um segmento por linha, o modelo trocou o nome de um exame pelo do vizinho num laudo em duas colunas), e o modo JSON substitui o JSON Schema estrito (que trocava letras acentuadas por escapes quebrados em 6 de 8 respostas).

### Adicionado
- Fase 3, PR 5: remoção de identificação antes da IA (`deidentify.py`, decisão D5), só com regras: região de resultados (do cabeçalho passam só o laboratório e as datas), segmentos com rótulo de identificação descartados, marcadores para CPF, CNS, RG, telefone, e-mail, CEP, endereço, registro profissional, nome de médico e números longos, e os dados da própria conta mascarados em qualquer lugar. Testado nos 36 laudos com texto e nos 36 escaneados lidos por OCR: nenhum vazamento, todos os resultados preservados nos laudos com texto e 5 de 449 perdidos nos escaneados.

### Adicionado
- Fase 3, PR 4: OCR das páginas só de imagem (`ocr.py`): pypdfium2 desenha a página a 300 dpi (teto de 40 megapixels, recusa abaixo de 150 dpi) e o Tesseract 5 `por` lê pela entrada e saída padrão, sem arquivo temporário, uma página por subprocesso isolado, até 20 páginas. Palavras com posição em pontos e confiança, e confiança da página. Na amostra de laudos escaneados, 92% dos valores lidos certos. O CI do worker instala o Tesseract. Sem pytesseract (grava arquivos temporários).

### Adicionado
- Fase 3, PR 3: leitura da camada de texto do laudo no worker (`extract_text.py`, pdfplumber 0.11.11) num subprocesso isolado, com as palavras e a posição na página agrupadas em segmentos que não misturam colunas. Páginas só de imagem (ou cobertas por imagem com pouco texto) ficam marcadas para o OCR. Limites de 512 MiB, 60 s e 6.000 palavras por página; um PDF que descompacta demais vira `too_complex` sem derrubar o worker (pendência A1 do ASVS V5). O isolamento da validação e da leitura agora é um módulo só (`isolation.py`). Ainda não ligado ao processamento (PR 7). O CI do worker gera os laudos escaneados antes dos testes.

### Adicionado
- Fase 3, PR 2: gerador de laudos sintéticos com 5 layouts (2 novos: uma página por grupo com cabeçalho grande, e texto corrido sem linhas com a unidade colada no valor), 38 exames com nomes e unidades que mudam de um laboratório para outro e 36 laudos com texto (eram 5). O cabeçalho traz dados de identificação falsos de propósito (CPF com dígito errado, DDD 00, CEP 00, e-mail `.test`), listados no gabarito em `identifiers`. Um laudo traz uma tentativa de injeção de instruções. `scripts/synthetic/scan_lab_pdfs.py` (`make fixtures-scanned`) gera as 36 versões escaneadas, só imagem, fora do git (decisão D10); o CI confere que a geração é determinística. Teste `tests/test_fixtures.py` na API.

### Adicionado
- Fase 3, PR 1: catálogo de analitos em `catalog/analytes/*.yaml`, com 60 analitos em 9 categorias (hemograma, glicose, lipídios, fígado, rins, tireoide, vitaminas e minerais, inflamação, eletrólitos). Cada um tem LOINC (conferido na API da NLM e pelo dígito verificador), sinônimos em português, unidade canônica e conversões, faixas por sexo e idade, limites críticos e intervalo plausível. Valores clínicos marcados como pendentes de revisão (Fase 4). Módulo `health_body_api.catalog` (validação, nomes e unidades normalizados, conversão). Tabelas `analytes` e `analyte_synonyms` (migração `0007`) com RLS: todos leem, só o dono escreve. `scripts/load_catalog.py` (`make catalog`, também no `make migrate` e no CI) idempotente, que não apaga analito removido do YAML. Aviso do LOINC no `NOTICE`. PyYAML 6.0.5. Todos os resultados dos laudos sintéticos casam com o catálogo (teste).

### Adicionado
- Plano da Fase 3 (extração dos exames): `docs/plans/fase-3-extracao-dos-exames.md`. Já decididas pelo Diego: bibliotecas com licença permissiva (pdfplumber, pypdfium2 e Tesseract; sai o PyMuPDF, que é AGPL, e o OCRmyPDF), Azure OpenAI em implantação regional em Brazil South e laboratórios fictícios. Recomendações D4 a D10 aceitas: catálogo inicial de 60 analitos, remoção de identificação por regras, parada antes da IA sem consentimento, critérios de revisão, F1 com respostas gravadas no CI e execução real manual, cache por pessoa e laudos escaneados gerados na hora. Desenho técnico, 13 PRs e critérios de pronto. Documentos 02, 04 e 06 e README ajustados.

### Adicionado
- Fecho da Fase 2 (PR 8): e2e `e2e/fase-2.spec.ts` com 20 PDFs ao mesmo tempo (nenhuma requisição à própria origem leva o arquivo), EICAR dentro de um PDF válido recusado pelo ClamAV, ver, baixar e excluir, isolamento entre duas pessoas, axe e celular; o Playwright sobe também o worker (espera o "ready" do Celery). Job `e2e (Playwright)` do CI com SeaweedFS, ClamAV e worker. `HB_STORAGE_EXTRA_ORIGINS` no `init_storage.py` (a porta do e2e no CORS). Checklist ASVS 5.0 do capítulo V5 (arquivos) em `docs/security/asvs-5-arquivos.md`, com 3 pendências para as Fases 3 e 7. Teste de injeção no `Content-Disposition`.

### Adicionado
- Fase 2, PR 7: tela `/documentos` no web, igual ao Penpot (Documentos, Enviando, Vazio, Envio bloqueado e Excluir). Envio de vários PDFs direto ao armazenamento com SHA-256 no navegador, progresso, até 3 ao mesmo tempo, novas tentativas, cancelar e tentar de novo; arquivo repetido com a data do envio anterior; recusas com o motivo em linguagem simples; ver (aba nova com link de uso único), baixar e excluir com confirmação; uso do espaço. Progresso pelos eventos em tempo real, com consulta a cada 5 s enquanto houver verificação. `AppShell` como moldura comum (Documentos no menu). CSP com a origem do armazenamento em `connect-src`. 10 testes de componente e uma volta completa no Chrome com API, worker e ClamAV reais.

### Corrigido
- O fluxo de eventos descartava mensagens que chegavam fora de ordem (a API e o worker publicam em paralelo); agora lembra os ids já enviados. Teste novo na API.

### Adicionado
- Fase 2, PR 6: progresso em tempo real. API e worker publicam cada evento de `processing_events` no canal Redis da pessoa depois do commit (só ids, etapa e estado); `GET /v1/documents/events` em SSE com retomada pelo `Last-Event-ID`, sinal de vida a cada 15 s com conferência da sessão e fim em 5 min. O proxy do web repassa `Last-Event-ID` e dá 6 min ao fluxo. 5 testes novos na API (inclusive evento chegando durante a conexão e sessão encerrada), publicação conferida no worker, 1 teste no web.

### Adicionado
- Fase 2, PR 5: ver e baixar PDFs por link de uso único (`POST /v1/documents/{id}/link`, 60 s, uma vez, preso ao documento, à pessoa e ao modo; só o hash no Redis) e `GET /v1/documents/{id}/content`, que decifra e entrega com `nosniff`, `no-store`, `Referrer-Policy: no-referrer` e CSP `default-src 'none'` (sem `sandbox`, que faz o Chrome recusar o PDF), auditando `document_viewed` ou `document_downloaded`. `GET /v1/documents/usage` com o uso e os limites. O proxy do web repassa os cabeçalhos do PDF e dá 60 s para o download. ADR 0007 ajustada. 7 testes novos na API e 1 no web.

### Adicionado
- Fase 2, PR 4: worker processa os documentos enviados (`health_body.process_document`): confere tamanho e SHA-256, valida o PDF com o `pypdf` 7.4.2 num subprocesso sem as variáveis do ambiente e com teto de memória, CPU, tempo e gravação (assinatura `%PDF-`, legível, sem senha, até 100 páginas, sem JavaScript, `Launch`, anexos nem XFA), passa no ClamAV (`clamd` por INSTREAM; fora do ar, tenta de novo e não guarda), cifra com a chave da pessoa e guarda, apagando a quarentena. Varredura periódica (`health_body.sweep_documents`) expira envios abertos esquecidos e reenfileira os parados (função `stuck_documents`, migração `0006`). O worker usa a configuração, o armazenamento e as chaves da API (dependência local). CI do worker com PostgreSQL, SeaweedFS e ClamAV reais (EICAR montado em tempo de execução) e piso de 90% de cobertura (95%). 47 testes no worker.

### Adicionado
- Fase 2, PR 3: `POST /v1/documents` (consentimento de dados de saúde, limites de tamanho, de envios abertos, de documentos, de espaço e por hora, arquivo repetido com o id do existente, chave da pessoa criada no primeiro envio, URL pré-assinada), `POST /v1/documents/{id}/complete` (confere o objeto e publica na fila do worker só com os ids, depois de confirmar a transação), `GET /v1/documents` paginado, `GET /v1/documents/{id}` e `DELETE /v1/documents/{id}` (apaga objetos, linhas e eventos e registra na auditoria sem o nome). Nome do arquivo cifrado e sem o caminho. `celery[redis]` 5.7.0 na API, só para publicar. 20 testes novos com armazenamento real.

### Adicionado
- Fase 2, PR 2: tabelas `documents`, `processing_events` e `user_keys` (migração `0005`) com RLS por pessoa; papel `hb_worker` (só documentos, eventos, chaves e consentimentos; `HB_WORKER_PASSWORD` e `HB_WORKER_DATABASE_URL`); arquivo repetido barrado por pessoa sem contar recusados e expirados; `expire_stale_uploads` para envios parados. Chaves por pessoa (ADR 0007): DEK de 32 bytes criada uma vez, embrulhada pela KEK (`HB_STORAGE_KEK`) com o id da pessoa como dado associado; PDF cifrado com AES-256-GCM e o id do documento como dado associado; rotação da KEK sem tocar nos arquivos (`scripts/rotate_storage_kek.py`). 18 testes novos. Fase 2, PR 0: telas Documentos / Enviando, Vazio, Envio bloqueado e Excluir no Penpot (desktop e mobile).

### Alterado
- Fase 2, PR 1 (decisão D1): armazenamento S3 local com **SeaweedFS** 4.59 no lugar do MinIO, cuja imagem não existe mais no Docker Hub (o `make up` falhava). Uma identidade com as chaves do `.env`, sem acesso anônimo e sem o CORS padrão que liberava qualquer origem. Buckets de quarentena (CORS só da origem da web e só `PUT`; ciclo de vida de 1 dia) e de documentos (sem CORS), criados por `make storage-init`, que o `make up` chama. Interface `ObjectStore` na API (`boto3` 1.45.8) com URL de envio pré-assinada de 5 minutos que amarra tipo, tamanho e SHA-256; 12 testes contra o servidor real, também no CI (`HB_REQUIRE_STORAGE=1`). ClamAV 1.5.5 no perfil `antivirus` (`make up-av`), na porta 3311 (a 3310 é a da web nos testes e2e). Variáveis `HB_S3_*` no `.env.example` no lugar de `MINIO_*`.

### Adicionado
- Plano da Fase 2 (armazenamento e envio de PDFs): `docs/plans/fase-2-armazenamento-e-envio-de-pdfs.md`, com 7 decisões propostas (servidor S3 local no lugar do MinIO, que deixou de ter imagem publicada; cifra por pessoa na aplicação depois do antivírus; limites; consentimento de IA na Fase 3; envio único com nova tentativa; arquivo repetido; isolamento da validação), desenho técnico, 9 PRs e critérios de pronto.

### Adicionado
- Convite para ativar o MFA (ASVS 6.3.3, decisão D1): cada login sem MFA passa por `/proteja-sua-conta` ("Ativar agora" leva à ativação, que volta ao início ao concluir; "Agora não" segue). Telas MFA convite desktop e mobile no Penpot. 3 testes de componente e e2e ajustados (inclui axe e celular na tela nova).

### Alterado
- Decisões D1 a D8 do ASVS aceitas (27/12/2026) e registradas em `docs/security/asvs-5-autenticacao-e-sessao.md`. Senhas vazadas (6.2.12, D2): cadastro, troca e redefinição consultam a API Pwned Passwords com *k-anonymity* (só 5 caracteres do SHA-1 saem do servidor), com falha aberta e `HB_PWNED_PASSWORDS_URL` vazio para desligar; erro `password_breached` com mensagem no web. Trocar a senha (7.2.4, D8) encerra todas as sessões, inclusive a atual, e devolve uma sessão nova (`access_token`, `expires_in` e cookie), que o web passa a usar. MFA obrigatório (D1) e o processo de suporte (D6) entram na lista da Fase 8. `httpx2` 2.18.2 passa a ser dependência da API.

### Adicionado
- Fecho da Fase 1 (PR 10b): e2e com Playwright 1.66.1 e `@axe-core/playwright` 4.14.1 (cadastro ao login com MFA e código de recuperação, recuperação de senha, bloqueio, teclado, acessibilidade WCAG 2.2 AA, celular), com job `e2e (Playwright)` no CI e `make e2e`; checklist ASVS 5.0 dos capítulos V6 e V7 em `docs/security/asvs-5-autenticacao-e-sessao.md`, com 8 decisões em aberto; lista de palavras do contexto barradas nas senhas (ASVS 6.1.2) na API e no web; cobertura medida (97% com ramos) e piso de 90% no CI. No Penpot: Segurança / Alterar senha e Segurança / Desativar verificação (desktop), campo de senha na ativação do MFA e "Sair da conta" no celular.

### Alterado
- Lacunas do ASVS 5.0 corrigidas (PR 10a da Fase 1): códigos de recuperação guardados com argon2id com sal (6.5.2; migração `0004` apaga os antigos, que precisam ser gerados de novo); conta bloqueada perde as sessões abertas na hora (7.4.2); ativar o MFA e gerar códigos novos pedem a senha (7.5.1); aviso por e-mail ao ativar, desativar e gerar códigos (6.3.7); "Sair da conta" nas telas da conta no celular (7.4.4).

### Adicionado
- Telas da conta no web (PR 9b da Fase 1), desktop e celular, iguais ao Penpot: `/perfil` (dados de saúde e conta), `/perfil/seguranca` (troca de senha com a atual, MFA com códigos restantes e desativação, dispositivos conectados), `/perfil/privacidade` (consentimentos com o diálogo de revogação e o prazo de 30 dias, seus dados, atividade da conta) e `/verificacao-em-duas-etapas` (QR code, chave e códigos de recuperação com copiar e baixar). 18 testes de componente novos (74 no web) e uma volta completa no Chrome contra a API real, sem violação de CSP. `qrcode` 1.5.4.
- Conta: `POST /v1/me/password` (troca de senha com a senha atual, limite de 5 erros em 15 min, encerra as outras sessões e mantém a atual), `DELETE /v1/me/sessions` (sair dos outros dispositivos), datas e códigos restantes em `GET /v1/me` e aparelho dos logins na auditoria. A redefinição pelo e-mail passa a atualizar `password_changed_at`.
- Telas de entrada no web (PR 9a da Fase 1), iguais ao Penpot, desktop e celular: `/entrar` (com MFA e código de recuperação), `/criar-conta` (com "Confirme seu e-mail"), `/verificar-email`, `/esqueci-senha`, `/nova-senha` e a entrada autenticada provisória em `/`. Resumo de erros com foco, contagem regressiva de bloqueio, medidor de senha com zxcvbn carregado sob demanda, código de 6 dígitos com `one-time-code`, textos de consentimento exportados do catálogo (`src/content/consent.json`, conferido no CI). 18 testes de fluxo no web e uma volta completa no Chrome contra a API real, sem violação de CSP. No Penpot: sem "Confiar neste dispositivo", códigos de recuperação no formato real, aceite só dos Termos de uso e título do MFA mobile corrigido.
- Nome de exibição: o cadastro pede `display_name` (como a pessoa quer ser chamada, 1 a 60 caracteres, normalizado), `GET /v1/me` o devolve e `PATCH /v1/me` o muda, com auditoria. Migração `0003`. ADR 0006 (CSP com nonce e páginas renderizadas por requisição) aceita.
- Web (PR 8 da Fase 1): proxy `/api/v1/*` para a API (lista de cabeçalhos nos dois sentidos, só o cookie de refresh, 1 MiB, 15 s, `HB_API_URL` só no servidor), CSP com nonce por requisição e `strict-dynamic`, HSTS, `nosniff`, `Referrer-Policy`, `X-Frame-Options`, COOP/CORP e `Permissions-Policy`, conferidos no build de produção (`npm run check:headers` no CI). Contrato OpenAPI em `packages/contracts/openapi.json` e cliente tipado (`openapi-typescript` 7.13.0 e `openapi-fetch` 0.17.0), com conferência no CI. Sessão com o token de acesso só na memória e renovação única e automática no `401`. As páginas passam a ser renderizadas por requisição (o nonce não combina com casca pré-renderizada).
- Idade mínima de 18 anos: o cadastro exige a data de nascimento, recusa menores (`birth_date: underage`) sem criar conta e grava a data cifrada no perfil; o perfil também exige data de maior de idade. Termos na versão `2026-12-27` com o item "Idade mínima" (quem aceitou `2026-12` é chamado a aceitar de novo). Campo "Data de nascimento" nas telas de Cadastro desktop e mobile no Penpot.
- Consentimentos, perfil de saúde, sessões e auditoria (PR 7 da Fase 1): `GET/POST /v1/me/consents`, `DELETE /v1/me/consents/{type}`, `GET/PUT /v1/me/profile`, `GET /v1/me/sessions`, `DELETE /v1/me/sessions/{id}` e `GET /v1/me/audit`. Aceite só na versão vigente, reaceite que encerra o registro antigo, revogação de dados de saúde que leva junto a de IA, bloqueia novas gravações e mantém os dados por 30 dias (data informada), termos não revogáveis sem excluir a conta. Data de nascimento cifrada presa ao usuário. Sessões sem IP nem User-Agent. Auditoria paginada e sem IP. 30 testes novos e 13 mutações manuais, todas detectadas.
- Recuperação de senha (PR 6 da Fase 1): `POST /v1/auth/password/forgot` e `/reset`. Resposta igual exista a conta ou não, link de 30 minutos e uso único (o pedido novo invalida o anterior), senha nova pela política do cadastro sem gastar o link se for recusada, revogação de todas as sessões, liberação do bloqueio de login, aviso "senha alterada" por e-mail e limites por IP e por endereço. 16 testes novos e 11 mutações manuais (uma equivalente, por redundância intencional).
- MFA TOTP (PR 5 da Fase 1): `POST /v1/auth/mfa/enroll`, `/activate`, `/verify`, `/recovery-codes` e `DELETE /v1/auth/mfa`. Segredo cifrado com AES-256-GCM preso ao usuário (`HB_DATA_ENCRYPTION_KEY`), cada código TOTP aceito uma só vez (último passo gravado de forma atômica), 10 códigos de recuperação de uso único guardados com hash, limite de 5 erros de código em 10 min por usuário (`429 mfa_locked`), desativação com senha e segundo fator. O login de quem tem MFA só cria sessão depois do código. 24 testes novos e 9 mutações manuais, todas detectadas.
- Login, sessão e limites (PR 4 da Fase 1): `POST /v1/auth/login`, `/refresh`, `/logout`, `/logout-all` e `GET /v1/me`. JWT de acesso de 10 min, refresh opaco rotativo em cookie HttpOnly/Secure/SameSite=Strict com detecção de reuso (revoga a sessão), limite ocioso de 14 dias e teto de 30, revogação conferida no banco a cada requisição, CSRF por cabeçalho e `Origin`. Limites no Redis: bloqueio progressivo da conta (igual para e-mail inexistente), limites por IP e por endereço de e-mail, `429` com `Retry-After` e `503` se o Redis cair. Resposta única para credencial inválida e conta bloqueada. Login com MFA devolve `mfa_required` (verificação no PR 5). 151 testes e 9 mutações manuais, todas detectadas. O CI ganhou o serviço Redis.
- Telas da Fase 1 no Penpot (PR 0 do plano), desktop e mobile: verificação de e-mail, recuperação de senha, ativação do MFA com códigos de recuperação, uso do código de recuperação, erro de login e bloqueio, Perfil de saúde, Segurança e Privacidade (incluindo a revogação de consentimento). Cinco fluxos novos no protótipo; elementos ligados aos tokens e selos como instâncias do componente.
- Cadastro e verificação de e-mail (PR 3 da Fase 1): `POST /v1/auth/register`, `/verify-email` e `/resend-verification`. Resposta idêntica exista a conta ou não (quem já tem conta recebe um aviso por e-mail), senha com mínimo de 12 caracteres e checagem de força (zxcvbn) e hash argon2id, dois consentimentos separados com a versão do texto, token de uso único com validade de 24 h e link com fragmento (`#token=`), envio por SMTP em segundo plano (Mailpit em desenvolvimento), IP guardado só como HMAC. Textos de consentimento em `catalog/consent/` como rascunho pendente de revisão jurídica. 94 testes, incluindo o envio real ao Mailpit no CI.
- Tabelas de identidade (PR 2 da Fase 1), migração `0002`: `users`, `profiles`, `consents`, `audit_logs`, `sessions`, `refresh_tokens`, `email_tokens` e `mfa_recovery_codes`, com RLS por usuário, privilégios mínimos para o `hb_app` (auditoria só acrescenta; consentimento só se revoga; usuário não é apagado pela API) e a função `auth_lookup_user` como única consulta por e-mail antes do login. Modelos SQLAlchemy em `models.py`, `alembic check` nos testes e 33 testes de isolamento contra o PostgreSQL real.
- Base da API para a Fase 1 (PR 1): conexão assíncrona com o PostgreSQL (SQLAlchemy 2.1, psycopg 3), Alembic com a migração `0001` (função `app_current_user_id()` das políticas de RLS), papéis `hb_migrator` (DDL) e `hb_app` (sem DDL, sem `BYPASSRLS`) criados por `infra/postgres/init/01-roles.sh`, `GET /ready`, erros em `application/problem+json` sem eco do valor enviado, logs JSON sem dados pessoais com `X-Request-ID`, e testes de RLS contra o PostgreSQL real. `make db-init` e `make migrate`.
- Licença Apache-2.0 (`LICENSE`, `NOTICE`) e campo de licença nos três apps.
- Plano da Fase 1 (identidade e cadastro): `docs/plans/fase-1-identidade-e-cadastro.md`, com as decisões D1 a D4 tomadas, desenho de sessão, MFA, RLS e limites, 11 PRs e critérios de pronto.
- Esqueleto dos três apps: `apps/web` (Next.js 16, React 19, Tailwind v4 com os tokens do design system, componente `StatusChip`, Vitest), `apps/api` (FastAPI com `GET /health`, ruff, mypy estrito, pytest) e `apps/worker` (Celery com Redis, tarefa `health_body.ping`).
- `make install`, `lint`, `typecheck`, `test`, `fixtures` e `fixtures-check`.
- CI: workflow `ci.yml` (web, api, worker, laudos sintéticos e Trivy), `codeql.yml` (JS/TS, Python e Actions) e Dependabot (npm, uv, GitHub Actions, docker compose).
- Gerador de laudos sintéticos `scripts/synthetic/generate_lab_pdfs.py` e 5 laudos fictícios com gabarito em `tests/fixtures/pdfs/`.
- ADR 0005: versões fixas e ferramentas de build.
- Tokens para o código: `design/tokens/health-body.tokens.json` (exportado do Penpot), `tokens.css` e `tailwind.css` gerados por `scripts/design/build_tokens.py`; alvos `make tokens` e `make tokens-check`; workflow `design.yml` que confere saídas e contraste AA.
- Design no Penpot: telas mobile de Cadastro, MFA e Revisão assistida; hover no protótipo desktop; selos de status das telas como instâncias do componente.
- Design no Penpot: telas de Cadastro, MFA e Revisão assistida; páginas Fundamentos e Componentes (8 conjuntos de variantes); ligações do protótipo para cadastro, MFA e revisão.
- Design no Penpot: telas mobile (Login, Resumo, Exames, Detalhe do analito, Documentos, Tendências) e protótipos clicáveis desktop e mobile, com transições de 200 ms (fade) e deslize para telas de detalhe.
- Design no Penpot: telas desktop de Exames, Detalhe do analito (LDL) e Tendências; coluna Laboratório em Documentos; requisito RF-15 (laboratório de origem visível e faixa de referência por laudo).
- Design no Penpot: tokens com temas Claro e Escuro e telas desktop de Resumo (dashboard), Login e Documentos (envio e lista com estados de processamento), com dados fictícios.
- Design: Penpot como ferramenta de design (ADR 0004), pasta `design/`, tarefas 0.7 a 0.10 no planejamento (design system base, telas-chave e exportação de tokens) e seção Design no README.
- Documentação inicial do projeto: visão e requisitos, arquitetura, modelo de dados, pipeline de IA, segurança e privacidade, planejamento em 9 fases e estrutura do projeto (`docs/01` a `docs/07`).
- Três ADRs: stack e arquitetura, IA híbrida (regras decidem, modelo explica) e armazenamento com criptografia por usuário.
- Diagramas animados de arquitetura e do fluxo do envio do PDF ao insight (`docs/diagrams`).
- Estrutura de pastas do monorepo (`apps/`, `packages/`, `catalog/`, `infra/`, `tests/`, `scripts/`).
- Infraestrutura local por `docker compose` (PostgreSQL, Redis, MinIO, ClamAV, Mailpit) e `Makefile`.
- CI de varredura de segredos (gitleaks), `SECURITY.md`, `CONTRIBUTING.md` e template de PR.

### Alterado
- ADRs 0001 a 0005 aceitas (24/12/2026). Fase 0 concluída; `main` protegida (PR obrigatório com CI verde, sem force push).
- Ações oficiais do GitHub atualizadas (checkout v7, setup-python v7); `HB_REDIS_URL` no `.env.example`.
- Token `color.text.muted` do tema claro passa de `ink.500` para o novo `ink.550` (#5F6C80): 4,9:1 sobre `bg.subtle`, antes 4,3:1, abaixo do mínimo AA.
- Ícones e textos das telas passam a usar tokens, para o tema escuro funcionar; dados de exemplo do Resumo alinhados às demais telas (coleta 12 dez 2026, Laboratório Vida Clara).
- Portas padrão do ambiente local: PostgreSQL 5433, console do MinIO 9101 e Mailpit 8125, para não colidir com um PostgreSQL local nem com o Penpot (9001 e 8025).
- Fase 0 passa a 1,5 semana e o MVP a cerca de 20 semanas.
