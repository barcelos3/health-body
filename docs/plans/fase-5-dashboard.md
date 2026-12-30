# Plano · Fase 5 · Dashboard

- **Status:** concluída em 30/12/2026 (resultado na seção 8); aprovado em 29/12/2026 (D1 a D4 decididas pelo Diego com as recomendações; D5 a D12 aceitas)
- **Base:** [06 · Planejamento](../06-planejamento-e-etapas.md) (tarefas 5.1 a 5.9), [plano da Fase 4](fase-4-analise-inteligente.md) (a API de notas, tendências, série e insights já existe), [04 · Pipeline de IA](../04-pipeline-de-ia.md), [ADR 0002](../adr/0002-ia-hibrida-regras-decidem.md), [ADR 0010](../adr/0010-insights-da-ia.md), boards do Penpot **Resumo** e **Tendências** (Desktop e Mobile, já desenhados)
- **Objetivo:** um painel que conta a história da saúde da pessoa: a nota geral e por categoria com a cobertura, o exame em destaque, os insights, os resultados mais recentes, como tudo mudou entre as coletas, a comparação de datas e de exames, um relatório para levar à consulta e a navegação completa no celular. Tudo vem do que as regras e a IA já calculam; esta fase não muda nenhuma regra de saúde.
- **Duração:** 2 a 3 semanas, em 13 PRs pequenos. Cada PR passa no CI e atualiza README, docs e CHANGELOG.
- **Fora desta fase:** exportação completa dos dados em JSON e exclusão da conta (direitos do titular, Fase 6, tarefa 6.1); notificações por e-mail ou push (D5); o cartão "Sobre o exame" com a explicação de cada analito (precisa de textos revisados no catálogo; vai com a revisão clínica); modo escuro; dados reais (beta, Fase 8).

## 1. Decisões

| # | Decisão | Opções | Recomendação |
|---|---|---|---|
| D1 | **Relatório (tarefa 5.8)** | PDF e JSON nesta fase; PDF agora e JSON na Fase 6; os dois na Fase 6 | **Relatório para a consulta agora, JSON na Fase 6.** Nesta fase, uma página `/relatorio` feita para imprimir (CSS de impressão, A4), com a nota e a cobertura, as categorias, os resultados do período com faixa e estado, as tendências com sinal e os insights com as evidências, e o rodapé fixo. A pessoa usa "Imprimir → Salvar como PDF" do navegador: nenhum PDF com dado de saúde é gerado nem guardado no servidor e não entra dependência nova. O JSON é a exportação completa da LGPD (tarefa 6.1), com auditoria e todos os dados, e fica junto com ela na Fase 6. Os botões de exportar em Privacidade continuam desligados até lá |
| D2 | **Navegação no celular** | 4 abas como no Penpot (Resumo, Exames, Tendências, Documentos); 5 abas com Insights | **4 abas, como no Penpot.** Insights se abre pelo cartão "Insights da IA · Ver todos" do Resumo e pela página do analito; o Perfil, pelo avatar no topo. Cinco abas também cabem, mas a quinta divide a mesma largura e o Penpot já foi aprovado com quatro. A barra fica fixa no rodapé, com alvos de 48 px, a área segura do iPhone respeitada e `aria-current` na aba ativa |
| D3 | **Rótulo da nota** ("79 · Bom" no Penpot) | Só o número; faixas com palavras | **Faixas com palavras neutras, no arquivo de regras**, como parte da revisão clínica: 85 a 100 "Ótimo", 70 a 84 "Bom", 50 a 69 "Atenção", abaixo de 50 "Precisa de cuidado". Ficam em `catalog/rules/v2.yaml` (`score.labels`, `revisado: false`), com o texto "a nota resume seus resultados; não é diagnóstico" ao lado. A versão nova reprocessa todo mundo uma vez (D11 da Fase 4), sem mudar nenhuma nota. Alternativa: só o número, que evita uma palavra que pode soar como julgamento clínico |
| D4 | **Busca no topo** ("Buscar exame ou resultado", em todos os boards desktop) | Fazer agora; tirar dos boards; deixar para depois | **Fazer agora, simples:** uma caixa de busca (combobox ARIA) que procura pelo nome e pelos sinônimos do catálogo só entre os exames que a pessoa tem, e leva à página do analito; também acha laudos por laboratório ou mês da coleta. Nada sai do navegador além do que a API já devolve; sem índice novo. Alternativa: tirar a busca dos boards até haver mais exames por pessoa |
| D5 | **Notificações** (o sino dos boards; D12 da Fase 4) | E-mail no valor crítico; central de avisos no app; nenhuma | **Nenhuma nesta fase.** Um e-mail sobre resultado de saúde é dado sensível fora do app; se vier, dirá só "há um resultado novo para ver" e depende da política de privacidade e do provedor de e-mail da Fase 6. O sino sai dos boards até lá; o aviso de valor crítico continua na tela (D12) |
| D6 | **Onde a comparação é calculada** ("Desde a última coleta", "Comparar datas") | No worker, numa tabela; na API, na hora | **Na API, na hora, com o mesmo código do worker.** As funções puras de status e tendência (`status.py`, `trend.py`) passam do worker para `health_body_api.analysis`, que o worker já importa (como as regras e o catálogo); o worker continua gravando tudo o que grava hoje. A comparação de duas datas quaisquer não cabe numa tabela pronta, e assim a API e o worker nunca discordam. Sem mudança de comportamento: os testes de propriedades vão junto |
| D7 | **Uma chamada para o Resumo** | Juntar no navegador `scores`, `trends`, `insights`, `exams` e a série; uma rota `GET /v1/dashboard` | **`GET /v1/dashboard`**, só leitura, que junta numa resposta a nota atual e a anterior, as categorias, o exame em destaque com a série, os 3 primeiros insights, o último exame com o estado e a tendência de cada resultado, e o aviso crítico. Uma ida à API em vez de seis ajuda o LCP (D9) |
| D8 | **Exame em destaque no Resumo** | Sempre o mesmo; o que a pessoa escolher; por regra | **Por regra, sem IA:** o analito cuja última coleta está no pior estado; empate, o que tem sinal de sequência mais longa; depois, o com mais coletas. Com tudo normal, o com mais coletas. Com uma coleta só, o gráfico vira "sem dados suficientes" como na página do analito |
| D9 | **Desempenho (tarefa 5.9)** | Lighthouse CI; Playwright com rede e CPU limitadas | **Playwright com rede 4G e CPU 4 vezes mais lenta** (protocolo do Chrome), medindo o LCP do Resumo, de Tendências e da página do analito com a série sintética, no build de produção: falha acima de 2,5 s. O Lighthouse precisaria de sessão autenticada e de outro servidor. Gráficos continuam em SVG próprio, sem biblioteca; o que fica abaixo da dobra carrega depois |
| D10 | **Linha do tempo (tarefa 5.2)** | Tela nova; filtros na lista de Exames | **Filtros na lista `/exames`**, que já é a linha do tempo por data: período (6 meses, 1 ano, tudo), laboratório e "só com resultados fora da faixa". Os filtros ficam na URL, para voltar e compartilhar a tela no próprio aparelho |
| D11 | **"Comparar datas" e "Comparar analitos"** (board Tendências) | Os dois; só "Desde a última coleta" | **Os dois.** "Desde a última coleta" é o padrão; "Comparar datas" abre a escolha de duas datas de coleta e mostra melhoraram, pioraram e estáveis entre elas, com a mesma regra da tendência. "Comparar analitos" põe até 4 exames da mesma unidade no mesmo gráfico; de unidades diferentes, a tela explica por que não dá |
| D12 | **Etapa no "Processando"** (pendência da Fase 3) | Deixar como está; mostrar a etapa | **Mostrar a etapa** que o SSE já manda: "Verificando o arquivo", "Lendo o texto", "Lendo as páginas escaneadas", "Extraindo os resultados", "Analisando", com o passo atual e sem porcentagem inventada |

## 2. Desenho técnico

### 2.1 API (só leitura do que o worker gravou, mais a comparação na hora)
- `GET /v1/dashboard` (D7): nota atual e a da coleta anterior (diferença), cobertura e rótulo (D3), categorias com nota, exame em destaque (D8) com a série, até 3 insights (a mesma ordem de `GET /v1/insights`), o último exame com estado e direção de cada resultado e os críticos para o aviso fixo. Base: número de exames prontos e data do último.
- `GET /v1/compare?from=AAAA-MM-DD&to=AAAA-MM-DD` (D6, D11): para cada analito com coleta nas duas datas, valor antes e depois, variação absoluta e em %, direção pela mesma regra da tendência de 2 coletas e o estado em cada data; contagens de melhoraram, pioraram e estáveis. Sem as datas, as duas últimas coletas. Datas sem coleta: `422`.
- `GET /v1/analytes/mine` (D4, D11; **refinamento no PR 4:** `GET /v1/analytes` já é o catálogo da revisão): os analitos que a pessoa tem, com nome, sinônimos, categoria, unidade, última coleta e estado. Serve à busca e à escolha de "Comparar analitos".
- `GET /v1/exams` ganha os filtros `from`, `to`, `lab` e `out_of_range` (D10).
- Todas com RLS e `no-store`, testadas com duas pessoas; contrato OpenAPI e tipos do web atualizados.

### 2.2 Código compartilhado (D6)
- `status.py` e `trend.py` (e os testes de propriedades) passam de `health_body_worker/analysis/` para `health_body_api/analysis/`; o worker importa de lá. Nenhum comportamento muda: os mesmos testes passam antes e depois.

### 2.3 Regras (D3)
- `catalog/rules/v2.yaml`: igual à v1 mais `score.labels` (faixas e palavras), `revisado: false`. O pacote do revisor clínico passa a listar as faixas.

### 2.4 Web
- **Navegação** (D2): barra de abas no celular (componente do Penpot `Nav Item`), Tendências com link no menu, avatar levando ao Perfil, voltar só nas telas de dentro.
- **Resumo** (`/`, board Resumo): substitui a página provisória. Nota com rótulo, diferença e cobertura; categorias (`Category Tile`, "Ver todas" abre as 9 na própria tela); exame em destaque com o gráfico da Fase 4 e os períodos; insights (ou o convite para ligar); resultados mais recentes com estado e tendência; aviso crítico; rodapé fixo. Estados: sem exames (convite para enviar), lendo o primeiro exame, uma coleta só.
- **Tendências** (`/tendencias`, board Tendências): evolução da nota (geral e até 3 categorias, em SVG com a tabela equivalente para leitor de tela), "Desde a última coleta" com as contagens, "O que mudou" com os filtros Todos, Melhoraram e Pioraram, "Atenção à direção" (sinais), "Comparar datas" e "Comparar analitos".
- **Busca** (D4): combobox no topo do desktop e no Resumo do celular, com teclado (setas, Enter, Esc) e resultados anunciados.
- **Relatório** (D1): `/relatorio`, com o período escolhido, CSS `@media print` e A4, aberto a partir do Resumo e de Privacidade.
- **Exames** (D10) com filtros e **Documentos** com a etapa no "Processando" (D12).
- **Estados de carregamento** (5.6): esqueletos com as medidas finais (sem saltos de layout), `aria-busy` e mensagens de erro com "tentar de novo".

### 2.5 Acessibilidade e desempenho (5.7, 5.9)
- axe (WCAG 2.2 A e AA) em todas as telas novas, desktop e celular; navegação só por teclado no e2e (Resumo → Tendências → Comparar datas → analito); todo gráfico com resumo textual e tabela; contraste dos tokens já conferido na Fase 0.
- Orçamento de LCP < 2,5 s com rede 4G e CPU 4× (D9) e CLS < 0,1 no Resumo, em Tendências e na página do analito.

## 3. Telas no Penpot (PR 0)

Já existem e foram aprovados: **Resumo / Desktop e Mobile** e **Tendências / Desktop e Mobile**. Faltam, criados no PR 0 antes do código:
- **Resumo / Vazio** e **Resumo / Lendo o primeiro exame** (Desktop e Mobile).
- **Resumo / Carregando** (esqueleto, Desktop).
- **Tendências / Comparar datas** (Desktop e Mobile) e **Tendências / Uma coleta só** (Desktop).
- **Busca / Aberta** (Desktop).
- **Relatório / A4** (página de impressão).
- **Exames / Filtros** (Desktop e Mobile) e **Documentos / Processando com etapa** (Desktop e Mobile).
- Ajustes: sem o sino (D5); rótulo da nota com o texto "não é diagnóstico" (D3); barra de abas com 4 itens (D2) como componente.
- **Feito no PR 0 (29/12/2026, aprovado pelo Diego):** Resumo / Vazio, Lendo o primeiro exame (Desktop e Mobile) e Carregando (Desktop); Tendências / Comparar datas (Desktop e Mobile) e Uma coleta só (Desktop); Busca / Aberta (Desktop); Relatório / A4; Exames / Filtrado (Desktop e Mobile); Documentos / Processando com etapa (Desktop e Mobile). O sino foi ocultado (não apagado) em 51 pranchas. A barra do celular mantém as 4 abas e o botão central "Enviar exames", que é uma ação, não uma aba.

## 4. PRs

| PR | Conteúdo | Tarefas |
|---|---|---|
| 0 | Penpot: boards da seção 3 e este plano aprovado | 5.1 a 5.6 |
| 1 | `status.py` e `trend.py` para `health_body_api.analysis` (D6), sem mudança de comportamento | — |
| 2 | Regras v2 com os rótulos da nota (D3) e o pacote do revisor atualizado | 5.1 |
| 3 | API: `GET /v1/dashboard` (D7, D8) | 5.1, 5.5 |
| 4 | API: `GET /v1/compare` e `GET /v1/analytes` (D6, D11, D4) e os filtros de `GET /v1/exams` (D10) | 5.2, 5.4 |
| 5 | Web: barra de abas no celular, Tendências no menu, avatar e voltar (D2) | 5.7 |
| 6 | Web: Resumo com estados vazio, lendo e carregando | 5.1, 5.5, 5.6 |
| 7 | Web: Tendências (evolução da nota, desde a última coleta, o que mudou, atenção à direção) | 5.3 |
| 8 | Web: Comparar datas e Comparar analitos (D11) | 5.4 |
| 9 | Web: busca (D4) | 5.7 |
| 10 | Web: filtros em Exames (D10) e a etapa no "Processando" (D12) | 5.2, 5.6 |
| 11 | Web: relatório para imprimir (D1) | 5.8 |
| 12 | Desempenho (D9) e acessibilidade em todas as telas da fase; fecho: e2e, docs, vault | 5.7, 5.9 |

## 5. Testes e critérios de pronto
- **Definição de pronto (documento 06):** LCP < 2,5 s em 4G simulado; navegação por teclado completa; axe sem violação grave ou crítica; relatório confere com os dados.
- **API:** cada rota nova com duas pessoas (isolamento), sem sessão `401`, `no-store`; `GET /v1/compare` dá a mesma direção que a tendência do worker para as duas últimas coletas (mesmo código, D6); o exame em destaque segue a D8 nos casos de empate.
- **Regras:** a v2 não muda nenhuma nota nem estado da série sintética (só acrescenta os rótulos).
- **Web:** testes de componente para cada estado (vazio, lendo, uma coleta, cheio, erro); a tabela equivalente de cada gráfico tem os mesmos números.
- **Relatório:** o e2e abre `/relatorio` com a série e confere valores, estados e insights com a API; a impressão em A4 cabe sem cortar tabela (`page.pdf` do Playwright, só no teste).
- **e2e:** série de 5 coletas até o Resumo e Tendências; comparar datas; comparar analitos; busca só com teclado; abas no celular sem rolagem lateral; orçamento de LCP e CLS.
- **Cobertura:** API e worker mantêm o piso de 90%.

## 6. Riscos

| Risco | Efeito | Mitigação |
|---|---|---|
| A nota com rótulo ser lida como diagnóstico | Pessoa tranquila ou assustada sem motivo | Palavras neutras, texto "não é diagnóstico", faixas na revisão clínica (D3) |
| Comparação calculada em dois lugares | API e worker discordam | Mesmo código (D6) e teste que compara os dois |
| Gráficos pesados no celular | LCP alto | SVG próprio, rota única do Resumo, orçamento no e2e (D7, D9) |
| Relatório impresso com dado de saúde esquecido numa impressora compartilhada | Exposição | Gerado só quando a pessoa pede, sem cópia no servidor; o texto da página lembra que o relatório tem dados de saúde |
| Escopo crescer com o painel | Fase longa | Tudo que não está no documento 06 fica fora (D5, cartão "Sobre o exame", modo escuro) |

## 7. Andamento

| PR | Situação |
|---|---|
| 0 · Penpot e plano | Feito (#75) |
| 1 · `status.py` e `trend.py` em `health_body_api.analysis` (D6), testes de propriedades junto, sem mudança de comportamento | Feito (#76) |
| 2 · Regras v2 com os rótulos da nota (D3), teste de que v1 e v2 dão as mesmas notas e estados na série, pacote do revisor | Feito (#77) |
| 3 · `GET /v1/dashboard` (D7, D8) com testes de duas pessoas, desempate do destaque, vazio e lendo | Feito (#78) |
| 4 · `GET /v1/compare`, `GET /v1/analytes/mine` e os filtros de `GET /v1/exams` (D4, D6, D10, D11) | Feito (#79) |
| 5 · Navegação no celular: abas, enviar, avatar e voltar (D2) | Feito (#80) |
| 6 · Resumo em `/` com `GET /v1/dashboard`: nota, categorias, destaque, insights, últimos resultados; vazio, lendo e carregando | Feito (#81) |
| 7 · Tendências: evolução da nota, desde a última coleta, o que mudou, atenção à direção; link no menu e nas abas | Feito (#82) |
| 8 · Comparar datas e Comparar analitos (D11) | Feito (#83) |
| 9 · Busca nos exames e laudos da pessoa (D4) | Feito (#84) |
| 10 · Filtros em Exames na URL (D10) e a etapa da leitura em Documentos e no Resumo (D12) | Feito (#85) |
| 11 · Relatório para a consulta em `/relatorio`, para imprimir ou salvar em PDF pelo navegador (D1) | Feito (#86) |
| 12 · Desempenho (D9: LCP e CLS no e2e), acessibilidade e teclado, fecho da fase | Feito |

## 8. Resultado

**Desempenho (D9),** medido no e2e `e2e/desempenho.spec.ts` com o build de produção, a série de 5 coletas, rede "4G lenta" (150 ms, 1,6 Mbit/s) e CPU 4× mais lenta, em 30/12/2026:

| Tela | LCP desktop | LCP celular | CLS desktop | CLS celular | Conteúdo pronto (celular) |
|---|---|---|---|---|---|
| Resumo | 0,98 s | 1,42 s | 0,013 | 0 | 1,59 s |
| Tendências | 0,74 s | 1,09 s | 0,025 | 0 | 1,27 s |
| Página do analito | 1,05 s | 1,08 s | 0 | 0 | 1,39 s |

O orçamento é LCP < 2,5 s e CLS < 0,1 nas três telas, desktop e celular. O LCP medido costuma ser o título: os gráficos em SVG não contam como candidatos, por isso o teste também registra quando a última seção fica pronta ("conteúdo pronto") e anota acima de 5 s. **Achado e corrigido:** no celular, o "Sair da conta" do fim da tela era empurrado quando os dados chegavam (CLS 0,103 em Tendências e 0,155 na página do analito); o conteúdo passou a reservar a altura da tela.

**Acessibilidade:** axe (WCAG 2.2 A e AA) sem violação grave ou crítica em todas as telas novas, desktop e celular; caminho só pelo teclado do Resumo a Tendências, Comparar datas e analito; busca só pelo teclado. **Achados e corrigidos no PR 12:** faltava o link "Pular para o conteúdo" (WCAG 2.4.1); fechar "Comparar datas" e o painel de busca do celular perdia o foco; a tabela do relatório passava da largura no celular e a área com rolagem não era alcançável pelo teclado.

**Relatório:** o e2e confere as linhas do relatório com a API e gera o PDF pelo Chrome (2 páginas A4 com a série).

**Ficam para depois:**
- A prancha Exames / Filtrado é uma visão por analito (categorias, último valor, nota da categoria); a lista ficou a de laudos (D10). Decisão do Diego pendente: visão por analito depois, ou ajustar a prancha.
- "Página 1 de 2" no rodapé do relatório (o Chrome não preenche as caixas de margem do `@page`).
- No Resumo, "Ver todas" as 9 categorias e os períodos do gráfico do destaque (estão na página do analito).
- A exportação completa em JSON segue na Fase 6 (D1).
