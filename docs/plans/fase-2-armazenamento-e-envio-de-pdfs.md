# Plano · Fase 2 · Armazenamento e envio de PDFs

- **Status:** concluída em 27/12/2026 (aprovada no mesmo dia; o Diego aceitou as recomendações D1 a D7, seção 1)
- **Base:** [06 · Planejamento](../06-planejamento-e-etapas.md) (tarefas 2.1 a 2.8), [02 · Arquitetura](../02-arquitetura.md), [03 · Modelo de dados](../03-modelo-de-dados.md), [05 · Segurança e privacidade](../05-seguranca-e-privacidade.md), [ADR 0003](../adr/0003-armazenamento-e-criptografia.md)
- **Objetivo:** cada pessoa tem um espaço privado e envia vários PDFs com segurança. O arquivo vai do navegador direto ao armazenamento, passa por validação e antivírus num processo isolado e fica guardado cifrado com uma chave só dela.
- **Duração:** 2 semanas, em 9 PRs pequenos. Cada PR passa no CI e atualiza README, docs e CHANGELOG.
- **Fora desta fase:** extração dos valores (Fase 3), consentimento de IA na prática (Fase 3), exclusão da conta com *crypto-shredding* (Fase 6), adaptador do Azure Blob e rede isolada de verdade no cluster (Fase 7).

## 1. Decisões (aceitas em 27/12/2026)

| # | Decisão | Opções | Recomendação |
|---|---|---|---|
| D1 | **Armazenamento local (substituir o MinIO)** | A imagem `minio/minio` do `docker-compose.yml` não existe mais: a MinIO parou de publicar imagens da edição comunitária em outubro de 2025, arquivou o repositório em abril de 2026 e apagou as imagens do Docker Hub em setembro de 2026. Hoje o `make up` falha nesse serviço. Alternativas com licença Apache-2.0 e mantidas: **SeaweedFS** (madura) ou **RustFS** (parecida com o MinIO, estável desde setembro de 2026). Compilar o MinIO a partir do código não tem mais correções de segurança | **SeaweedFS** só para desenvolvimento e CI. A API e o worker falam apenas S3 (`boto3`), atrás de uma interface `ObjectStore`, então trocar o servidor local não muda o código. O PR 1 confirma com teste real URL pré-assinada, CORS e regra de ciclo de vida; se algo falhar, RustFS |
| D2 | **Onde e como cifrar cada PDF com a chave da pessoa** | (a) **Cifrar na aplicação depois do antivírus**: o navegador envia para uma área de quarentena; o worker valida, cifra com AES-256-GCM usando uma chave de dados da pessoa (DEK), guarda o objeto final e apaga a quarentena. A DEK fica no banco embrulhada por uma chave mestra (KEK), que vem do ambiente agora e do Key Vault na Fase 7. Ver e baixar passam pela API, que decifra. (b) **SSE-KMS com uma chave por pessoa no provedor**: depende do provedor (uma chave KMS por pessoa na AWS tem custo mensal por chave; o Azure limita os *encryption scopes* por conta; o KES do MinIO também foi descontinuado) e não há equivalente local | **(a)**: funciona igual em qualquer nuvem e no computador, a exclusão vira apagar uma linha (a DEK) e a quarentena nunca tem dado decifrado guardado por mais de 24 h. O custo é a leitura passar pela API (o envio continua direto). Vira a ADR 0007, que atualiza a ADR 0003 |
| D3 | **Limites** | Por arquivo, por lote, por pessoa e por hora | 20 MB e 100 páginas por PDF (a tela já diz "PDF até 20 MB"), 20 arquivos por lote, 500 documentos ou 2 GB por pessoa, 60 envios por hora. Tudo por configuração |
| D4 | **Consentimento de IA** | Pedir no primeiro envio (o que dizia o plano da Fase 1) ou só quando houver IA | Na Fase 2 nada é lido por IA. Enviar exige só o consentimento de dados de saúde ativo; o pedido de `ai_processing` passa para a Fase 3, antes da primeira extração |
| D5 | **"Retomada" do envio** | Envio em partes (*multipart*, retoma de onde parou) ou envio único com nova tentativa automática | Até 20 MB, **envio único** por URL pré-assinada, com barra de progresso, cancelar e até 3 novas tentativas automáticas desde o começo. O envio em partes fica para quando o limite crescer |
| D6 | **Arquivo repetido** | Guardar de novo ou reaproveitar | Mesmo SHA-256 da mesma pessoa: não envia de novo; a API devolve o documento existente (`409 duplicate` com o id) e a tela diz "Você já enviou este arquivo em <data>". Nunca comparar entre pessoas diferentes (revelaria que outra pessoa tem o mesmo laudo) |
| D7 | **Isolamento da validação** | Contêiner sem rede desde já, ou processo isolado agora e contêiner na Fase 7 | Agora: o worker lê o PDF num **subprocesso** com limite de CPU, memória e tempo, sem acesso ao banco nem às chaves, e o antivírus é o ClamAV (`clamd`). Na Fase 7: o mesmo subprocesso vira um contêiner sem rede e sem privilégios (`NetworkPolicy`) |

## 2. Desenho técnico

### 2.1 Fluxo do envio
1. A tela pede `POST /v1/documents` com nome, tamanho e SHA-256 (calculado no navegador com `crypto.subtle`). A API confere o consentimento de dados de saúde, os limites (D3) e a duplicidade (D6), cria o documento `pending` e devolve uma URL pré-assinada **PUT** de 5 minutos para `quarantine/<user_id>/<document_id>`, assinando `Content-Type: application/pdf`, `Content-Length` e `x-amz-checksum-sha256`.
2. O navegador envia o arquivo direto ao armazenamento (a API não recebe o binário) e chama `POST /v1/documents/{id}/complete`. A API confere que o objeto existe e tem o tamanho declarado, marca `uploaded` e enfileira a tarefa do worker. Repetir o `complete` não enfileira duas vezes.
3. O worker baixa da quarentena e, no subprocesso isolado, confere: assinatura `%PDF-`, tamanho, SHA-256, número de páginas, PDF legível, sem criptografia nem JavaScript embutido. Depois passa pelo ClamAV. Recusado: `rejected` com o motivo (`not_pdf`, `too_large`, `too_many_pages`, `encrypted`, `malware`, `corrupted`, `hash_mismatch`), e o objeto da quarentena é apagado.
4. Aprovado: cifra com a DEK da pessoa (AES-256-GCM, id do documento como dado associado), grava em `users/<user_id>/<document_id>`, apaga a quarentena e marca `stored`. Na Fase 3 a mesma cadeia segue para a extração.
5. Pendentes que nunca completam expiram: documento `pending` com mais de 1 hora vira `expired`, e a regra de ciclo de vida apaga qualquer objeto da quarentena com mais de 24 horas.

Nenhum nome de arquivo vai para a chave do objeto nem para os logs; o nome fica cifrado no banco (`filename_enc`).

### 2.2 Chaves (D2)
- Tabela `user_keys`: `user_id`, `wrapped_dek` (DEK de 32 bytes cifrada com a KEK por AES-256-GCM, com o id da pessoa como dado associado), `kek_version`, `created_at`. Criada no primeiro envio.
- KEK em `HB_STORAGE_KEK` (32 bytes, base64), diferente de `HB_DATA_ENCRYPTION_KEY`; na Fase 7, no Key Vault. Trocar a KEK reembrulha as DEKs sem tocar nos arquivos (`kek_version`); um teste cobre a rotação.
- A API e o worker decifram a DEK só na memória, por requisição.

### 2.3 Ver e baixar
A página pede `POST /v1/documents/{id}/link` (autenticado) e abre numa aba nova a URL devolvida, que vale 60 s e uma vez só: o token de acesso fica só na memória, e uma aba nova não teria como mandá-lo. `GET /v1/documents/{id}/content?t=...` devolve o PDF decifrado com `Content-Disposition` (`inline` para ver, `attachment` para baixar), `Content-Type: application/pdf`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store` e CSP `default-src 'none'`. A ideia inicial de CSP `sandbox` caiu: o Chrome recusa o PDF com ela (`ERR_BLOCKED_BY_CLIENT`). O proxy do Next repassa os cabeçalhos do PDF e dá 60 s para esse caminho.

### 2.4 Progresso em tempo real (tarefa 2.6)
- `processing_events` (`document_id`, `stage`, `status`, `detail`, `at`), com RLS.
- `GET /v1/documents/events` em *Server-Sent Events*: eventos dos documentos da pessoa, pulsação a cada 15 s, fecha em 5 min e retoma com `Last-Event-ID`. O worker publica no Redis (*pub/sub*) e a API repassa.
- O `EventSource` do navegador não envia `Authorization`, então a tela lê o fluxo com `fetch` (que envia o token da memória). O proxy do Next ganha uma exceção para esse caminho: fluxo sem o tempo limite de 15 s. Sem fluxo (rede ruim), a tela consulta `GET /v1/documents` a cada 5 s.

### 2.5 API (prefixo `/v1`, todas com `Authorization: Bearer` e `no-store`)
`POST /documents` · `POST /documents/{id}/complete` · `DELETE /documents/{id}` (cancela um envio ou exclui) · `GET /documents` (paginado por cursor) · `GET /documents/{id}` · `POST /documents/{id}/link` · `GET /documents/{id}/content` · `GET /documents/events` · `GET /documents/usage` (uso e limites).

Excluir apaga o objeto final e o da quarentena, as linhas do documento e os eventos, e grava `document_deleted` na auditoria (sem o nome do arquivo).

### 2.6 Banco
- `documents` como no documento 03, com os estados `pending`, `uploaded`, `scanning`, `stored`, `rejected`, `expired` (os da Fase 3 entram depois), `reject_reason`, `sha256` único por pessoa e `quarantine_key` e `storage_key` separados.
- RLS em `documents`, `processing_events` e `user_keys`, com o teste de dois usuários em todas as rotas. O worker usa o papel `hb_worker` (novo): sem `BYPASSRLS`, declara o dono do documento em cada transação.

### 2.7 Web e CSP
- O envio usa `XMLHttpRequest` (o `fetch` ainda não informa o progresso do envio), até 3 arquivos ao mesmo tempo e os outros em fila.
- `connect-src` da CSP passa a incluir a origem do armazenamento (`HB_STORAGE_PUBLIC_URL`). O bucket aceita CORS só da origem da web, só `PUT`, só os cabeçalhos assinados. A ADR 0006 ganha uma nota.

### 2.8 Infra local
- `docker-compose.yml`: SeaweedFS no lugar do MinIO (D1), com criação dos buckets e da regra de ciclo de vida por script; ClamAV com `clamd`.
- O ClamAV usa a porta 3310, a mesma da web nos testes e2e: a porta local do ClamAV muda para 3311.
- O CI ganha SeaweedFS e ClamAV como serviços. Para o teste com EICAR, a assinatura de teste é montada em tempo de execução, nunca guardada no repositório (o gitleaks e o próprio antivírus acusariam).

## 3. Telas no Penpot (PR 0)

Já existe "Documentos" (desktop e mobile) com área de envio, "Como funciona" e a lista. **Faltam:** envio em andamento (lista de arquivos com barra, cancelar e tentar de novo), estados de cada arquivo (na fila, enviando, verificando, guardado, recusado com o motivo em linguagem simples, repetido, limite atingido), consentimento de dados de saúde revogado (envio bloqueado, com link para Privacidade), estado vazio, confirmação de exclusão e o uso do espaço ("12 de 500 documentos · 48 MB de 2 GB"). Mesmos tokens e componentes; foco visível, alvo de 44 px, estado anunciado por `aria-live`, nada só pela cor.

## 4. Sequência de PRs

| PR | Conteúdo | Tarefa | Fecha quando |
|---|---|---|---|
| 0 | Telas que faltam no Penpot | 2.3, 2.7 | telas revisadas por você |
| 1 | Infra: SeaweedFS no lugar do MinIO, buckets e ciclo de vida, ClamAV na porta 3311, serviços no CI; interface `ObjectStore` (S3) com teste de URL pré-assinada e CORS | 2.1 | `make up` volta a funcionar e o teste real passa |
| 2 | Banco: `documents`, `processing_events`, `user_keys`, papel `hb_worker`, RLS; chaves por pessoa (DEK embrulhada, rotação da KEK); ADR 0007 | 2.1 | teste de isolamento e de rotação verdes |
| 3 | API: `POST /documents`, `complete`, limites, duplicidade, consentimento, cancelar | 2.2, 2.4, 2.8 | URL pré-assinada expira; B não usa a URL nem o id de A |
| 4 | Worker: download da quarentena, validação no subprocesso isolado, ClamAV, cifra e grava, expiração dos pendentes | 2.5 | EICAR recusado; PDF falso, cifrado e com JavaScript recusados |
| 5 | API: ver e baixar decifrando (link de uso único), `GET /documents/usage` (lista, detalhe e exclusão entraram no PR 3) | 2.7 | B recebe 404 no conteúdo de A; o PDF baixado é igual ao enviado |
| 6 | Eventos de processamento e SSE (Redis *pub/sub*), exceções de fluxo no proxy do Next | 2.6 | evento chega ao navegador em menos de 1 s |
| 7 | Web: tela Documentos com envio múltiplo, progresso, cancelar, tentar de novo, lista, ver, baixar, excluir; CSP `connect-src` | 2.3, 2.7 | telas iguais ao Penpot |
| 8 | e2e (20 PDFs sintéticos ao mesmo tempo, EICAR, exclusão, isolamento), checklist ASVS 5.0 do capítulo V5 (arquivos), documentação e fecho | fecho | definição de pronto |

Ordem: 0 e 1 em paralelo; 2 depende de 1; 3 e 4 dependem de 2; 5 depende de 4; 6 depende de 4; 7 depende de 0, 3, 5 e 6; 8 por último.

## 5. Testes e critérios de pronto

- **Definição de pronto (documento 06):** 20 PDFs enviados ao mesmo tempo sem passar binário pela API no envio; EICAR recusado; URL pré-assinada expira; usuário B não acessa o objeto do A (teste automatizado); exclusão apaga objeto e linhas.
- **Isolamento:** cada rota testada com dois usuários; a chave do objeto de A não serve com a URL de B; a DEK de A não decifra o arquivo de B (dado associado).
- **Arquivos maliciosos:** PDF renomeado, PDF cifrado, PDF com JavaScript, PDF que estoura o limite de páginas, *zip bomb* dentro do PDF (o subprocesso morre no limite de memória e o documento vira `rejected`), EICAR.
- **Integridade:** SHA-256 diferente do declarado vira `hash_mismatch`; objeto trocado na quarentena depois do `complete` é recusado.
- **Limites:** 21.º arquivo do lote, 501.º documento, 2 GB, 61.º envio da hora; resposta `429` ou `409` com o código certo.
- **Conformidade:** checklist OWASP ASVS 5.0, capítulo V5 (arquivos), item a item, como foi feito com V6 e V7.
- **Cobertura:** a API e o worker mantêm o piso de 90%.

## 6. Riscos

| Risco | Efeito | Mitigação |
|---|---|---|
| PDF malicioso explora o leitor de PDF | Execução de código no worker | Subprocesso com limites e sem chaves (D7), bibliotecas atualizadas, Trivy no CI; contêiner sem rede na Fase 7 |
| Chave mestra vazada | Todos os arquivos expostos | KEK separada da chave das colunas, nunca em log, rotação testada; Key Vault na Fase 7 |
| Servidor S3 local se comporta diferente da nuvem | Erro só em produção | Código só com a API S3 padrão; o adaptador da nuvem escolhida ganha os mesmos testes na Fase 7 |
| ClamAV pesado (cerca de 1 GB de RAM) | Máquina de desenvolvimento lenta | Serviço opcional no `make up` (perfil `antivirus`), obrigatório no CI |
| Fase maior que 2 semanas | Atraso | SSE (PR 6) pode virar consulta a cada 5 s sem travar o resto |

## 7. Andamento

| PR | Estado |
|---|---|
| Plano | Aprovado em 27/12/2026 (PR #31) |
| 0 · Telas no Penpot | Feito: Documentos / Enviando, Vazio, Envio bloqueado e Excluir, desktop e mobile |
| 1 · Infra: SeaweedFS, buckets, CORS, ciclo de vida, ClamAV no perfil `antivirus`, `ObjectStore` com teste real | Feito (PR #32). ClamAV entra no CI no PR 4 |
| 2 · Banco, papel `hb_worker`, RLS, chaves por pessoa, rotação da KEK, ADR 0007 | Feito (PR #33) |
| 3 · API: registro do envio, URL pré-assinada, conclusão e fila, limites, duplicidade, consentimento; também lista, detalhe e exclusão (adiantados do PR 5) | Feito (PR #34) |
| 4 · Worker: validação isolada (`pypdf`), ClamAV, cifra e guarda, varredura de parados e expirados; ClamAV no CI | Feito (PR #35) |
| 5 · Ver e baixar por link de uso único, uso do espaço, cabeçalhos do PDF no proxy | Feito (PR #36) |
| 6 · Progresso em tempo real: eventos publicados no Redis pela API e pelo worker, rota SSE com retomada, proxy sem o tempo limite curto | Feito (PR #37) |
| 7 · Web: tela Documentos (envio múltiplo direto ao armazenamento, progresso, cancelar e tentar de novo, lista, ver, baixar, excluir, vazio, envio pausado), CSP `connect-src` | Feito (PR #38) |
| 8 · e2e (20 PDFs, EICAR, ver, baixar, excluir, isolamento, axe, celular), checklist ASVS 5.0 V5, e2e no CI com worker, SeaweedFS e ClamAV | Em revisão |
| **Fase 2** | **Concluída em 27/12/2026** com o merge do PR 8. Checklist em [`security/asvs-5-arquivos.md`](../security/asvs-5-arquivos.md), com 3 pendências para as Fases 3 e 7 |
