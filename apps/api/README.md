# apps/api

API do Health Body (Python 3.12, FastAPI, Pydantic v2): autenticação, regras de negócio, URLs pré-assinadas, dashboard e trilha de auditoria.

**Status:** base da Fase 1 com as tabelas de identidade (migração `0002`, RLS por usuário): `GET /health` (processo), `GET /ready` (banco), erros `application/problem+json`, logs JSON sem dados pessoais, SQLAlchemy assíncrono e Alembic. Rotas de identidade já prontas: `POST /v1/auth/register`, `/verify-email` e `/resend-verification`. O restante entra nos próximos PRs do [plano da Fase 1](../../docs/plans/fase-1-identidade-e-cadastro.md).

| Comando | O que faz |
|---|---|
| `uv sync` | Cria o ambiente e instala as versões fixas do `uv.lock` |
| `make run` | Sobe a API em `http://localhost:8000` (docs em `/docs`), lendo o `.env` da raiz |
| `uv run ruff check . && uv run ruff format --check .` | Lint e formatação |
| `uv run mypy` | Tipos (modo estrito) |
| `uv run pytest` | Testes |

Configuração por variáveis de ambiente com prefixo `HB_` (ver `src/health_body_api/config.py`). Segredos nunca têm valor padrão no código.

## Banco

| Comando (na raiz) | O que faz |
|---|---|
| `make up` | Sobe PostgreSQL, Redis, SeaweedFS e Mailpit (precisa do `.env`, copiado de `.env.example`) |
| `make db-init` | Cria ou atualiza os papéis `hb_migrator`, `hb_app` e `hb_worker` (em volume novo isso já acontece sozinho; depois de atualizar o `.env`, recrie o contêiner do PostgreSQL com `docker compose up -d --force-recreate postgres` para ele ver as senhas novas) |
| `make migrate` | Aplica as migrações como `hb_migrator` e carrega o catálogo de analitos |
| `make catalog` | Valida e carrega só o catálogo (`catalog/analytes`); pode repetir |

`HB_DATABASE_URL` (papel `hb_app`) é o que a API usa; `HB_WORKER_DATABASE_URL` (papel `hb_worker`), o worker; `HB_MIGRATION_DATABASE_URL` (papel `hb_migrator`) só o Alembic e os scripts de manutenção usam. Para criar uma migração: `cd apps/api && uv run alembic revision -m "descrição"`. Toda tabela com dados de usuário leva RLS; veja [03 · Modelo de dados](../../docs/03-modelo-de-dados.md).

Os testes marcados `db` rodam contra o PostgreSQL real e provam o isolamento por RLS com o papel `hb_app`. Sem o banco eles são ignorados; com `HB_REQUIRE_DB=1` (como no CI) a falta do banco é falha.

## Cadastro e verificação de e-mail

| Rota | O que faz |
|---|---|
| `POST /v1/auth/register` | Cria a conta (e-mail, nome de exibição, senha, data de nascimento, aceite dos termos e dos dados de saúde, com a versão do texto mostrada). Sempre `202 {"status":"verification_sent"}`, exista o e-mail ou não |
| `POST /v1/auth/verify-email` | Confirma o e-mail com o token do link (`{"token": "..."}`). `200` ou `400` com a mesma resposta para qualquer token inválido, expirado ou já usado |
| `POST /v1/auth/resend-verification` | Novo link para conta não verificada (o anterior deixa de valer). Sempre `202`, sem revelar se a conta existe |

- Senha: 12 a 128 caracteres, sem conter o início do e-mail, e nota 3 ou mais no zxcvbn. Se a senha passa nessas regras, a API confere se ela aparece em vazamentos pela [Pwned Passwords](https://haveibeenpwned.com/API/v3#PwnedPasswords) com *k-anonymity* (só os 5 primeiros caracteres do SHA-1 saem, com preenchimento na resposta); vale no cadastro, na troca e na redefinição. Serviço fora ou lento (`HB_PWNED_PASSWORDS_TIMEOUT_SECONDS`, 2 s) não bloqueia ninguém; `HB_PWNED_PASSWORDS_URL` vazio desliga (testes e e2e). Erros devolvem só códigos (`password_too_short`, `password_too_weak`, `password_contains_email`, `password_too_long`, `password_breached`), nunca o valor enviado.
- O link do e-mail é `<HB_WEB_BASE_URL>/verificar-email#token=<id>.<segredo>`: o fragmento não vai ao servidor nem ao `Referer`. Só o SHA-256 do segredo fica no banco; vale 24 h e uma vez.
- O e-mail sai em segundo plano: falha no SMTP não muda a resposta. Em desenvolvimento, veja as mensagens em `http://127.0.0.1:8125` (Mailpit).
- Limites de requisição: veja a seção seguinte.
- Configuração: `HB_IP_HASH_KEY` (obrigatória em staging e produção), `HB_SMTP_*`, `HB_MAIL_FROM`, `HB_WEB_BASE_URL`, `HB_EMAIL_VERIFY_TTL_HOURS` e `HB_ARGON2_*` (calibrar na máquina de produção).

## Login, sessão e limites

| Rota | O que faz |
|---|---|
| `POST /v1/auth/login` | E-mail e senha. `200` com `access_token` (JWT, 10 min) e cookie `hb_refresh`; ou `status=mfa_required` com `mfa_token` (5 min) e nenhuma sessão. segunda etapa em `/v1/auth/mfa/verify` |
| `POST /v1/auth/refresh` | Troca o cookie por novo `access_token` e novo cookie (rotativo) |
| `POST /v1/auth/logout` | Revoga a sessão atual |
| `POST /v1/auth/logout-all` | Revoga todas as sessões do usuário (exige `Authorization: Bearer`) |
| `GET /v1/me` | Dados da conta autenticada |

- **Erros de login**: senha errada, e-mail inexistente e conta bloqueada dão o mesmo `401 invalid_credentials`. E-mail não verificado (com senha correta) dá `403 email_not_verified`. E-mail inexistente também executa uma verificação argon2 descartável.
- **Access token**: JWT HS256, `typ`, `iss` e `exp` obrigatórios, algoritmo fixo; só em memória no navegador.
- **Refresh token**: opaco `<user_id>.<segredo>`, só o SHA-256 no banco, cookie `HttpOnly; Secure; SameSite=Strict`. Rotaciona a cada uso. Reuso de um token já usado fora da janela de 10 s revoga a sessão inteira; dentro da janela só é recusado (duas abas). Ocioso por 14 dias expira; teto absoluto de 30 dias.
- **Revogação**: a sessão é conferida no banco a cada requisição autenticada (efeito imediato), junto com o estado da conta: conta bloqueada perde todas as sessões na hora (ASVS 7.4.2).
- **CSRF** nas rotas com cookie: exige o cabeçalho `X-Requested-With: health-body` e `Origin` igual a `HB_WEB_BASE_URL`.
- **Limites (Redis)**: 5 falhas em 15 min bloqueiam a conta por 60, 300, 900 e 3600 s (progressivo, memória de 24 h; vale igual para e-mail inexistente); 30 falhas de login por IP em 15 min; 5 cadastros e 10 reenvios por IP por hora; no máximo 3 e-mails de segurança por endereço por hora (excedente é omitido sem mudar a resposta). Excesso dá `429` com `Retry-After`. **Redis fora do ar dá `503` (falha fechada).** O aviso de bloqueio vai só ao dono da conta.
- **IP real**: `HB_TRUSTED_PROXY_COUNT` (padrão 0 ignora `X-Forwarded-For`; com N proxies usa o N-ésimo valor da direita). IP só entra no banco como HMAC.
- **Configuração nova**: `HB_JWT_SECRET` (mínimo 32 caracteres), `HB_REDIS_URL`, `HB_COOKIE_SECURE`, `HB_REFRESH_COOKIE_PATH` (`/api/v1/auth` atrás do proxy do Next), `HB_TRUSTED_PROXY_COUNT`, `HB_LOCKOUT_*`, `HB_LOGIN_IP_FAILURES_LIMIT`, `HB_REGISTER_IP_LIMIT`, `HB_RESEND_IP_LIMIT`, `HB_MAIL_ADDRESS_LIMIT`, `HB_REFRESH_*`. Em staging e produção `HB_IP_HASH_KEY`, `HB_JWT_SECRET` e `HB_REDIS_URL` são obrigatórios e `HB_COOKIE_SECURE=false` é recusado.

## Verificação em duas etapas (MFA)

| Rota | O que faz |
|---|---|
| `POST /v1/auth/mfa/enroll` | (autenticado) Gera o segredo, ainda inativo, e o `otpauth_uri` do QR code. Refaz se ainda não foi ativado; `409` se já está ativo |
| `POST /v1/auth/mfa/activate` | (autenticado) `{"code", "password"}`: senha atual e código do app ligam o MFA e devolve os 10 códigos de recuperação, **só nesta resposta** |
| `POST /v1/auth/mfa/verify` | Segunda etapa do login: `{"mfa_token", "code"}` ou `{"mfa_token", "recovery_code"}`. Cria a sessão e o cookie como o login. Com código de recuperação, devolve `recovery_codes_left` |
| `POST /v1/auth/mfa/recovery-codes` | (autenticado) `{"code", "password"}` gera 10 códigos novos e invalida os antigos |
| `DELETE /v1/auth/mfa` | (autenticado) `{"password", "code"}` ou `{"password", "recovery_code"}` desliga o MFA e apaga segredo e códigos |

- TOTP de 6 dígitos, 30 s, janela de ±1 passo (`pyotp`). O segredo fica cifrado na coluna com AES-256-GCM, com o id do usuário como dado associado: o valor copiado para a linha de outro usuário não decifra. Formato do valor: 1 byte de versão, nonce de 12 bytes e texto cifrado.
- Cada código TOTP vale uma vez: grava-se o último passo aceito (`mfa_last_used_step`) numa instrução atômica; passos menores ou iguais são recusados. Duas requisições simultâneas com o mesmo código: uma vence.
- Códigos de recuperação: 12 caracteres (`xxxx-xxxx-xxxx`, sem caracteres ambíguos, cerca de 58 bits), guardados com **argon2id com sal** (19 MiB, 2 passadas: ASVS 6.5.2 pede hash de senha para segredos com menos de 112 bits), uso único; maiúsculas, espaços e hífens são tolerados. Para conferir, a API testa o código contra todos os não usados da pessoa (até 10).
- Mudar a configuração do MFA pede a senha de novo (ASVS 7.5.1): ativar, gerar códigos novos e desativar. Senha errada conta no mesmo limite da troca de senha (5 em 15 min). Cada mudança avisa o dono por e-mail (ASVS 6.3.7), sem códigos nem chave no texto.
- Erros de código (login, ativação, novos códigos, desativação) contam num limite único por usuário: 5 em 10 minutos, depois `429 mfa_locked` com `Retry-After`, até com o código certo. Acertar zera. Redis fora do ar dá `503`.
- O `mfa_token` (JWT `typ=mfa`, 5 min) não serve como token de acesso e vice-versa. Conta bloqueada ou que desligou o MFA depois do desafio recebe `401 invalid_challenge`.
- Auditoria: `mfa_enroll_started`, `mfa_enabled`, `mfa_failed`, `login_mfa_recovery`, `mfa_recovery_regenerated`, `mfa_disabled`; nunca o código.
- Configuração: `HB_DATA_ENCRYPTION_KEY` (32 bytes em base64; obrigatória em staging e produção), `HB_MFA_ISSUER`, `HB_MFA_ATTEMPTS_LIMIT`, `HB_MFA_ATTEMPTS_WINDOW_SECONDS`. Gerar: `python3 -c "import base64,os;print(base64.b64encode(os.urandom(32)).decode())"`. **Perder a chave torna os segredos do MFA ilegíveis**: guarde-a no cofre com cópia. Trocar a chave exige recifrar as colunas (rotação fica para a Fase 7).

## Recuperação de senha

| Rota | O que faz |
|---|---|
| `POST /v1/auth/password/forgot` | `{"email"}`. Sempre `202 {"status":"reset_sent"}`; só conta ativa recebe o e-mail |
| `POST /v1/auth/password/reset` | `{"token", "password"}`. `200 {"status":"password_reset"}`, `400 invalid_link` (malformado, desconhecido, expirado, já usado ou de outra finalidade) ou `422` com os códigos da política de senha |

- Link `<HB_WEB_BASE_URL>/nova-senha#token=<id>.<segredo>`, válido por 30 minutos e uma vez; só o SHA-256 fica no banco. Um pedido novo invalida o link anterior.
- O link é conferido antes da senha: link ruim responde `400` mesmo com senha fraca. Senha recusada pela política **não gasta o link**.
- Redefinir: troca a senha (argon2id), consome o link na mesma transação (dois cliques simultâneos, um vence), **revoga todas as sessões**, libera o bloqueio de login da conta, confirma o e-mail de quem ainda não tinha confirmado (o link prova a posse da caixa) e envia o aviso "senha alterada". O MFA continua ativo.
- Limites: 10 pedidos e 20 redefinições por IP por hora (`HB_FORGOT_IP_LIMIT`, `HB_RESET_IP_LIMIT`); no máximo 3 e-mails de segurança por endereço por hora (compartilhado com cadastro e aviso de bloqueio). Configuração: `HB_PASSWORD_RESET_TTL_MINUTES`.

## Conta, consentimentos, perfil, sessões e auditoria

Todas exigem `Authorization: Bearer` e respondem `Cache-Control: no-store`. A RLS limita cada consulta ao usuário do token.

| Rota | O que faz |
|---|---|
| `GET /v1/me` | Dados da conta: `display_name`, datas de confirmação do e-mail, de ativação do MFA e da última troca de senha, e `mfa_recovery_codes_left` (com MFA ativo) |
| `POST /v1/me/password` | `{"current_password", "new_password"}` troca a senha com a sessão aberta. Senha atual errada: `400 invalid_current_password`; 5 erros em 15 min dão `429 reauth_locked`. A senha nova passa pela política (`422`, campo `new_password`). Encerra **todas** as sessões, inclusive esta, e devolve uma sessão nova (`access_token`, `expires_in` e cookie `hb_refresh`; ASVS 7.2.4), com `sessions_ended` contando só as outras. Avisa por e-mail e audita |
| `PATCH /v1/me` | `{"display_name"}` muda o nome de exibição (1 a 60 caracteres depois de juntar espaços, NFC, sem caracteres de controle ou de formatação). E-mail e senha têm fluxos próprios |
| `GET /v1/me/consents` | Estado de cada tipo (`terms`, `health_data`, `ai_processing`, `ai_insights`): ativo, versão aceita, versão vigente, `needs_reaccept`, `revocable`; histórico completo; `health_data_retained_until` quando o consentimento de saúde está revogado |
| `POST /v1/me/consents` | `{"type", "version"}` aceita ou reaceita. A versão precisa ser a vigente (`409 consent_version_outdated`). Reaceitar numa versão nova encerra o registro antigo; repetir o aceite não duplica. `ai_processing` e `ai_insights` exigem `health_data` ativo (`409 consent_required`); um não depende do outro |
| `DELETE /v1/me/consents/{type}` | Revoga `health_data` (e junto `ai_processing` e `ai_insights`), só `ai_processing` ou só `ai_insights`. Quando `ai_insights` é revogado (direto ou em cascata), os insights já escritos são apagados na mesma transação (D2). Revogar `health_data` agenda o fim da guarda em `health_data_purges` (30 dias, `health_data_retention_days`); reaceitar antes disso cancela o agendamento (Fase 6, D7). `terms` dá `409 terms_not_revocable`: deixar de aceitar os termos é excluir a conta (Fase 6) |
| `GET /v1/me/profile` | Perfil de saúde. Funciona com o consentimento revogado (o titular sempre vê os próprios dados) |
| `PUT /v1/me/profile` | Substitui o perfil inteiro (`birth_date`, `sex_at_birth`, `height_cm` 50 a 250, `weight_kg` 10 a 500 com 2 casas, `timezone` IANA). Exige `health_data` ativo (`403 consent_required`). Data de nascimento entre 1900-01-01 e hoje no fuso informado |
| `GET /v1/me/sessions` | Sessões ativas: rótulo do aparelho ("Chrome no Linux"), criação, último uso e `current`. Sem IP nem User-Agent |
| `DELETE /v1/me/sessions` | Encerra todas as sessões menos a atual ("Sair de todos os outros dispositivos") e devolve quantas |
| `DELETE /v1/me/sessions/{id}` | Encerra uma sessão. Sessão já encerrada ou de outra pessoa dá `404` |
| `POST /v1/me/delete` | Fase 6 (D2): exclui a conta na hora. `{"password", "confirmation": "EXCLUIR"}` e, com a verificação em duas etapas ativa, `code` ou `recovery_code` (`400 mfa_required`, `400 invalid_code`). Senha errada conta no limite da troca de senha (`429 reauth_locked`). A função `delete_account` grava o recibo pseudônimo (`deletion_receipts`, HMAC do id com `HB_IP_HASH_KEY` e contexto próprio), destrói a chave da pessoa, apaga a auditoria e a conta em cascata (sessões incluídas). Depois: `health_body.delete_account_objects` na fila (sem fila, a API apaga a pasta da pessoa nos buckets), os contadores da pessoa somem do Redis e o e-mail "Sua conta no Health Body foi excluída" vai ao endereço lido antes. `204` e o cookie de refresh apagado |
| `POST /v1/me/exports` | Fase 6 (D1): `{"password"}` pede a exportação dos dados e responde `202` com o pedido `pending`. Senha errada: `400 invalid_current_password`, no mesmo limite da troca de senha (`429 reauth_locked`). Um em andamento (`409 export_in_progress`) e um a cada `HB_EXPORT_INTERVAL_SECONDS` (`429 export_rate_limited` com `Retry-After`). Cria a chave da pessoa se ainda não houver, grava `export_requested` e põe `health_body.build_export` na fila (`HB_EXPORT_TASK`) |
| `GET /v1/me/exports` | Os 10 pedidos mais novos (estado, pronto em, expira em, baixado em, tamanho, documentos) e `next_allowed_at`. Pronto e vencido aparece `expired` antes de a varredura passar |
| `POST /v1/me/exports/{id}/link` | Link de uso único (`HB_DOWNLOAD_LINK_TTL_SECONDS`) para baixar o ZIP: `409 export_not_ready`, `410 export_expired`. O link leva o tipo (`export`): um link de PDF não abre a exportação, nem o contrário |
| `GET /v1/me/exports/{id}/content?t=` | Sem token de acesso: vale o link. Decifra o ZIP com a chave da pessoa, grava `export_downloaded` e responde `application/zip`, `attachment; filename="health-body-dados-AAAA-MM-DD.zip"`, com os mesmos cabeçalhos do PDF |
| `GET /v1/me/audit` | Eventos da conta do mais novo ao mais antigo (`limit` de 1 a 100, `before` para a página seguinte). Filtros (Fase 6, D8): `category` (`access`, `documents`, `privacy`, `security`, grupos em `audit.CATEGORIES`) e `days` (1 a 3650). Sem IP; `detail` só nos consentimentos (`tipo@versão`), `device` só nos logins (rótulo do aparelho da sessão), `category` em todo evento com grupo e `document` (nome do PDF) nos eventos de documento, exame e resultado que ainda existem |

- Revogar o consentimento de dados de saúde **não apaga** nada: os dados ficam 30 dias (`HB_HEALTH_DATA_RETENTION_DAYS`) e a eliminação, inclusive "excluir tudo agora", chega na Fase 6. Reaceitar antes do prazo cancela a contagem.
- A data de nascimento fica cifrada como o segredo do MFA (AES-256-GCM com o id do usuário como dado associado, `HB_DATA_ENCRYPTION_KEY`). Valor copiado para o perfil de outra pessoa não decifra: a API responde 500 em vez de mostrar dado alheio.
- **Idade mínima de 18 anos**: o cadastro exige `birth_date` e recusa menores (`422`, `birth_date: underage`) antes de saber se o e-mail existe, sem criar conta nem enviar e-mail. A data vai cifrada para o perfil na mesma transação. O perfil também não aceita data de menor e não pode ficar sem data. Idade calculada no fuso `HB_DEFAULT_TIMEZONE` no cadastro e no fuso da pessoa no perfil; quem nasceu em 29/02 faz 18 anos em 01/03 nos anos comuns. Configuração: `HB_MIN_AGE_YEARS`.

## Armazenamento de arquivos (Fase 2)

Interface `ObjectStore` em `src/health_body_api/storage.py`, só com a API S3 padrão (`boto3`). No desenvolvimento e no CI o servidor é o **SeaweedFS** (`make up`), porque o MinIO deixou de publicar imagens; na Fase 7 entra o armazenamento da nuvem escolhida, com os mesmos testes.

- **Duas áreas:** `HB_S3_QUARANTINE_BUCKET` recebe o envio do navegador e guarda o arquivo só até o antivírus (regra de ciclo de vida apaga tudo com mais de `HB_QUARANTINE_EXPIRE_DAYS`, 1 dia); `HB_S3_DOCUMENTS_BUCKET` guarda os documentos cifrados e nunca é acessado pelo navegador. Nada é público: sem assinatura, tudo dá `403`.
- **URL de envio:** PUT pré-assinado de `HB_UPLOAD_URL_TTL_SECONDS` (5 min) que amarra `Content-Type: application/pdf`, o tamanho e o SHA-256 (`x-amz-checksum-sha256`). Conteúdo diferente do hash dá `400 BadDigest`; tipo, tamanho ou cabeçalho diferentes dão `403`. A URL não serve para ler nem para outra chave.
- **Endereços:** `HB_S3_ENDPOINT_URL` é como a API e o worker chegam ao armazenamento; `HB_S3_PUBLIC_URL`, como o navegador chega (vai na assinatura, então tem de ser o endereço que ele usa).
- **CORS:** só a quarentena, só da origem de `HB_WEB_BASE_URL`, só `PUT` e só os dois cabeçalhos assinados. O CORS padrão do SeaweedFS (que libera qualquer origem em qualquer bucket) fica desligado em `infra/seaweedfs/entrypoint.sh`.
- `scripts/init_storage.py` (`make storage-init`, também chamado pelo `make up`) cria os buckets, o CORS e o ciclo de vida e espera o servidor aceitar gravações (logo depois de subir, o SeaweedFS responde ao `/healthz` antes de gravar). Pode rodar várias vezes.
- Testes contra o servidor real em `tests/test_storage.py`; sem armazenamento eles são ignorados, e no CI (`HB_REQUIRE_STORAGE=1`) falham.

### Documentos e chaves por pessoa (Fase 2, PR 2)

- Tabelas `documents`, `processing_events` e `user_keys` (migração `0005`), com RLS por pessoa. Detalhe em [03 · Modelo de dados](../../docs/03-modelo-de-dados.md).
- **Privilégios:** a API (`hb_app`) cria a chave da pessoa, mas não a troca nem a apaga, e não reescreve eventos. O worker (`hb_worker`) lê a chave, lê o documento e só muda as colunas de estado (`status`, `reject_reason`, `page_count`, `storage_key`, `stored_at`, `updated_at`), acrescenta eventos e lê consentimentos; não vê usuários, sessões nem perfis.
- **Arquivo repetido:** o mesmo SHA-256 da mesma pessoa só uma vez (índice único que ignora recusados e expirados). Pessoas diferentes nunca são comparadas.
- **Envios parados:** `expire_stale_uploads(interval)` (`SECURITY DEFINER`, só o worker executa) marca como `expired` os `pending` antigos e devolve as chaves da quarentena para apagar. `stuck_documents` (migração `0006`, também só o worker) devolve só os ids dos documentos parados em `uploaded` ou `scanning`, para reenfileirar.
- **Chaves (ADR 0007):** `security/keys.py`. A DEK de cada pessoa (32 bytes) é criada no primeiro envio, uma só vez mesmo com envios simultâneos, e guardada embrulhada pela KEK (`HB_STORAGE_KEK`, versão `HB_STORAGE_KEK_VERSION`) com o id da pessoa como dado associado. Cada PDF é cifrado com AES-256-GCM e o id do documento como dado associado.
- **Trocar a KEK:** passo a passo no topo de `scripts/rotate_storage_kek.py` (a chave antiga vai para `HB_STORAGE_KEK_PREVIOUS` até o script mostrar 0). Os arquivos não mudam.

### Envio de PDFs (Fase 2, PR 3)

Todas exigem `Authorization: Bearer` e respondem `no-store`. Documento de outra pessoa responde `404`, igual a um id que não existe.

| Rota | O que faz |
|---|---|
| `POST /v1/documents` | `{"filename", "size_bytes", "sha256"}` (SHA-256 do arquivo em hexadecimal). Devolve `201` com o documento (`pending`) e `upload`: URL PUT pré-assinada de 5 min e os cabeçalhos que precisam ir iguais. Exige o consentimento de dados de saúde (`403 consent_required`). Recusas: `422` (`size_bytes: too_large`, com `max_bytes`), `409 duplicate` (com `document_id` e `created_at` do existente), `409 too_many_pending`, `409 quota_exceeded`, `429 upload_rate_limited` |
| `POST /v1/documents/{id}/complete` | Depois do PUT. Confere que o objeto chegou com o tamanho declarado (`409 upload_missing` ou `upload_incomplete`), marca `uploaded` e põe na fila do worker. Repetir devolve o estado atual sem enfileirar de novo; envio recusado ou expirado dá `409 invalid_state` |
| `GET /v1/documents` | Do mais novo ao mais antigo (`limit` de 1 a 100; `before` com o `next_before` da página anterior) |
| `GET /v1/documents/{id}` | Um documento: nome, tamanho, estado, motivo da recusa, páginas e datas. Fase 5 (D12): `step`, a etapa atual (`checking` na verificação; na leitura, `reading_text`, `reading_scans`, `extracting` ou `analyzing`, pelo último evento `read`; fora disso, `null`), também na lista |
| `GET /v1/documents/events` | Progresso em *Server-Sent Events* (`text/event-stream`): `event: progress` com `id`, `document_id`, `stage`, `status`, `detail` e `at` (nunca o nome do arquivo). Sem `Last-Event-ID` (ou `after`), só eventos novos; com ele, primeiro o que faltou. Sinal de vida a cada 15 s, quando a sessão também é conferida; fecha em 5 min com `event: end` (`timeout` ou `session_ended`) |
| `GET /v1/documents/usage` | Uso e limites: documentos, bytes, envios abertos e os tetos de documentos, espaço, envios abertos, tamanho e páginas |
| `POST /v1/documents/{id}/link` | `{"disposition": "inline"}` (ver, padrão) ou `"attachment"` (baixar). Só para documentos já guardados: `stored`, `extracting`, `review`, `ready` ou `failed` (`409 not_stored`). Devolve `url` (na própria origem, `/api/v1/documents/{id}/content?t=...`) e `expires_in` (60 s) |
| `GET /v1/documents/{id}/content?t=...` | Sem token de acesso: vale o link, uma vez só, só para aquele documento e modo (`404 invalid_link`). Decifra e devolve o PDF com `Content-Disposition` (nome em ASCII e em UTF-8), `nosniff`, `no-store, private`, `Referrer-Policy: no-referrer` e CSP `default-src 'none'`; grava `document_viewed` ou `document_downloaded` na auditoria. Arquivo adulterado dá `500`, sem conteúdo |
| `POST /v1/documents/{id}/extract` | Fase 3: começa a leitura depois do consentimento de IA (`403 ai_consent_required` sem ele) ou tenta de novo depois de `failed` (volta para `stored` e limpa o `fail_reason`). Devolve `202` e põe `health_body.read_document` na fila; grava o evento `read/queued` e `document_read_requested` na auditoria. Em `extracting`, devolve o documento sem enfileirar; exame já lido dá `409 invalid_state` (a nova leitura apagaria as correções). Limite `HB_EXTRACT_PER_HOUR` (30; `429 extract_rate_limited`) |
| `DELETE /v1/documents/{id}` | Cancela um envio ou exclui: apaga o objeto da quarentena e o guardado, a linha e os eventos, e grava `document_deleted` na auditoria (sem o nome do arquivo) |

### Exames e resultados (Fase 3)

Todas exigem `Authorization: Bearer`, respondem `no-store` e só enxergam os exames da pessoa (id de outra pessoa: `404`). O worker grava; a API só corrige e confirma (migração `0010`). A análise da Fase 4 (migração `0011`) fica em `score_snapshots`, `analysis_runs` e `insights`, gravados pelo worker; a API lê as três e só apaga insights. O que veio do laudo (`name_text`, `value_text`, `reference_text`, página e caixa) nunca muda.

| Rota | O que faz |
|---|---|
| `GET /v1/analytes` | O catálogo de analitos (nome, categoria, unidade canônica, unidades aceitas e `percent_of`), para a revisão escolher o exame e a unidade. Igual para todos; `Cache-Control: private, max-age=3600` |
| `GET /v1/exams` | Do mais novo ao mais antigo, pela leitura (`limit` de 1 a 100; `before` com o `next_before`). Cada exame: laboratório, data da coleta, estado (`review` ou `ready`), motivos de revisão do exame, total de resultados quantos ainda têm motivo de revisão e quantos são críticos (`critical`, Fase 4). Fase 5 (D10): filtros `from` e `to` (data da coleta, inclusivas), `lab` (parte do nome do laboratório, `%` e `_` literais) e `out_of_range=true` (algum resultado em atenção, alterado ou crítico) |
| `GET /v1/exams/{id}` | O exame com os resultados na ordem do laudo: analito do catálogo (nome, categoria, unidade canônica), valor e unidade lidos e convertidos, faixa (na unidade canônica, do laudo ou do catálogo), marcação do laudo, confiança, página e caixa (`source_bbox`, em pontos do PDF), motivos de revisão, `corrected_at`, `confirmed_at` e, da Fase 4, `status` (`normal`, `attention`, `abnormal`, `critical`), `status_side` (`low`, `high`) e `status_reason` (sem status: `no_range`, `not_numeric`, `ambiguous_qualifier`) |
| `PATCH /v1/exams/{id}` | `{"collected_at": "AAAA-MM-DD"}`, entre 1900 e amanhã (`422 out_of_range`). Limpa os motivos de revisão da data; grava `exam_corrected` |
| `PATCH /v1/observations/{id}` | Qualquer combinação de `value_num` (número já lido pelo web), `value_qualifier` (`<`, `<=`, `>`, `>=`), `unit` e `analyte_slug`. Recalcula o valor convertido (o % do leucograma diferencial usa o total do mesmo exame). Recusa unidade que o analito não aceita (`422 unit_unknown`, com `accepted_units`), valor fora do intervalo plausível (`422 implausible`) e analito fora do catálogo. Trocar o analito apaga a faixa do anterior. Resultado que fica utilizável perde os motivos de revisão e, num exame pronto, fica confirmado. Grava `observation_corrected`, sem o valor |
| `POST /v1/exams/{id}/confirm` | Fim da revisão: confirma os resultados com analito e valor convertido e deixa os outros de fora das análises (`confirmed` e `skipped` na resposta). Exame e documento ficam `ready`; evento `review/confirmed` e `exam_confirmed` na auditoria. Sem data da coleta: `409 collected_at_missing`. Repetir não muda nada |


### Análise (Fase 4)

Leitura do que o worker calculou (`analyte_series`, `analyte_trends` e `score_snapshots`, migrações `0011` e `0013`); a API não recalcula nada. Mesmas regras: `Authorization: Bearer`, `no-store`, só os dados da pessoa. Valores na unidade canônica do analito. Toda resposta traz `clinical_review` (`pending` até a revisão clínica das regras) e a versão das regras usada.

| Rota | O que faz |
|---|---|
| `GET /v1/analytes/{slug}/series` | O analito (nome, categoria, unidade, casas, limites críticos), as coletas em ordem de data (valor, qualificador, faixa e origem, status e lado, laboratório) e a tendência (`trend`, com 2 coletas ou mais): variação total, em % e contra a anterior, inclinação por ano, movimento, direção em relação à faixa, limite para onde vai, sequência na mesma direção, sinal a partir de 3 e laboratório diferente. Analito fora do catálogo: `404`; sem coletas: lista vazia |
| `GET /v1/trends` | A tendência de cada analito com 2 coletas ou mais, com o status da última coleta, na ordem das categorias do catálogo (tela Tendências) |
| `GET /v1/dashboard` | Fase 5 (D7, D8): tudo da tela Resumo numa resposta. `exams_ready` e `reading` (documentos em leitura, sem os guardados sem consentimento de IA), a base em coletas, a nota atual com o rótulo das regras e a diferença para a coleta anterior, o exame em destaque com a série (pior estado na última coleta; empate, a sequência mais longa com sinal; depois mais coletas; depois o slug), os 3 primeiros insights e o total, o último exame pronto com o estado e a direção de cada resultado (pior primeiro) e os críticos para o aviso fixo. `reading_step` (D12): a etapa do documento em leitura mais recente |
| `GET /v1/compare?from=&to=` | Fase 5 (D6, D11): cada analito com coleta nas duas datas, valores antes e depois, variação absoluta e em %, movimento e direção pela regra da tendência de duas coletas (o mesmo código do worker, `health_body_api.analysis.trend`), estado em cada data e as contagens (melhoraram, pioraram, estáveis, outros). Sem datas, as duas últimas; data sem coleta ou `from` não anterior a `to`: `422` |
| `GET /v1/analytes/mine` | Fase 5 (D4, D11): os analitos que a pessoa tem na análise, com sinônimos, número de coletas e a última (valor e estado), para a busca e "Comparar analitos". O catálogo inteiro continua em `GET /v1/analytes` |
| `GET /v1/insights` | Os insights da pessoa (ou, com `?analyte=`, os do analito e os gerais que o citam), do mais importante para o menos (na mesma severidade, o que cita o pior estado primeiro), cada um com as evidências resolvidas (analito, valor canônico, data, exame, estado). Insight com alguma evidência fora da análise não aparece. Junto: `enabled` (consentimento `ai_insights`), a base (coletas, primeira e última data), `updated_at`, `refresh_available_at` e os últimos resultados críticos para o aviso fixo |
| `POST /v1/insights/refresh` | Pede uma rodada (`202 {"queued": true}`, gatilho `refresh`). `409 consent_required` com os insights desligados; `429 insights_refresh_too_soon` com `Retry-After` dentro do intervalo de `HB_INSIGHTS_MIN_INTERVAL_SECONDS` (600) desde a última chamada ao provedor. O worker decide se chama o provedor (cache) |
| `GET /v1/scores` | A nota da coleta mais recente (geral, cobertura em categorias de 9, os resultados que mais pesaram e cada categoria com nota, analitos, ajuste pela tendência e resultados que mais pesaram) e o histórico por data de coleta |

- **Limites** (decisão D3): `HB_MAX_UPLOAD_BYTES` (20 MB), `HB_MAX_PENDING_UPLOADS` (20 abertos), `HB_MAX_DOCUMENTS` (500), `HB_MAX_STORAGE_BYTES` (2 GB) e `HB_UPLOADS_PER_HOUR` (60). Recusados e expirados não contam.
- **Nome do arquivo:** só o nome, sem o caminho que alguns navegadores mandam; NFC, 1 a 255 caracteres, sem caracteres de controle; guardado cifrado.
- **Fila:** a API publica `HB_DOCUMENT_TASK` (`health_body.process_document`) com só os ids, no Redis (`HB_BROKER_URL` ou `HB_REDIS_URL`). A publicação acontece depois de a transação ser confirmada (as rotas de documentos usam a dependência de sessão com `scope="function"`), para o worker sempre achar o documento. Se a fila estiver fora do ar, o envio continua `uploaded` e o worker reenfileira os parados (PR 4). Fase 4: confirmar um exame, corrigir um resultado ou a data de um exame pronto e excluir um documento pronto publicam `HB_ANALYSIS_TASK` (`health_body.analyze_person`) com o id da pessoa, o gatilho e a hora do pedido, com `HB_ANALYSIS_DELAY_SECONDS` (10) de atraso; fila fora do ar não falha a requisição. O fluxo de eventos (`/v1/documents/events`) repassa o aviso do worker de que a análise mudou como `event: analysis`, sem id.
- **Link de uso único:** no Redis fica só o SHA-256 do segredo (`HB_DOWNLOAD_LINK_TTL_SECONDS`, 60 s; consumido com `GETDEL`). O segredo vai na query e nunca é registrado: os logs de acesso guardam só o molde da rota. Sem CSP `sandbox`: o visualizador de PDF do Chrome recusa o arquivo com ela.
- **Progresso em tempo real:** quem grava em `processing_events` (a API no envio, o worker na verificação) publica depois do commit no canal Redis da pessoa (`HB_EVENTS_PREFIX:<user_id>`). Falhar ao publicar não é erro: o banco é a fonte e a tela recupera pelo `Last-Event-ID`. A rota assina o canal antes de ler o banco, para nada se perder, e não segura conexão com o banco durante o fluxo. O `EventSource` do navegador não manda `Authorization`, então a página lê o fluxo com `fetch`.

