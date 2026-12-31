# Plano · Fase 6 · Segurança e LGPD

- **Status:** aprovado em 30/12/2026 (D1 a D5 decididas pelo Diego com as recomendações; D6: o Diego, como pessoa física, é o controlador e o encarregado por enquanto; D7 a D10 aceitas)
- **Base:** [06 · Planejamento](../06-planejamento-e-etapas.md) (tarefas 6.1 a 6.8), [05 · Segurança e privacidade](../05-seguranca-e-privacidade.md), [ADR 0003](../adr/0003-armazenamento-e-criptografia.md), [ADR 0007](../adr/0007-cifra-dos-documentos-na-aplicacao.md), [ADR 0008](../adr/0008-provedor-de-ia-e-o-que-vai-para-ele.md), [ADR 0010](../adr/0010-insights-da-ia.md), checklists [ASVS V6/V7](../security/asvs-5-autenticacao-e-sessao.md), [ASVS V5](../security/asvs-5-arquivos.md) e [OWASP LLM](../security/owasp-llm-top10.md)
- **Objetivo:** estar pronto para dados reais. A pessoa leva todos os seus dados e apaga a conta sozinha, a promessa de apagar os dados depois de revogar o consentimento passa a ser cumprida, a segurança é conferida contra o ASVS nível 2 com testes automáticos, há backup cifrado com restauração testada e um plano de incidentes, e os textos jurídicos ficam prontos para a revisão de um advogado.
- **Duração:** 2 a 3 semanas, em 13 PRs pequenos. Cada PR passa no CI e atualiza README, docs e CHANGELOG.
- **Fora desta fase:** infraestrutura de produção, backup agendado na nuvem, WAF e observabilidade (Fase 7); *pentest* externo contratado e beta (Fase 8, D4); a revisão clínica do pacote do revisor (condição do beta, segue em paralelo); passkeys.

## 0. O que já existe e o que falta

| Tema | Já existe | Falta |
|---|---|---|
| Revogar o consentimento de saúde | `DELETE /v1/me/consents/health_data` bloqueia gravações novas e mostra "guardados até" 30 dias depois | **Nada apaga os dados depois dos 30 dias.** A tela e o termo prometem; o código não cumpre (PR 1) |
| Exportação | O relatório A4 (`/relatorio`, Fase 5) | Exportação completa (JSON e PDFs). Os botões de Privacidade estão desligados |
| Exclusão da conta | Revogar sessões, cascata `ON DELETE CASCADE` no banco, chave por pessoa para os PDFs (ADR 0007) | A rota, a destruição da chave, a remoção dos objetos e o registro do pedido atendido |
| Auditoria | `GET /v1/me/audit` e "Atividade da conta" em Privacidade (logins, consentimentos, ver e baixar PDF) | Envio e exclusão de documentos, exportação, exclusão de conta; filtros |
| Cabeçalhos, CSP, cookies | CSP com nonce, HSTS e afins no web (ADR 0006); cookies `HttpOnly`, `Secure`, `SameSite=Strict` | Revisão final e teste de cada um; lista de saídas da API e do worker (SSRF) |
| ASVS | V5 (arquivos), V6 e V7 (autenticação e sessão) | Os outros capítulos, com evidência |
| Testes de segurança | gitleaks, CodeQL, Trivy, `pip-audit`, `npm audit`, testes de RLS por tabela | Autorização por objeto em todas as rotas, DAST (ZAP) |
| Backup | Nada além do volume local | Backup cifrado e teste de restauração |
| Jurídico | Termos e consentimentos versionados (`catalog/consents`, rascunhos) | Política de privacidade, RIPD, registro das operações, operadores, enquadramento SaMD, encarregado |

Também entram aqui pendências das fases anteriores: o alerta do Dependabot sobre o Pillow (PR 7), a remoção de identificação que mascara o nome do laboratório quando ele contém o nome da pessoa (PR 7) e o Modified Abuse Monitoring do Azure OpenAI (PR 11).

## 1. Decisões

| # | Decisão | Opções | Recomendação |
|---|---|---|---|
| D1 | **O que a exportação entrega (6.1)** | Só um JSON na hora, pela API; um ZIP com o JSON e os PDFs originais, preparado pelo worker; JSON na hora e cada PDF baixado à parte | **ZIP preparado pelo worker.** `dados.json` (conta, perfil, consentimentos com o histórico, documentos, exames e resultados, notas, tendências, insights com as evidências, atividade da conta), `pdfs/` com os laudos originais e um `LEIA-ME.txt` que explica cada campo. O worker monta o ZIP num subprocesso, cifra com a chave da pessoa e guarda num bucket próprio por 24 horas; o download é um link de uso único, como o do PDF hoje. A tela mostra "Preparando" e "Pronto"; um e-mail avisa que está pronto, sem nenhum dado no texto. Pede a senha de novo e aceita um pedido por hora. O relatório A4 continua sendo o "Exportar relatório (PDF)". Gerar na hora travaria a API com muitos PDFs; baixar um por um não é portabilidade de verdade |
| D2 | **Exclusão da conta (6.1)** | Imediata, depois de confirmar; com 7 dias para desistir; desativar e apagar em 30 dias | **Imediata, com confirmação forte.** Senha, código da verificação em duas etapas (se ativa) e digitar "EXCLUIR"; antes, a tela oferece exportar. Ordem: destrói a chave da pessoa (os PDFs ficam ilegíveis em qualquer cópia, inclusive nos backups), apaga a conta com tudo o que depende dela, encerra as sessões e o worker apaga os objetos. Fica só um registro "pedido de exclusão atendido" com um identificador pseudônimo e a data, sem e-mail nem nome (D6 confirma com o jurídico). Um e-mail confirma a exclusão. Os 7 dias protegeriam contra arrependimento e contra quem invadiu a conta, mas a confirmação com o segundo fator já cobre o segundo caso e manteria dados que a pessoa pediu para apagar |
| D3 | **Por quanto tempo os backups guardam dados apagados (6.6)** | 7 dias; 30 dias; 90 dias | **30 dias.** Quem apagou a conta ou teve os dados apagados ainda pode estar num backup por até 30 dias; os PDFs não, porque a chave foi destruída. A política de privacidade diz isso. Menos de 30 dias encurta a janela para descobrir um problema e restaurar; mais guarda dado sensível sem necessidade |
| D4 | **Testes de segurança (6.5)** | *Pentest* externo contratado agora; testes internos agora e *pentest* externo antes do beta aberto; só internos | **Internos agora, externo antes do beta aberto (Fase 8).** Nesta fase: autorização por objeto em todas as rotas (pessoa A contra os ids da pessoa B, gerado da lista de rotas da API), ZAP *baseline* no CI e ZAP autenticado completo a cada release, e revisão manual pelo OWASP WSTG nos pontos de maior risco (envio, download, exportação, exclusão, IA). O externo vale mais com o sistema na infraestrutura de produção (Fase 7). Precisa de orçamento: decisão do Diego |
| D5 | **Textos jurídicos (6.8)** | Eu escrevo os rascunhos e um advogado revisa; esperar o advogado escrever | **Rascunhos agora, marcados "rascunho para revisão jurídica".** Política de privacidade (página pública e versionada), termos de uso, RIPD, registro das operações de tratamento, lista de operadores (Azure, Microsoft OpenAI, e-mail) com o que cada um recebe, e um memorando de enquadramento como software de saúde (RDC ANVISA nº 657/2022 e a 2ª versão do Perguntas e Respostas da ANVISA sobre SaMD, de 2026) com a tese de app informativo. Nada disso substitui o advogado; o beta só começa com os textos aprovados |
| D6 | **Quem é o encarregado (DPO) e o controlador** | O Diego como pessoa física; uma empresa a abrir; um encarregado externo | **Decidido em 30/12/2026: o Diego, como pessoa física, é o controlador e o encarregado por enquanto.** A política, o rodapé e o RIPD trazem o nome e um contato de privacidade próprio (um endereço de e-mail só para isso, sem o pessoal). Rever com o advogado se a pessoa física basta para o beta ou se convém uma empresa; mudar depois pede nova versão da política |
| D7 | **Fim da guarda depois de revogar o consentimento de saúde** (achado, seção 0) | Apagar no fim dos 30 dias; apagar na hora da revogação | **Apagar no fim dos 30 dias, como o termo já diz.** Uma varredura diária do worker apaga documentos (com os objetos), exames, resultados, notas, tendências, insights e os dados de saúde do perfil de quem revogou há mais de 30 dias; a conta continua. Aceitar de novo antes do prazo cancela. Mudar para "na hora" pediria nova versão do termo |
| D8 | **Auditoria visível (6.2)** | Como está; mais eventos e filtros | **Mais eventos e filtros.** Entram envio e exclusão de documento, pedido e download da exportação, revisão de exame e pedido de exclusão. Filtros por tipo (acessos, documentos, privacidade, segurança) e período. Mostra o aparelho, nunca o IP (guardamos só o *hash*) |
| D9 | **Saídas de rede (SSRF, 6.3)** | Confiar na configuração; lista fechada validada | **Lista fechada validada na partida.** A API e o worker só saem para o provedor de IA, o SMTP, o armazenamento, o antivírus e a consulta de senhas vazadas. Cada endereço vem da configuração, só `https` (exceto os serviços locais na rede interna), e nenhum vem de dado da pessoa. Teste que falha se aparecer outro destino |
| D10 | **Plano de incidentes (6.7)** | Só o documento; documento e simulação | **Documento e simulação de mesa registrada.** Papéis, contatos, classificação, contenção, comunicação à ANPD e aos titulares (Regulamento de Comunicação de Incidente de Segurança, Resolução CD/ANPD nº 15/2024; os prazos entram no plano conferidos com o advogado), registro do incidente. A simulação usa um cenário escrito (token de acesso vazado num log) e vira um registro em `docs/security/` |

## 2. Desenho técnico

### 2.1 Exportação (D1)

![Exportar os dados](../diagrams/health-body-exportar-dados.svg)

*Sequência da exportação. Fonte: `docs/diagrams-specs/health-body-exportar-dados.json`.*

- `POST /v1/me/exports` (senha no corpo, 1 por hora, `202`) cria um pedido `pending` e enfileira `health_body.build_export`. `GET /v1/me/exports` lista os pedidos (estado, quando fica pronto, quando expira). `POST /v1/me/exports/{id}/link` devolve o link de uso único, como o do PDF (`downloads.py`), e grava na auditoria.
- Worker: lê tudo com o papel `hb_worker` e a pessoa declarada (RLS), decifra os PDFs com a chave da pessoa, monta o ZIP num subprocesso com teto de memória e de tempo, cifra com a chave da pessoa (ADR 0007) e grava em `HB_S3_EXPORTS_BUCKET`, com ciclo de vida de 1 dia. Estado `ready`; e-mail "Sua exportação está pronta" sem dado de saúde; evento SSE.
- `dados.json` tem um `schema_version` e um JSON Schema em `packages/contracts/export.schema.json`, para a portabilidade valer de verdade. Datas em ISO 8601, números como texto (sem perder casas), códigos com o texto em pt-BR ao lado.
- Varredura: pedidos expirados viram `expired` e o objeto some (o ciclo de vida do bucket é a segunda garantia).
- Migração nova: `exports` (id, pessoa, estado, tamanho, criado, pronto, expira, chave do objeto), com RLS.
- **Feito no PR 2 (31/12/2026), com estas diferenças:**
  - O ZIP é montado no próprio worker, sem o subprocesso isolado: os PDFs só são copiados, nunca interpretados, e o subprocesso existe para isolar as bibliotecas que leem PDF. O teto é o tamanho: `HB_MAX_EXPORT_BYTES` (1 GiB), acima dele o pedido falha com `too_large`. Montar em partes, sem passar tudo pela memória, fica para a Fase 7.
  - Sem evento SSE: o canal de eventos é dos documentos. A tela (PR 3) consulta `GET /v1/me/exports` enquanto o pedido está em andamento; o e-mail avisa quem saiu da tela.
  - Quem nunca enviou um PDF ainda não tem chave: o pedido cria a chave da pessoa, para o ZIP ser cifrado com ela.
  - O worker passa a ler, com a pessoa declarada, as colunas sem segredo de `users` (nunca `password_hash` nem o segredo do MFA), `profiles` e `audit_logs`.
  - **PR 3 (web, 31/12/2026):** "Seus dados" segue as pranchas Confirmar, Preparando, Pronta e Expirada, consulta a lista a cada 5 s enquanto o pedido está em andamento e liga "Relatório para a consulta (PDF)" a `/relatorio`. A exportação pronta pode ser baixada mais de uma vez nas 24 horas (cada download pede um link de uso único); por isso o texto do Penpot mudou de "o link vale até ... e funciona uma vez" para "Fica disponível até ...", nas pranchas e na tela. O e-mail leva a `/perfil/privacidade`.
  - Também há um pedido em andamento por pessoa (índice único) e a varredura reenfileira o que parou há mais de `HB_STUCK_EXPORT_MINUTES` (15) e encerra como `timeout` o que está em andamento há mais de um dia.

### 2.2 Exclusão da conta (D2)

![Excluir a conta](../diagrams/health-body-excluir-conta.svg)

*Sequência da exclusão. Fonte: `docs/diagrams-specs/health-body-excluir-conta.json`.*

- `POST /v1/me/delete` com senha, código do segundo fator (se ativo) e a palavra de confirmação. Na mesma transação: grava `account_deleted` com `hmac(segredo, user_id)` numa tabela sem RLS de pessoa e sem chave estrangeira (`deletion_receipts`), apaga a linha de `user_keys` (*crypto-shredding*), apaga `users` (cascata em tudo), revoga as sessões. Depois do commit: enfileira a remoção dos objetos (documentos, quarentena, exportações), apaga as chaves da pessoa no Redis, envia o e-mail de confirmação para o endereço guardado antes de apagar. Responde `204` e o web leva a `/conta-excluida`.
- Se a remoção dos objetos falhar, a tarefa tenta de novo; os objetos já são ilegíveis sem a chave.
- **Feito no PR 4 (31/12/2026), com estas diferenças:**
  - Tudo o que fica no banco sai numa função só, `delete_account` (SECURITY DEFINER, só para a pessoa declarada): o hb_app não tem `DELETE` em `audit_logs`, e a trilha não tem chave estrangeira para a cascata. A trilha da pessoa também é apagada; o recibo é o registro do atendimento.
  - As sessões somem com a conta (cascata), em vez de serem revogadas; o token de acesso deixa de valer na próxima requisição, e a resposta apaga o cookie de refresh.
  - O recibo usa `HB_IP_HASH_KEY` com um contexto próprio (`health-body:account-deletion:v1:`), sem um segredo novo.
  - O worker apaga a pasta da pessoa (`<user_id>/`) nos três buckets, em vez de uma lista de chaves; se a fila não responder, a própria API apaga.
- **PR 5 (web, 31/12/2026):** "Excluir conta e dados" abre o diálogo em dois passos das pranchas; o campo do código aparece só com a verificação em duas etapas ativa e aceita também um código de recuperação; "EXCLUIR" pode ser digitado em minúsculas. "Exportar meus dados antes" fecha a exclusão e abre a exportação (ou baixa a pronta). Excluída, a sessão some e a tela vai para `/conta-excluida`. O link "Política de privacidade" da prancha Conta excluída entra com a página da política (PR 11).
  - **PR 6 (31/12/2026, D8):** `GET /v1/me/audit` ganhou `category` (`access`, `documents`, `privacy`, `security`, mapa em `audit.CATEGORIES`, com teste que obriga todo evento gravado a ter grupo) e `days`; cada evento traz o grupo e, nos de documento, exame e resultado que ainda existem, o nome do PDF (vem do documento, nunca da trilha). Evento novo: `document_uploaded`. A tela segue a prancha Atividade com filtros (grupos e "Últimos 30 dias"). **Diferença:** o aparelho continua só nos logins; o download da exportação usa o link, sem sessão, então não tem aparelho.
- **Achado para o PR 7:** a sessão do banco das rotas autenticadas (`get_authed`, dependência com `yield`) só faz o commit depois de a resposta ser enviada (padrão do FastAPI, `scope="request"`). Um GET logo depois de um POST pode não ver o que acabou de ser gravado, e uma falha no commit chega depois de um 2xx. Apareceu no e2e da exportação no celular; a tela passou a usar o pedido devolvido pelo POST. Correção prevista no PR 7: `Depends(get_authed, scope="function")` (commit antes da resposta), conferindo o SSE de eventos, que usa a sessão durante o fluxo.
- Colunas cifradas com a chave da aplicação (nome do arquivo, data de nascimento) somem com as linhas; o que fica nos backups por até 30 dias (D3) está escrito na política.

### 2.3 Fim da guarda depois de revogar (D7)
- Função de banco `revoked_health_data_due()` lista quem revogou `health_data` há mais de 30 dias e não aceitou de novo; a varredura do worker (`health_body.sweep_documents`, diária para esta parte) apaga o que é dado de saúde e grava `health_data_purged` na auditoria da pessoa. Teste com o relógio do banco adiantado.

### 2.4 Endurecimento (6.3)
- Cabeçalhos da API (`Cache-Control: no-store` em tudo que é da pessoa, `nosniff`, `Referrer-Policy`), CORS só a origem do web, cookies conferidos em teste, limites por rota conferidos numa tabela gerada da lista de rotas.
- Lista fechada de saídas (D9) validada na partida, com teste.
- Pillow atualizado (alerta do Dependabot) e a remoção de identificação deixando o nome do laboratório quando ele só coincide em parte com o nome da pessoa (teste com "Laboratório Vida Clara" e a pessoa "Clara").

### 2.5 Testes de segurança (D4)
- `tests/test_authz_matrix.py` na API: para cada rota da tabela do FastAPI com id na URL, a pessoa B pede o objeto da pessoa A e recebe `404` (nunca `200` nem `403`, para não confirmar que existe). Uma rota nova sem caso de teste faz o teste falhar.
- ZAP *baseline* no CI contra o build de produção (sem achados de risco alto ou médio); ZAP completo autenticado num workflow manual, com o relatório em `docs/security/`.

### 2.6 Backups (6.6, D3)
- `make backup`: `pg_dump` em formato próprio e cópia dos buckets, empacotados e cifrados com `age` para uma chave pública (a privada fica fora do repositório e da máquina do backup). Guarda 30 dias.
- `make restore-test`: restaura num banco e num armazenamento separados, roda as migrações em modo de conferência, conta as linhas por tabela e decifra um documento de amostra. Workflow semanal no CI com os dados sintéticos. Procedimento em `docs/runbooks/` e no vault.

### 2.7 Jurídico e governança (D5, D6)
- Página pública `/privacidade` (a política versionada, como os termos), link no rodapé, no cadastro e em Privacidade.
- `docs/legal/`: RIPD, registro das operações, operadores e o que recebem, memorando SaMD. Todos com o aviso "rascunho para revisão jurídica" no topo.

## 3. Telas no Penpot (PR 0)

Criadas antes do código, Desktop e Mobile:
- **Privacidade / Exportar:** pedido (com a senha), preparando, pronto (baixar, expira em), expirado.
- **Privacidade / Excluir conta:** passo 1 (o que é apagado, o que fica 30 dias nos backups, "Exportar antes"), passo 2 (senha, código, digitar EXCLUIR), erro.
- **Conta excluída** (tela pública depois da exclusão).
- **Privacidade / Atividade** com os filtros (D8).
- **Política de privacidade** (página pública, leitura longa, índice).
- Ajuste em Privacidade: "Exportar relatório (PDF)" leva a `/relatorio`.
- **Feito no PR 0 (30/12/2026, aprovado pelo Diego):** 14 pranchas. Desktop: Privacidade / Exportar / Confirmar (com a senha), Preparando, Pronta e Expirada; Privacidade / Excluir conta / Passo 1 e Passo 2; Conta excluída; Privacidade / Atividade com filtros; Política de privacidade. Mobile: Privacidade / Exportar / Pronta; Privacidade / Excluir conta / Passo 1 e Passo 2; Conta excluída; Política de privacidade. Nas pranchas de Privacidade que já existiam, "Exportar meus dados (JSON)" virou "Exportar meus dados" e "Exportar relatório (PDF)" virou "Relatório para a consulta (PDF)". **Diferença em relação a esta seção:** o estado de erro da exclusão fica nas mensagens de campo que as telas de senha e de código já têm (Penpot da Fase 1), sem prancha própria.

## 4. PRs

| PR | Conteúdo | Tarefas |
|---|---|---|
| 0 | Penpot: telas da seção 3 e este plano aprovado | 6.1, 6.2, 6.8 |
| 1 | Fim da guarda depois de revogar (D7): função de banco, varredura, auditoria, testes com o relógio adiantado · **Feito** | 6.1 |
| 2 | Exportação na API e no worker (D1): migração `exports`, rotas, ZIP com schema, cifra, link de uso único, e-mail, varredura · **Feito** | 6.1 |
| 3 | Web: exportar em Privacidade (estados do Penpot) e o relatório A4 ligado · **Feito** | 6.1 |
| 4 | Exclusão da conta na API e no worker (D2): reautenticação forte, *crypto-shredding*, cascata, objetos, recibo pseudônimo, e-mail · **Feito** | 6.1 |
| 5 | Web: excluir conta (dois passos) e a tela Conta excluída · **Feito** | 6.1 |
| 6 | Auditoria visível (D8): eventos novos e filtros · **Feito** | 6.2 |
| 7 | Endurecimento: cabeçalhos e CORS da API, cookies, limites por rota, saídas de rede (D9), Pillow, nome do laboratório na remoção de identificação | 6.3 |
| 8 | Autorização por objeto em todas as rotas e ZAP *baseline* no CI; ZAP completo manual (D4) | 6.5 |
| 9 | Backup cifrado e teste de restauração (D3), workflow semanal, runbook | 6.6 |
| 10 | Checklist ASVS 5.0 nível 2 completo, com evidência por item | 6.4 |
| 11 | Jurídico (D5, D6): página `/privacidade`, termos revisados, RIPD, registro das operações, operadores, memorando SaMD, Modified Abuse Monitoring | 6.8 |
| 12 | Plano de incidentes e simulação de mesa (D10), fecho da fase | 6.7 |

## 5. Testes e critérios de pronto
- **Definição de pronto (documento 06):** nenhuma vulnerabilidade alta ou crítica aberta; restauração testada; RIPD e textos aprovados (o advogado aprova; esta fase entrega os rascunhos e o lugar da aprovação); encarregado nomeado (D6).
- **Exportação:** o ZIP valida contra o schema; tem todos os documentos e resultados da série sintética; a pessoa B não baixa a exportação da A; o link vale uma vez e expira; o objeto some em 24 horas.
- **Exclusão:** depois de excluir, nenhuma linha da pessoa em nenhuma tabela (consulta por todas as tabelas com `user_id`), nenhum objeto nos buckets, sessões encerradas, o recibo pseudônimo existe e não leva ao e-mail.
- **Fim da guarda:** com o relógio adiantado 31 dias, os dados de saúde somem e a conta continua; aceitar de novo antes cancela.
- **Autorização:** matriz de todas as rotas com id; ZAP *baseline* sem risco alto ou médio.
- **Backup:** `make restore-test` verde no CI semanal.
- **e2e:** exportar e baixar; excluir a conta e não conseguir mais entrar; atividade com filtros; axe nas telas novas, desktop e celular.
- **Cobertura:** API e worker mantêm o piso de 90%.

## 6. Riscos

| Risco | Efeito | Mitigação |
|---|---|---|
| Exclusão por quem invadiu a conta | Perda dos dados da pessoa | Senha e segundo fator na confirmação; e-mail de confirmação; exportar oferecido antes |
| ZIP da exportação vazar | Todos os dados de saúde de uma vez | Cifrado com a chave da pessoa, 24 horas, link de uso único, senha para pedir, auditoria |
| Exclusão pela metade (objetos ficam) | Dado que deveria sumir | Chave destruída primeiro (objetos ilegíveis); tarefa com novas tentativas; teste que confere os buckets |
| Backup restaurado traz de volta quem foi excluído | Dado apagado volta | Lista de recibos de exclusão aplicada depois de restaurar (runbook) e PDFs sem chave |
| Textos jurídicos parecerem aprovados | Beta com termos sem revisão | Aviso "rascunho para revisão jurídica" no topo; o beta depende da aprovação (D5) |
| Falso positivo do ZAP travar o CI | PRs parados | Regras ajustadas num arquivo versionado, cada exceção com motivo |

## 7. Andamento

| PR | Situação |
|---|---|
| 0 · Penpot e plano | Feito (#89) |

## 8. Fontes

- ANVISA, [RDC nº 657/2022, software como dispositivo médico (SaMD), Perguntas e Respostas](https://www.gov.br/anvisa/pt-br/assuntos/noticias-anvisa/2022/software-como-dispositivo-medico-perguntas-e-respostas) e a [2ª versão do Perguntas e Respostas (2026)](https://www.gov.br/anvisa/pt-br/assuntos/noticias-anvisa/2026/anvisa-publica-nova-versao-de-perguntas-e-respostas-sobre-software-como-dispositivo-medico).
- ANPD, [Resolução CD/ANPD nº 15/2024, Regulamento de Comunicação de Incidente de Segurança](https://www.gov.br/anpd/pt-br/assuntos/noticias/anpd-aprova-o-regulamento-de-comunicacao-de-incidente-de-seguranca).
- ANPD, Resolução CD/ANPD nº 19/2024 (transferência internacional), já citada em [05 · Segurança e privacidade](../05-seguranca-e-privacidade.md).
