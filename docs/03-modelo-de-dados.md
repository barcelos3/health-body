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
    users ||--o{ category_scores : acumula
    users ||--o{ audit_logs : registra
    documents ||--o{ processing_events : acompanha
```

## Papéis do banco e RLS na prática

- `hb_migrator` é dono das tabelas e roda as migrações (Alembic). `hb_app` é o papel da API e do worker: sem DDL, sem `BYPASSRLS`, sem superusuário. Por isso as políticas valem para a aplicação, e `FORCE ROW LEVEL SECURITY` vale até para o dono.
- A API abre uma transação por requisição e, com usuário autenticado, executa `set_config('app.user_id', '<uuid>', true)` (equivale a `SET LOCAL`: some no commit e nunca passa para outra requisição do pool). Sem usuário, as políticas não enxergam nenhuma linha.
- Política padrão: `USING (user_id = app_current_user_id()) WITH CHECK (user_id = app_current_user_id())`. A função `app_current_user_id()` devolve `NULL` quando `app.user_id` não foi definido.
- Tabelas de apoio da Fase 1, além das abaixo: `sessions`, `refresh_tokens`, `email_tokens` e `mfa_recovery_codes` (ver [plano da Fase 1](plans/fase-1-identidade-e-cadastro.md)).

## Tabelas

| Tabela | Campos principais | Observações |
|---|---|---|
| `users` | `id`, `email` (único, normalizado), `password_hash` (argon2id), `email_verified_at`, `mfa_secret_enc`, `status`, `created_at` | Segredo do MFA criptografado |
| `profiles` | `user_id`, `birth_date_enc`, `sex_at_birth`, `height_cm`, `weight_kg`, `timezone` | Data de nascimento criptografada na coluna |
| `consents` | `id`, `user_id`, `type` (`terms`, `health_data`, `ai_processing`), `version`, `granted_at`, `revoked_at` | Revogar `ai_processing` interrompe análises novas |
| `documents` | `id`, `user_id`, `filename_enc`, `size_bytes`, `sha256`, `storage_key`, `status` (`pending`, `uploaded`, `scanning`, `processing`, `needs_review`, `done`, `failed`, `rejected`), `page_count`, `created_at` | `sha256` único por usuário (deduplicação) |
| `processing_events` | `id`, `document_id`, `stage`, `status`, `detail`, `at` | Alimenta o progresso em tempo real |
| `exams` | `id`, `user_id`, `document_id`, `lab_name`, `collected_at`, `reported_at`, `extraction_confidence` | Uma data de coleta por exame; é a base da análise temporal |
| `analytes` | `id`, `code` (LOINC quando existe), `name_pt`, `category`, `canonical_unit`, `ref_by_sex_age` (JSON), `critical_low`, `critical_high`, `plausible_min`, `plausible_max` | Catálogo curado; evolui por migração |
| `analyte_synonyms` | `analyte_id`, `text`, `lang` | "Glicemia de jejum", "Glicose em jejum"... |
| `observations` | `id`, `user_id`, `exam_id`, `analyte_id`, `value_num`, `value_text`, `unit`, `unit_canonical_value`, `ref_low`, `ref_high`, `ref_source` (`lab`, `catalog`), `status` (`normal`, `attention`, `abnormal`, `critical`), `confidence`, `confirmed_by_user`, `source_page` | Índice `(user_id, analyte_id, collected_at)`; nunca guarda o texto livre do laudo inteiro |
| `analysis_runs` | `id`, `user_id`, `trigger_exam_id`, `model`, `prompt_version`, `input_hash`, `created_at` | Reprodutibilidade e auditoria da IA |
| `insights` | `id`, `analysis_run_id`, `scope` (`exam`, `analyte`, `overall`), `severity`, `title`, `body`, `evidence_observation_ids[]`, `questions_for_doctor[]` | Evidência obrigatória |
| `category_scores` | `user_id`, `category`, `score`, `computed_at`, `coverage`, `trend` | Visão resumida para o dashboard |
| `audit_logs` | `id`, `user_id`, `actor`, `action`, `resource`, `ip_hash`, `at` | Só acrescenta; visível ao usuário |

## Categorias de analitos (MVP)

Hemograma; metabolismo da glicose (glicose, HbA1c, insulina); lipídios (colesterol total, LDL, HDL, triglicerídeos); função hepática (TGO, TGP, GGT, bilirrubinas); função renal (creatinina, ureia, eGFR); tireoide (TSH, T4 livre); vitaminas e minerais (D, B12, ferro, ferritina); inflamação (PCR); eletrólitos.

## Convenções

- **Datas:** `collected_at` é a data de coleta em UTC com o fuso do usuário guardado no perfil. A análise sempre ordena por `collected_at`, nunca pela data do envio.
- **Unidades:** guarda o valor original e o valor convertido para a unidade canônica do analito (tabela de conversões testada).
- **Exclusão:** `DELETE` da conta remove linhas, objetos no armazenamento e chaves do usuário (*crypto-shredding*); registros de auditoria mantêm só um identificador anonimizado.
- **Migrações:** Alembic, revisadas em PR; dados de catálogo versionados.
