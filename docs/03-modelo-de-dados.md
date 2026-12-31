# 03 · Modelo de Dados

PostgreSQL com *Row-Level Security*: toda tabela com dados do usuário tem `user_id` e uma política `USING (user_id = current_setting('app.user_id')::uuid)`. A API define `app.user_id` em cada transação.

```mermaid
erDiagram
    users ||--|| profiles : tem
    users ||--o{ consents : aceita
    users ||--o{ documents : envia
    documents ||--o| exams : gera
    exams ||--o{ observations : contem
    analytes ||--o{ observations : classifica
    analytes ||--o{ analyte_synonyms : possui
    users ||--o{ analysis_runs : recebe
    analysis_runs ||--o{ insights : produz
    users ||--o{ score_snapshots : acumula
    users ||--o{ audit_logs : registra
    documents ||--o{ processing_events : acompanha
```

## Papéis do banco e RLS na prática

- `hb_migrator` é dono das tabelas e roda as migrações (Alembic). `hb_app` é o papel da API e do worker: sem DDL, sem `BYPASSRLS`, sem superusuário. Por isso as políticas valem para a aplicação. As tabelas de usuário têm também `FORCE ROW LEVEL SECURITY`, que vale até para o dono. Só `users` e `audit_logs` ficam sem `FORCE`: o dono precisa operar nelas (a função de login e a anonimização na eliminação da conta); o `hb_app` continua sujeito às políticas.
- A API abre uma transação por requisição e, com usuário autenticado, executa `set_config('app.user_id', '<uuid>', true)` (equivale a `SET LOCAL`: some no commit e nunca passa para outra requisição do pool). Sem usuário, as políticas não enxergam nenhuma linha.
- Política padrão: `USING (user_id = app_current_user_id()) WITH CHECK (user_id = app_current_user_id())`. A função `app_current_user_id()` devolve `NULL` quando `app.user_id` não foi definido.
- **Antes do login** não existe usuário na transação. O cadastro define `app.user_id` com o id novo antes do `INSERT` (a política `WITH CHECK` confere). Tokens de e-mail e de refresh carregam o id do usuário (`<user_id>.<segredo>`), então a API fixa o usuário e a busca pelo hash do segredo passa pela RLS. A única consulta por e-mail é a função `auth_lookup_user(email)` (`SECURITY DEFINER`): devolve `id`, hash da senha, estado, verificação de e-mail e MFA ligado, e nada mais (nunca o segredo do MFA).
- **Privilégios mínimos do `hb_app`:** `audit_logs` só `SELECT` e `INSERT`; `consents` só `INSERT`, `SELECT` e `UPDATE (revoked_at)`, sem `DELETE`; `users` sem `DELETE` (a conta só some no fluxo de eliminação, Fase 6).

### Tabelas de identidade (Fase 1)

| Tabela | Campos | Observações |
|---|---|---|
| `users` | `id`, `email` (minúsculo, sem espaços, único), `display_name` (como quer ser chamado, 1 a 60 caracteres; migração `0003`), `password_hash`, `email_verified_at`, `mfa_secret_enc`, `mfa_enabled_at`, `mfa_last_used_step`, `status` (`active`, `blocked`), `password_changed_at`, `created_at`, `updated_at` | `mfa_last_used_step` impede reutilizar um código TOTP |
| `profiles` | `user_id`, `birth_date_enc`, `sex_at_birth` (`female`, `male`), `height_cm` (50 a 250), `weight_kg` (10 a 500), `timezone` | Data de nascimento criptografada |
| `consents` | `id`, `user_id`, `type`, `version`, `granted_at`, `revoked_at`, `ip_hash` | Um consentimento ativo por tipo; histórico preservado |
| `audit_logs` | `id`, `user_id` (sem chave estrangeira), `actor`, `action`, `resource`, `ip_hash`, `at` | Só acrescenta; aceita evento sem usuário |
| `sessions` | `id`, `user_id`, `created_at`, `last_used_at`, `expires_at`, `revoked_at`, `revoked_reason`, `device_label`, `ip_hash` | `device_label` é curto ("Chrome no Linux"), nunca o User-Agent inteiro |
| `refresh_tokens` | `id`, `session_id`, `user_id`, `token_hash`, `created_at`, `expires_at`, `used_at` | Só o SHA-256; reuso de um já usado revoga a sessão |
| `email_tokens` | `id`, `user_id`, `purpose` (`verify_email`, `reset_password`), `token_hash`, `created_at`, `expires_at`, `used_at` | Uso único |
| `mfa_recovery_codes` | `id`, `user_id`, `code_hash`, `created_at`, `used_at` | Uso único |


## Tabelas

| Tabela | Campos principais | Observações |
|---|---|---|
| `users` | `id`, `email` (único, normalizado), `display_name`, `password_hash` (argon2id), `email_verified_at`, `mfa_secret_enc`, `status`, `created_at` | Segredo do MFA criptografado |
| `profiles` | `user_id`, `birth_date_enc`, `sex_at_birth`, `height_cm`, `weight_kg`, `timezone` | Data de nascimento criptografada na coluna |
| `consents` | `id`, `user_id`, `type` (`terms`, `health_data`, `ai_processing`, `ai_insights`), `version`, `granted_at`, `revoked_at` | Revogar `ai_processing` interrompe leituras novas; revogar `ai_insights` apaga os insights escritos (Fase 4, migração 0014) |
| `documents` | `id`, `user_id`, `filename_enc`, `size_bytes`, `sha256`, `status` (Fase 2: `pending`, `uploaded`, `scanning`, `stored`, `rejected`, `expired`; Fase 3: `extracting`, `review`, `ready`, `failed`), `reject_reason`, `fail_reason`, `page_count`, `quarantine_key`, `storage_key`, `created_at`, `uploaded_at`, `stored_at` | `sha256` único por usuário, sem contar recusados e expirados (deduplicação, nunca entre pessoas); nome do arquivo cifrado |
| `processing_events` | `id`, `document_id`, `user_id`, `stage`, `status`, `detail`, `at` | Alimenta o progresso em tempo real; some com o documento |
| `user_keys` | `user_id`, `wrapped_dek`, `kek_version`, `created_at`, `rotated_at` | Chave de dados da pessoa embrulhada pela chave mestra ([ADR 0007](adr/0007-cifra-dos-documentos-na-aplicacao.md)); apagar a linha torna os arquivos ilegíveis |
| `exams` | `id`, `user_id`, `document_id` (único), `lab_name`, `collected_at`, `status` (`review`, `ready`), `review_reasons`, `confirmed_at` | Uma data de coleta por exame; é a base da análise temporal. Gravado pelo worker; a API só lê |
| `analytes` | `slug` (chave estável), `loinc`, `name_pt`, `category`, `canonical_unit`, `decimals`, `units` (JSON: unidade normalizada → fator e deslocamento), `percent_of`, `reference` (JSON: faixas por sexo e idade), `critical_low`, `critical_high`, `plausible_min`, `plausible_max`, `clinical_review` | Catálogo curado em `catalog/analytes/*.yaml`, carregado por `make catalog` (Fase 3). Todos leem; só o dono escreve (RLS com política de leitura) |
| `analyte_synonyms` | `text_norm` (nome normalizado, chave), `analyte_slug`, `text` | "Glicemia de jejum", "Glicose em jejum"...; um nome normalizado aponta para um analito só |
| `observations` | `id`, `user_id`, `exam_id`, `analyte_slug` (vazio se não casou com o catálogo), `name_text`, `value_text`, `value_num`, `value_qualifier` (`<`, `>`...), `unit`, `unit_canonical_value`, `reference_text`, `ref_low`, `ref_high` (na unidade canônica), `ref_source` (`lab`, `catalog`), `flag` (marcação do laudo), `status`, `status_side` (`low`, `high`), `status_reason` (sem status: `no_range`, `not_numeric`, `ambiguous_qualifier`), `rules_version` (Fase 4, gravados pelo worker), `confidence`, `source_page`, `source_segment`, `source_bbox`, `review_reasons`, `corrected_at` (corrigido pela pessoa), `confirmed_at` | A API só muda o que a revisão precisa (migração 0010): analito, valor, qualificador, unidade, faixa, motivos e datas de correção e confirmação.  Índice `(user_id, analyte_slug)`; nunca guarda o texto livre do laudo inteiro |
| `extraction_runs` | `id`, `user_id`, `document_id`, `provider`, `model`, `prompt_version`, `input_hash`, `outcome`, `attempts`, `tokens_in`, `tokens_out`, `ocr_pages`, `cost_estimate` | Cada leitura pela IA; também é a chave do cache por pessoa (D9 da Fase 3) |
| `score_snapshots` | `id`, `user_id`, `collected_at`, `category` (nula: nota geral), `score` (nula: sem dados suficientes), `coverage` (geral: categorias com nota; categoria: analitos), `trend_adjust`, `top_observation_ids[]`, `rules_version`, `computed_at` | A nota em cada data de coleta (Fase 4, migração 0011); uma por pessoa, data e categoria. O worker troca todas a cada análise; a API só lê |
| `analysis_runs` | `id`, `user_id`, `trigger` (`exam_confirmed`, `correction`, `exam_deleted`, `rules_changed`, `consent`, `refresh`), `rules_version`, `outcome`, `provider`, `model`, `prompt_version`, `input_hash`, `tokens_in`, `tokens_out`, `cost_estimate`, `discarded`, `discard_reasons[]`, `created_at` | Reprodutibilidade e auditoria da IA (tarefa 4.8); também é a chave do cache dos insights por pessoa |
| `insights` | `id`, `user_id`, `analysis_run_id`, `scope` (`analyte`, `exam`, `overall`), `analyte_slug` (só no escopo `analyte`), `severity` (`info`, `attention`, `important`), `title` (até 80), `body` (até 280), `evidence_observation_ids[]` (pelo menos 1), `questions_for_doctor[]` (até 3), `rules_version`, `stale` | Evidência obrigatória também no banco. A API lê e apaga (desligar os insights, D2 da Fase 4). Apagar um resultado apaga na hora os insights que o citavam (gatilho `observations_drop_insights`) |
| `analyte_trends` | `user_id`, `analyte_slug` (chave com a pessoa), `count`, `first_day`, `first_value`, `last_day`, `last_value`, `change`, `change_pct`, `previous_change`, `slope_per_year`, `movement` (`up`, `down`, `flat`), `direction` (`improving`, `stable`, `worsening`), `approaching` (`low`, `high`), `streak`, `streak_movement`, `signal`, `lab_changed`, `rules_version`, `computed_at` | A tendência de cada analito com 2 coletas ou mais (Fase 4, migração 0013). O worker troca as da pessoa a cada análise, junto com o status; a API só lê |
| `rules_rollouts` | `version`, `started_at`, `users` | Versões das regras da análise já aplicadas a todo mundo (migração 0012); sem dados de pessoas, só o worker lê e grava. A função `analysis_users()` devolve só os ids de quem tem documento pronto, para reprocessar |
| `health_data_purges` | `user_id` (chave), `due_at`, `purged_at`, `created_at` | Fim da guarda depois de revogar `health_data` (Fase 6, D7, migração 0015): a API agenda na revogação (`due_at` = agora + 30 dias) e apaga o agendamento ao reaceitar. Só `ENABLE ROW LEVEL SECURITY`: as funções `health_purges_due` e `purge_health_data` (SECURITY DEFINER, só o worker executa) apagam os dados de saúde e devolvem as chaves dos objetos |
| `exports` | `id`, `user_id`, `status` (`pending`, `building`, `ready`, `failed`, `expired`), `fail_reason` (`too_large`, `timeout`, `no_key`), `size_bytes`, `documents`, `object_key`, `created_at`, `started_at`, `ready_at`, `expires_at`, `downloaded_at` | Exportação dos dados (Fase 6, D1, migração 0016). A API cria e marca o download; o worker monta e marca pronta (24 horas). Um pedido em andamento por pessoa (índice único). Só `ENABLE ROW LEVEL SECURITY`: as funções `expire_exports` e `stuck_exports` da varredura veem todas. Para montar o `dados.json`, o worker lê também as colunas sem segredo de `users`, `profiles` e `audit_logs`, sempre com a pessoa declarada |
| `deletion_receipts` | `id`, `subject` (HMAC-SHA256 do id da pessoa, 32 bytes, único), `documents`, `deleted_at` | O único rastro de uma conta excluída (Fase 6, D2, migração 0017): sem e-mail, nome nem chave estrangeira. RLS ligada e nenhuma política: só a função `delete_account` grava. Serve para provar o atendimento e para apagar de novo quem voltar num backup restaurado |
| `audit_logs` | `id`, `user_id`, `actor`, `action`, `resource`, `ip_hash`, `at` | Só acrescenta; visível ao usuário. Excluir a conta apaga a trilha da pessoa (`delete_account`) |

### Visão `analyte_series` (Fase 4)

Os resultados que entram na análise: exame `ready`, com `collected_at`, analito e valor na unidade canônica. Colunas: `user_id`, `analyte_slug`, `category`, `collected_at`, `observation_id`, `exam_id`, `value`, `value_qualifier`, `ref_low`, `ref_high`, `ref_source`, `status`, `status_side`, `lab_name`. É `security_invoker`, então a RLS das tabelas vale para quem consulta. Resultados de um exame ainda em revisão ficam de fora até a pessoa confirmar.

## Categorias de analitos (MVP)

Hemograma; metabolismo da glicose (glicose, HbA1c, insulina); lipídios (colesterol total, LDL, HDL, triglicerídeos); função hepática (TGO, TGP, GGT, bilirrubinas); função renal (creatinina, ureia, eGFR); tireoide (TSH, T4 livre); vitaminas e minerais (D, B12, ferro, ferritina); inflamação (PCR); eletrólitos.

## Convenções

- **Datas:** `collected_at` é a data de coleta em UTC com o fuso do usuário guardado no perfil. A análise sempre ordena por `collected_at`, nunca pela data do envio.
- **Unidades:** guarda o valor original e o valor convertido para a unidade canônica do analito (tabela de conversões testada).
- **Exclusão:** `DELETE` da conta remove linhas, objetos no armazenamento e chaves do usuário (*crypto-shredding*); registros de auditoria mantêm só um identificador anonimizado.
- **Migrações:** Alembic, revisadas em PR; dados de catálogo versionados.
