# 05 · Segurança e Privacidade

Dado de saúde é **dado pessoal sensível** (LGPD, art. 11). O projeto adota *security by design* e *privacy by design* desde a Fase 0. Meta de aderência: **OWASP ASVS nível 2**.

> Este repositório é público. **Nunca** versionar dados reais, PDFs de exames, segredos ou prints com dados pessoais. Testes usam apenas arquivos sintéticos.

## Modelo de ameaças (STRIDE resumido)

| Ameaça | Exemplo | Controle |
|---|---|---|
| **S**poofing | Roubo de credenciais | argon2id, MFA, bloqueio progressivo, detecção de *credential stuffing*, passkeys (futuro) |
| **T**ampering | Alterar resultado de outro usuário | RLS no banco, autorização por objeto em cada rota, hash SHA-256 dos arquivos |
| **R**epudiation | "Eu não acessei esse arquivo" | `audit_logs` imutável com ator, ação e recurso |
| **I**nformation disclosure | Vazamento do armazenamento ou do banco | Criptografia em repouso (chave por usuário), TLS 1.3, URLs pré-assinadas curtas, rede privada, nada de PII em logs |
| **D**enial of service | Envio massivo de PDFs | Cotas e limites por usuário, *rate limiting*, tamanho e páginas máximos, filas com prioridade |
| **E**levation of privilege | IDOR, injeção, SSRF | ORM parametrizado, validação Pydantic, bloqueio de SSRF no processamento, privilégio mínimo nas identidades |

Ameaças específicas do app:
- **PDF malicioso:** validação de assinatura, antivírus, leitura num subprocesso sem as variáveis do ambiente e com limites de CPU, memória, tempo e gravação em disco (Fase 2); contêiner isolado, sem rede e sem privilégios na Fase 7.
- **Injeção de prompt vinda do PDF:** o texto do laudo é tratado como dado, não como instrução; o modelo só devolve JSON validado; ferramentas e rede não são expostas ao modelo.
- **Vazamento para o provedor de IA:** remoção de identificação, contrato de não retenção, registro do que foi enviado (hash).

## Controles por camada

| Camada | Controle |
|---|---|
| **Identidade** | argon2id; JWT de acesso de 10 a 15 min; refresh rotativo com detecção de reuso; cookies `HttpOnly`, `Secure`, `SameSite=Strict`; TOTP; política de senha por comprimento e lista de senhas vazadas; revogação de sessões |
| **API** | Autorização por objeto; validação de entrada; limites de payload; CORS restrito; cabeçalhos de segurança (HSTS, CSP estrita, `X-Content-Type-Options`, `Referrer-Policy`); proteção CSRF; erros sem detalhes internos |
| **Dados** | RLS por usuário; criptografia de colunas sensíveis; backups criptografados; separação de papéis do banco (aplicação, migração, leitura) |
| **Arquivos** | Buckets privados, sem acesso público; envio por URL pré-assinada de 5 min para a quarentena; depois do antivírus, AES-256-GCM com **chave por usuário** embrulhada pela chave mestra (envelope, [ADR 0007](adr/0007-cifra-dos-documentos-na-aplicacao.md)); versionamento; *crypto-shredding* na exclusão |
| **Rede** | WAF, TLS 1.3, rede privada para banco e armazenamento, egress restrito do worker (só provedor de IA); a API só sai para `api.pwnedpasswords.com` (senhas vazadas, *k-anonymity*) e para o SMTP |
| **Segredos** | Key Vault/KMS; nunca em variável de ambiente de imagem; rotação programada |
| **Software** | gitleaks, CodeQL, Trivy, `pip-audit`, `npm audit`, Dependabot, SBOM, imagens mínimas sem root, assinatura de imagem |
| **Web (implementado no PR 8 da Fase 1)** | CSP com nonce por requisição e `strict-dynamic` (sem `unsafe-*` em produção), HSTS, `nosniff`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, COOP/CORP, `Permissions-Policy`; conferidos no build de produção pelo CI. API só pela mesma origem (proxy `/api` com lista de cabeçalhos, 1 MiB e 15 s). Token de acesso só na memória. O web não fica exposto direto: o IP do cliente vem do balanceador de confiança |
| **Operação** | Logs estruturados sem dados pessoais; alertas de acesso anômalo; backup e teste de restauração; plano de resposta a incidentes |

## LGPD

| Tema | Como atendemos |
|---|---|
| **Base legal** | Consentimento específico e destacado para dados de saúde (art. 11, I), separado do aceite de termos; consentimento adicional e revogável para cada uso de IA, por finalidade: `ai_processing` (leitura dos laudos) e `ai_insights` (insights escritos a partir de um resumo sem identificação, Fase 4). Revogar os insights apaga os já escritos |
| **Minimização** | Só os campos necessários; remoção de identificação antes da IA; retenção definida |
| **Direitos do titular** | Acesso e portabilidade (exportação em ZIP com `dados.json` no formato de `packages/contracts/export.schema.json`, os PDFs originais e um LEIA-ME; pedida com a senha, uma por hora, cifrada com a chave da pessoa, por 24 horas e com link de uso único; API e worker na Fase 6, PR 2, e a tela Privacidade no PR 3), correção (edição de resultados), eliminação (exclusão da conta na hora, com senha, segundo fator e "EXCLUIR": recibo pseudônimo, *crypto-shredding* da chave da pessoa, cascata em todas as tabelas, inclusive a auditoria, objetos apagados pelo worker e e-mail de confirmação; API e worker na Fase 6, PR 4, e a tela no PR 5), revogação de consentimento, informação sobre compartilhamento |
| **Revogação (implementada no PR 7 da Fase 1)** | `DELETE /v1/me/consents/health_data` revoga também o de IA, bloqueia gravações novas de dados de saúde (o perfil, e os envios na Fase 2) e mantém os dados por 30 dias, com a data informada ao titular; o titular continua vendo os próprios dados. No fim do prazo (Fase 6, PR 1, D7), a varredura do worker apaga documentos, arquivos, exames, resultados, notas, tendências, insights e os campos de saúde do perfil, e grava `health_data_purged` na trilha de auditoria; reaceitar antes do fim cancela a exclusão. A conta, os consentimentos e a trilha continuam. Os termos não se revogam isoladamente: deixar de aceitá-los é excluir a conta (Fase 6). Cada aceite e revogação fica na trilha de auditoria que o titular consulta em `GET /v1/me/audit` |
| **Transparência** | Política de privacidade clara, lista de operadores (nuvem, IA), trilha de acesso visível |
| **PDF no navegador** | Na Revisão, o laudo da própria pessoa é desenhado pelo pdf.js no navegador dela ([ADR 0009](adr/0009-pdf-desenhado-no-navegador-com-pdfjs.md)): versão fixa, sem WebAssembly nem XFA, no Web Worker, com a mesma CSP estrita; o PDF já passou pela validação e pelo antivírus |
| **Transferência internacional** | A extração por IA roda no Azure OpenAI em Data Zone EUA ([ADR 0008](adr/0008-provedor-de-ia-e-o-que-vai-para-ele.md)): só o texto dos resultados, sem identificação. Mecanismo: cláusulas-padrão da ANPD (Resolução CD/ANPD nº 19/2024), com revisão jurídica do contrato da Microsoft antes do beta; a política de privacidade informa o destino |
| **Governança** | Encarregado (DPO) nomeado, **RIPD** antes do lançamento, registro das operações de tratamento |
| **Incidentes** | Plano de resposta, notificação à ANPD e aos titulares conforme o regulamento vigente |
| **Transferência internacional** | Preferir região no Brasil; se houver processamento fora, cláusulas e base legal específicas |

Pontos que dependem de **assessoria jurídica e regulatória** antes do lançamento público: enquadramento (SaMD/ANVISA), textos de consentimento, contratos com operadores e prazos de retenção.

## Checklist de segurança por fase

Fase 1: identidade e sessão conferidas contra o OWASP ASVS 5.0 (V6 e V7) em [`security/asvs-5-autenticacao-e-sessao.md`](security/asvs-5-autenticacao-e-sessao.md), com as decisões em aberto.


Cada fase do [planejamento](06-planejamento-e-etapas.md) tem critérios de segurança na sua *Definição de pronto*. Em resumo: a cada merge rodam SAST, SCA, varredura de segredos e testes de autorização; antes do beta há *pentest* e teste de restauração de backup.
