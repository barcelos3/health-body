# Plano · Fase 1 · Identidade e cadastro

- **Status:** aprovado em 2026-12-24 (decisões D1 a D4 tomadas, seção 1)
- **Base:** [06 · Planejamento](../06-planejamento-e-etapas.md) (tarefas 1.1 a 1.9), [02 · Arquitetura](../02-arquitetura.md), [05 · Segurança e privacidade](../05-seguranca-e-privacidade.md), [03 · Modelo de dados](../03-modelo-de-dados.md)
- **Objetivo:** usuário seguro e consentimento registrado, do cadastro ao login com MFA, com os dados de cada pessoa isolados no banco.
- **Duração:** 2 semanas, em 11 PRs pequenos. Cada PR passa no CI e atualiza README, docs e CHANGELOG.

## 1. Decisões (tomadas em 24/12/2026)

| # | Decisão | Resultado |
|---|---|---|
| D1 | **Licença** | **Apache-2.0**: arquivo `LICENSE` e `NOTICE` na raiz, campo de licença nos três apps, README e CONTRIBUTING atualizados |
| D2 | **Identidade** | **Própria**, atrás de uma interface `IdentityProvider`, para poder trocar por um provedor gerenciado depois. O candidato gratuito e de código aberto para um segundo adaptador é o **Keycloak** (autohospedado), sem custo de licença; não entra na Fase 1 |
| D3 | **Revogar consentimento de dados de saúde** | Bloquear novos envios e análises, manter os dados por 30 dias e oferecer "excluir tudo agora" (a eliminação por *crypto-shredding* chega na Fase 6) |
| D4 | **E-mail verificado antes do primeiro login** | Sim: sem verificação não há sessão |

Premissas adotadas: **só maiores de 18 anos têm conta**; o cadastro pede um **nome de exibição** (como a pessoa quer ser chamada, sem nome civil nem documento) (data de nascimento obrigatória no cadastro; decisão de 27/12/2026); senha com 12 caracteres ou mais e checagem de força local, sem consulta externa a serviço de senhas vazadas (isso entra depois como opção, para não criar saída de rede); textos de consentimento e de termos entram como **rascunho** marcado "pendente de revisão jurídica", como já diz o documento 05; fuso e idioma `pt-BR` por padrão.

## 2. Desenho técnico

### 2.1 Sessão e cookies
- A web e a API ficam na **mesma origem**: o Next.js repassa `/api/*` para a FastAPI (`rewrites`). Assim os cookies são de primeira parte e `SameSite=Strict` funciona.
- **Token de acesso**: JWT de 10 minutos (`PyJWT`, algoritmo fixo `EdDSA` ou `HS256` com chave de 32 bytes; nunca aceitar `alg` vindo do token), guardado só **na memória** do navegador. Nada em `localStorage`.
- **Refresh**: opaco (32 bytes aleatórios), cookie `HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth`, guardado no banco só como hash SHA-256. **Rotaciona a cada uso**; reutilizar um refresh já usado revoga a família inteira (detecção de roubo) e grava em `audit_logs`.
- Ao abrir a página, a web chama `POST /api/v1/auth/refresh` para obter o token de acesso. As rotas protegidas do Next verificam apenas a presença do cookie; a autorização real é sempre da API.
- **CSRF**: `SameSite=Strict`, verificação de `Origin` e exigência do cabeçalho `X-Requested-With` nos endpoints que usam cookie (`refresh`, `logout`). O token de acesso vai em `Authorization: Bearer`, que não é enviado automaticamente pelo navegador.

### 2.2 Senhas e MFA
- **argon2id** (`argon2-cffi`) com custo calibrado na máquina de produção (ponto de partida: 64 MiB, 3 iterações, 1 faixa), `rehash` automático quando o custo sobe. Login com e-mail inexistente executa um hash falso para o tempo de resposta não revelar a existência da conta.
- **TOTP** (`pyotp`, 6 dígitos, 30 s, janela de ±1). O segredo é criptografado na coluna com AES-GCM (`cryptography`); em desenvolvimento a chave vem do ambiente, em produção do cofre (fase 7). Cada código só vale uma vez (guarda o último passo usado). 10 **códigos de recuperação**, guardados com hash, uso único; desativar o MFA exige senha e um código.
- Passkeys (WebAuthn) ficam para depois da Fase 1, como no documento 02.

### 2.3 Proteção contra enumeração
Cadastro, login e recuperação de senha devolvem a mesma resposta e o mesmo tempo, exista a conta ou não. Quem tenta se cadastrar com um e-mail já existente recebe um e-mail "alguém tentou criar uma conta com este endereço" em vez de um erro na tela.

### 2.4 Limites (tarefa 1.9)
`limits` com Redis. Por IP e por conta: login 5 tentativas em 15 min (bloqueio progressivo de 1, 5, 15 e 60 min), cadastro 5 por hora por IP, e-mails de verificação e recuperação 3 por hora por endereço, códigos MFA 5 por 10 min. Resposta `429` com `Retry-After`. O IP vem do cabeçalho do proxy **somente** de proxies confiáveis (configuração explícita), para não ser forjável. O IP nunca é gravado em claro: guarda-se um HMAC com chave própria (`ip_hash`).

### 2.5 Banco
- Papéis: `hb_migrator` (DDL, dono das tabelas), `hb_app` (sem `BYPASSRLS`, sem DDL). `audit_logs` só aceita `INSERT` e `SELECT` para `hb_app`.
- **RLS**: cada transação da API executa `SET LOCAL app.user_id = '<uuid>'`. Políticas `USING` e `WITH CHECK` em `profiles`, `consents` e nas tabelas futuras. As operações anteriores à autenticação (cadastro, login) usam funções `SECURITY DEFINER` pequenas e revisadas, e não uma conexão sem RLS.
- SQLAlchemy 2.1 assíncrono com `psycopg` 3; Alembic com migrações revisadas em PR.
- Tokens de e-mail e de refresh carregam o id do usuário (`<user_id>.<segredo>`): a API fixa o usuário na transação e a busca pelo hash passa pela RLS. A única consulta por e-mail é `auth_lookup_user` (ver documento 03).
- Tabelas novas, além das do documento 03: `sessions` (família de refresh), `refresh_tokens` (hash, `used_at`, `revoked_at`), `email_tokens` (verificação e recuperação: hash, finalidade, expiração, `used_at`), `mfa_recovery_codes` (hash, `used_at`). O documento 03 será atualizado no PR 2.

### 2.6 E-mail
`aiosmtplib` falando com o Mailpit em desenvolvimento e com um provedor SMTP em produção. Modelos em pt-BR (texto e HTML). Tokens de 32 bytes aleatórios, guardados com hash: verificação vale 24 h, recuperação 30 min, uso único. Redefinir a senha revoga todas as sessões.

### 2.7 Consentimentos
Tipos `terms`, `health_data` e `ai_processing` (documento 03). O cadastro exige `terms` e `health_data`, cada um em caixa própria e desmarcada. `ai_processing` é pedido no primeiro envio de PDF (Fase 2), mas a API e a tela de revogação já o suportam. Os textos são arquivos versionados em `catalog/consent/<tipo>/<versão>.md`; o registro guarda tipo, versão, data e `ip_hash`. Mudou o texto, sobe a versão e o usuário é chamado a aceitar de novo.

### 2.8 API (prefixo `/v1`)
`POST /auth/register` · `POST /auth/verify-email` · `POST /auth/resend-verification` · `POST /auth/login` · `POST /auth/mfa/verify` · `POST /auth/refresh` · `POST /auth/logout` · `POST /auth/logout-all` · `POST /auth/password/forgot` · `POST /auth/password/reset` · `POST /auth/mfa/enroll` · `POST /auth/mfa/activate` · `DELETE /auth/mfa` · `POST /auth/mfa/recovery-codes` · `GET/PUT /me/profile` · `GET /me/consents` · `POST /me/consents` · `DELETE /me/consents/{type}` · `GET /me/sessions` · `GET /me/audit`. O esquema OpenAPI é publicado em `packages/contracts` e vira tipos TypeScript no web (`openapi-typescript`).

## 3. Telas: o que já existe e o que falta no Penpot

Já desenhadas (desktop e mobile): login, cadastro e MFA. **Faltam**, e viram a primeira entrega da fase (PR 0): verificação de e-mail (aguardando e confirmada), "esqueci minha senha" e "nova senha", ativação do MFA (QR code, código de teste, códigos de recuperação), uso do código de recuperação, perfil de saúde, consentimentos com revogação, sessões ativas, e os estados de erro, de limite (429) e de bloqueio. As telas seguem os mesmos tokens e componentes; acessibilidade: resumo de erros com foco, `autocomplete` correto (`email`, `new-password`, `current-password`, `one-time-code`), colar liberado nos campos de senha e de código, alvo de toque de 44 px.

## 4. Sequência de PRs

| PR | Conteúdo | Tarefa | Fecha quando |
|---|---|---|---|
| 0 | Telas que faltam no Penpot e exportação dos tokens | 1.8 | telas revisadas por você |
| 1 | API: configuração, conexão com o banco, Alembic, papéis, ajuda de RLS, formato de erro, logs estruturados sem dados pessoais; Postgres e Redis como serviços no CI | base | `make test` com banco real |
| 2 | Migrações `users`, `profiles`, `consents`, `audit_logs`, `sessions`, `refresh_tokens`, `email_tokens`, `mfa_recovery_codes`; RLS; teste "usuário A não vê dados do B" | 1.1 | teste de isolamento verde |
| 3 | Cadastro e verificação de e-mail; resposta uniforme; modelos de e-mail; senha com checagem de força | 1.2 | fluxo completo no Mailpit |
| 4 | Login, JWT, refresh rotativo com detecção de reuso, logout, logout geral; **limites de requisições e bloqueio progressivo** | 1.3, 1.9 | testes de reuso e de 429 |
| 5 | MFA: ativação, login com TOTP, códigos de recuperação, desativação | 1.4 | teste de código reutilizado recusado |
| 6 | Recuperação de senha | 1.5 | token expirado e reutilizado recusados |
| 7 | Consentimentos versionados e revogação; perfil de saúde (data de nascimento criptografada); `GET /me/audit` | 1.6, 1.7 | revogação registrada e visível |
| 8 | Web: proxy `/api`, cabeçalhos de segurança (CSP com nonce, HSTS, `X-Content-Type-Options`, `Referrer-Policy`), cliente tipado, sessão em memória | 1.8 | cabeçalhos verificados por teste |
| 9 | Web: telas de cadastro, verificação, login, MFA, recuperação, perfil, consentimentos | 1.8 | telas iguais ao Penpot |
| 10 | e2e (Playwright) do cadastro ao login com MFA, checklist ASVS V2 e V3, ajuste da documentação | fecho | definição de pronto |

Ordem de dependência: 0 e 1 em paralelo; 2 depende de 1; 3 a 7 dependem de 2; 8 pode começar depois do 4; 9 depende de 0, 5, 6, 7 e 8; 10 por último.

## 5. Testes e critérios de pronto

- **Autorização:** usuário A não lê nem altera dados do B em nenhum endpoint (teste automatizado por rota, com dois usuários) e a política de RLS barra a leitura mesmo que a API erre.
- **Sessão:** refresh reutilizado revoga a família; logout invalida; redefinir a senha revoga todas as sessões; token de acesso expirado e adulterado (`alg: none`, assinatura trocada) é recusado.
- **Enumeração:** respostas e tempos de cadastro, login e recuperação não diferem entre conta existente e inexistente. O teste estatístico de tempo foi trocado por um teste de que o hash argon2 roda nos dois caminhos (o tempo de CI varia demais para um teste estatístico confiável).
- **Limites:** 6.ª tentativa de login devolve 429; bloqueio progressivo respeitado; IP forjado em `X-Forwarded-For` de origem não confiável é ignorado.
- **MFA:** código repetido, código fora da janela e código de recuperação já usado são recusados.
- **Banco:** `hb_app` não consegue `UPDATE` nem `DELETE` em `audit_logs`; sem `app.user_id` as consultas não retornam linhas.
- **Web:** teste e2e do cadastro ao login com MFA; cabeçalhos de segurança presentes; navegação completa por teclado; contraste conferido.
- **Conformidade:** checklist OWASP ASVS **5.0** (a versão atual, de maio de 2025, renumerou os capítulos: V6 autenticação e V7 sessão, os antigos V2 e V3) em [`docs/security/asvs-5-autenticacao-e-sessao.md`](../security/asvs-5-autenticacao-e-sessao.md), item a item, com o teste que prova cada um.
- **Cobertura:** regras de negócio de identidade com 80% ou mais. Medido: 97% da API com ramos; o CI exige 90%.

## 6. Riscos

| Risco | Efeito | Mitigação |
|---|---|---|
| Erro sutil em sessão ou refresh | Conta roubada | Fluxo único e pequeno, testes de reuso e adulteração, nada de criptografia inventada; revisão com o checklist ASVS antes de fechar |
| RLS mal configurada | Vazamento entre usuários | Papel sem `BYPASSRLS`, `FORCE ROW LEVEL SECURITY` e teste que roda com dois usuários em todas as tabelas novas |
| Limite de requisições que trava usuário legítimo | Atrito | Bloqueio por conta com desbloqueio por e-mail; limites por IP generosos; ajuste por configuração |
| Textos legais sem revisão | Consentimento inválido | Marcados como rascunho; revisão jurídica registrada como bloqueio para o lançamento público (Fase 8), não para a Fase 1 |
| Fase maior que 2 semanas | Atraso | PRs 0 e 1 em paralelo; MFA e recuperação de senha podem sair para uma segunda entrega sem travar o cadastro e o login |

## 7. Andamento

| PR | Estado |
|---|---|
| 0 · Telas que faltam no Penpot | Feito (desktop e mobile, no arquivo do Penpot; resumo no README) |
| 1 · Base da API (banco, Alembic, papéis, RLS, erros, logs, CI com PostgreSQL) | Feito (PR #12) |
| 2 · Tabelas de identidade com RLS, privilégios mínimos e `auth_lookup_user` | Feito (PR #14) |
| 3 · Cadastro e verificação de e-mail | Feito (PR #15) |
| 4 · Login, sessão e limites | Feito (PR #17) |
| 5 · MFA TOTP e códigos de recuperação | Feito (PR #18) |
| 6 · Recuperação de senha | Feito (PR #19) |
| 7 · Consentimentos, perfil de saúde, sessões e auditoria | Feito (PR #20) |
| 7b · Idade mínima de 18 anos (decisão do Diego em 27/12/2026) | Feito (PR #21) |
| 8 · Web: proxy `/api`, cabeçalhos de segurança, cliente tipado, sessão em memória | Feito (PR #22). ADR 0006 aceita |
| 8b · Nome de exibição (`display_name`) no cadastro e em `PATCH /v1/me` | Feito (PR #23) |
| 9a · Web: cadastro, verificação de e-mail, login, MFA e recuperação de senha | Feito (PR #24) |
| 9b-api · Troca de senha na conta, sair dos outros dispositivos, datas em `/v1/me` | Feito (PR #25) |
| 9b · Web: perfil de saúde, privacidade e segurança | Feito (PR #26). Formulários de Alterar senha e Desativar MFA desenhados no Penpot no 10b |
| 10a · Lacunas do ASVS 5.0 (V6 e V7) que dependem só de código | Feito (PR #27) |
| 10b · e2e (Playwright), checklist ASVS, desenho no Penpot e fecho da fase | Feito (PR #28) |
| Decisões do ASVS: senhas vazadas (D2) e sessão nova ao trocar a senha (D8) | Feito (PR #29) |
| Convite para ativar o MFA depois do login (D1) | Feito (PR #30) |
| **Fase 1** | **Concluída em 27/12/2026** com o merge do 10b. Decisões D1 a D8 do checklist ASVS aceitas no mesmo dia; MFA obrigatório e o processo de suporte (D6) ficam para a Fase 8 |

## 8. Fora do escopo

Passkeys, login social, convite de dependentes, envio de PDFs (Fase 2), exclusão completa da conta com *crypto-shredding* e exportação dos dados (Fase 6).
