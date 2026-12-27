# Checklist ASVS 5.0: autenticação (V6) e sessão (V7)

Fecho da Fase 1. Confere a identidade e a sessão do Health Body contra o [OWASP ASVS 5.0.0](https://github.com/OWASP/ASVS/tree/v5.0.0/5.0/en) (maio de 2025), capítulos [V6 Authentication](https://github.com/OWASP/ASVS/blob/v5.0.0/5.0/en/0x15-V6-Authentication.md) e [V7 Session Management](https://github.com/OWASP/ASVS/blob/v5.0.0/5.0/en/0x16-V7-Session-Management.md). O plano da fase falava em "V2 e V3", que eram os mesmos assuntos no ASVS 4.0.3; a versão 5.0 renumerou tudo.

- **Nível alvo:** L2 (dados de saúde). Itens de L3 entram quando já atendidos ou baratos.
- **Data:** 2026-12-27, sobre a `main` depois dos PRs #12 a #27 e do PR 10b.
- **Requisitos resumidos com palavras próprias**; o texto oficial está nos links acima (licença CC BY-SA 4.0).
- **Estados:** Atende · Parcial (atende com ressalva registrada) · Não atende · N/A (não se aplica). As decisões estão no fim.
- **Evidência:** testes da API em `apps/api/tests/`, do web em `apps/web/src/**/*.test.tsx` e e2e em `apps/web/e2e/fase-1.spec.ts`.

## V6 Autenticação

| # | Nível | Resumo do requisito | Estado | Como atendemos / evidência |
|---|---|---|---|---|
| 6.1.1 | 1 | Documentar limites contra força bruta e *credential stuffing*, inclusive contra bloqueio malicioso | Parcial | Limites e bloqueio progressivo documentados em `apps/api/README.md` (Login, sessão e limites). O bloqueio é por conta, então um atacante pode travar a conta de alguém por até 1 h; mitigação: o dono destrava redefinindo a senha pelo e-mail (`test_redefinir_libera_a_conta_bloqueada`). Ver decisão D5 |
| 6.1.2 | 2 | Documentar palavras do contexto que não podem compor senhas | Atende | `CONTEXT_WORDS` em `security/passwords.py` (healthbody, health, body, saúde, exame, laudo, laboratório, senha…) e o início do e-mail; mesma lista no web (`test_palavras_do_contexto_sao_as_mesmas_no_web`) |
| 6.1.3 | 2 | Documentar todos os caminhos de autenticação | Atende | Um caminho só: e-mail e senha, seguido de TOTP ou código de recuperação quando o MFA está ativo. Recuperação de senha por link de e-mail, que não pula o MFA. Sem login social nem *magic link* |
| 6.2.1 | 1 | Senha com 8 caracteres ou mais (15 recomendados) | Atende | Mínimo de 12 (`HB_PASSWORD_MIN_LENGTH`); o medidor sugere frases longas |
| 6.2.2 | 1 | A pessoa consegue trocar a senha | Atende | `POST /v1/me/password` e tela Segurança (`test_trocar_a_senha_mantem_esta_sessao_e_encerra_as_outras`) |
| 6.2.3 | 1 | Trocar a senha pede a atual e a nova | Atende | `current_password` obrigatório (`test_senha_atual_errada_e_recusada_e_trava_depois_de_5`) |
| 6.2.4 | 1 | Recusar as senhas mais comuns | Atende | zxcvbn com nota mínima 3 (dicionários de senhas comuns) na API e no web (`test_senha_fraca_e_recusada_com_codigo`, e2e de cadastro) |
| 6.2.5 | 1 | Sem regras de composição (maiúscula, número, símbolo) | Atende | Só comprimento, força e "não conter o início do e-mail" |
| 6.2.6 | 1 | Campo de senha mascarado | Atende | `type="password"`, com botão de mostrar (`aria-pressed`) |
| 6.2.7 | 1 | Colar e gerenciadores de senha permitidos | Atende | Nada bloqueia colar; `autocomplete` `current-password` e `new-password` |
| 6.2.8 | 1 | Senha verificada exatamente como digitada | Parcial | Sem corte nem mudança de caixa. A senha passa por normalização Unicode NFKC antes do hash, como a NIST SP 800-63B recomenda, para que o mesmo texto digitado em teclados diferentes valha igual. O zxcvbn olha só os primeiros 72 caracteres para dar nota, mas o hash usa a senha inteira |
| 6.2.9 | 2 | Senhas de 64 caracteres ou mais | Atende | Até 128 |
| 6.2.10 | 2 | Sem troca periódica obrigatória | Atende | Nenhuma expiração de senha |
| 6.2.11 | 2 | A lista de 6.1.2 é usada | Atende | `test_palavras_do_contexto_baixam_a_nota_da_senha` |
| 6.2.12 | 2 | Conferir contra senhas vazadas | Atende | Cadastro, troca e redefinição consultam a API Pwned Passwords com *k-anonymity*: só os 5 primeiros caracteres do SHA-1 saem do servidor, com preenchimento na resposta. Senha vazada dá `password_breached`; serviço fora ou lento (2 s) não bloqueia ninguém (`test_breaches.py`). Decisão D2 |
| 6.3.1 | 1 | Controles contra força bruta implementados | Atende | 5 falhas em 15 min bloqueiam a conta (1, 5, 15 e 60 min), 30 por IP, 5 erros de código MFA em 10 min, 5 de senha atual em 15 min; Redis fora do ar dá 503 (`test_ratelimit.py`, e2e de bloqueio) |
| 6.3.2 | 1 | Sem contas padrão (admin, root) | Atende | Não há conta pré-criada; toda conta nasce de um cadastro com e-mail confirmado |
| 6.3.3 | 2 | MFA obrigatório | Não atende | O MFA ainda é opcional: cada login sem MFA passa pelo convite "Proteja sua conta" (`/proteja-sua-conta`, e2e). Decidido (D1): obrigatório antes do lançamento público (Fase 8, tarefa 8.6) |
| 6.3.4 | 2 | Sem caminhos de autenticação não documentados | Atende | Ver 6.1.3. `mfa_token` não serve como token de acesso e vice-versa (`test_mfa_token_invalido_ou_de_outro_tipo`) |
| 6.3.5 | 3 | Avisar tentativas suspeitas | Parcial | E-mail de bloqueio depois de 5 falhas, só ao dono. Sem aviso de login de aparelho novo |
| 6.3.6 | 3 | E-mail não é fator de autenticação | Atende | E-mail só confirma o endereço e recupera a senha; o MFA é TOTP |
| 6.3.7 | 3 | Avisar mudanças em credenciais | Atende | E-mails de senha alterada (troca e redefinição), MFA ativado, desativado e códigos novos (`test_mudancas_no_mfa_avisam_por_email`). O e-mail não muda nesta fase |
| 6.3.8 | 3 | Não revelar quais contas existem | Atende | Mesma resposta e mesmo trabalho (argon2 descartável) para conta existente ou não no login, cadastro, reenvio e recuperação; "e-mail não confirmado" só aparece com a senha certa (`test_login.py`, `test_register.py`, `test_password_reset.py`) |
| 6.4.1 | 1 | Códigos de ativação aleatórios, curtos e de uso único | Atende | Links de e-mail com 32 bytes aleatórios, só o hash no banco, 24 h (confirmação) e 30 min (senha), uso único (`test_link_vale_uma_vez`) |
| 6.4.2 | 1 | Sem dica de senha nem pergunta secreta | Atende | Não existem |
| 6.4.3 | 2 | Recuperar a senha não pula o MFA | Atende | Depois da redefinição, o login continua pedindo o código (`test_redefinir_nao_desliga_o_mfa`) |
| 6.4.4 | 2 | Perder o MFA exige provar identidade como no cadastro | Parcial | Códigos de recuperação cobrem a perda do celular. Quem perde o celular e os códigos não tem caminho no app: o suporte precisará de um processo (decisão D6) |
| 6.4.5 | 3 | Avisar antes de um fator expirar | N/A | Nenhum fator expira |
| 6.4.6 | 3 | Administrador inicia a redefinição sem escolher a senha | N/A | Não há painel de administração nesta fase |
| 6.5.1 | 2 | TOTP e códigos de recuperação valem uma vez | Atende | Último passo TOTP gravado de forma atômica; código de recuperação marcado como usado (`test_codigo_usado_uma_vez_nao_vale_de_novo`, `test_codigo_de_recuperacao_simultaneo_so_um_vence`, e2e) |
| 6.5.2 | 2 | Segredos de consulta com menos de 112 bits guardados com hash de senha e sal | Atende | Códigos de recuperação (cerca de 58 bits) com argon2id com sal (`test_codigos_de_recuperacao_usam_argon2id_com_sal`). Corrigido no PR #27 |
| 6.5.3 | 2 | Gerados com CSPRNG | Atende | `secrets` (Python) para códigos e tokens; `pyotp.random_base32` para a chave TOTP |
| 6.5.4 | 2 | Pelo menos 20 bits | Atende | Códigos de recuperação com cerca de 58 bits; TOTP de 6 dígitos |
| 6.5.5 | 2 | TOTP com vida de até 30 s | Parcial | Passos de 30 s, mas a janela aceita ±1 passo para tolerar relógio desajustado do celular (decisão D7) |
| 6.5.6 | 3 | Fator pode ser revogado | Atende | Desativar o MFA e gerar códigos novos (que invalidam os antigos) |
| 6.5.7 | 3 | Biometria só como fator secundário | N/A | Sem biometria |
| 6.5.8 | 3 | TOTP conferido com o relógio do servidor | Atende | O cliente não manda horário |
| 6.6.x | 2/3 | Fatores fora de banda (SMS, push) | N/A | Não usados |
| 6.7.x | 3 | Autenticação criptográfica (FIDO) | N/A | Passkeys ficam para depois |
| 6.8.x | 2 | Provedor de identidade externo | N/A | Identidade própria (decisão D2 do plano da fase). Os JWT próprios têm algoritmo fixo e assinatura sempre conferida (`test_session.py`) |

## V7 Sessão

| # | Nível | Resumo do requisito | Estado | Como atendemos / evidência |
|---|---|---|---|---|
| 7.1.1 | 2 | Documentar tempo ocioso e duração máxima da sessão, justificando desvios da NIST | Atende | Acesso de 10 min, refresh rotativo com ociosidade de 14 dias e teto absoluto de 30 dias (`apps/api/README.md`). É mais longo que o recomendado pela NIST para AAL2; a justificativa foi aceita na decisão D3 |
| 7.1.2 | 2 | Documentar quantas sessões simultâneas são permitidas | Atende | Sem limite; cada sessão aparece em Segurança com o aparelho e pode ser encerrada |
| 7.1.3 | 2 | Documentar SSO | N/A | Sem SSO |
| 7.2.1 | 1 | Token conferido no servidor | Atende | Cada requisição confere a assinatura do JWT e a sessão no banco (`get_authed`) |
| 7.2.2 | 1 | Tokens gerados por sessão, não chaves fixas | Atende | JWT por sessão e refresh opaco por rotação |
| 7.2.3 | 1 | Token de referência com 128 bits ou mais, de CSPRNG | Atende | Refresh com 32 bytes de `secrets`, só o SHA-256 no banco |
| 7.2.4 | 1 | Token novo a cada autenticação | Atende | Login e verificação do MFA criam sessão nova. Trocar a senha encerra todas as sessões, inclusive a atual, e emite uma sessão nova para quem trocou (`test_trocar_a_senha_encerra_todas_as_sessoes_e_emite_uma_nova`). Decisão D8 |
| 7.3.1 | 2 | Tempo ocioso | Atende | 14 dias sem refresh encerram a sessão (`refresh_ttl_days`) |
| 7.3.2 | 2 | Duração máxima | Atende | 30 dias depois do login, entrar de novo (`session_max_days`) |
| 7.4.1 | 1 | Depois de encerrar, a sessão não vale mais | Atende | Logout, logout geral e encerrar sessão revogam no banco, com efeito imediato no token de acesso (`test_session.py`, e2e de recuperação de senha) |
| 7.4.2 | 1 | Conta desativada perde todas as sessões | Atende | Conta bloqueada recusada a cada requisição e no refresh (`test_conta_bloqueada_perde_as_sessoes_abertas_na_hora`). Corrigido no PR #27 |
| 7.4.3 | 2 | Oferecer encerrar as outras sessões depois de mudar um fator | Atende | Trocar e redefinir a senha encerram as outras; depois de mudar o MFA, "Sair de todos os outros dispositivos" fica na mesma tela |
| 7.4.4 | 2 | Saída visível em toda tela autenticada | Atende | Barra lateral no desktop; "Sair da conta" no fim das telas da conta no celular; "Sair" no início (e2e `@celular`) |
| 7.4.5 | 2 | Administrador encerra sessões de um usuário ou de todos | N/A | Sem painel de administração nesta fase; operacionalmente, bloquear a conta encerra as sessões (7.4.2) |
| 7.5.1 | 2 | Reautenticar antes de mudar atributos de autenticação | Atende | Trocar a senha pede a atual; ativar MFA, gerar códigos e desativar MFA pedem a senha, além do código (`test_ativar_e_gerar_codigos_exigem_a_senha`). Corrigido no PR #27 |
| 7.5.2 | 2 | Ver as sessões e encerrá-las depois de reautenticar | Parcial | Lista e encerramento existem, sem reautenticação (decisão D4) |
| 7.5.3 | 3 | Fator extra para operações muito sensíveis | N/A | Exclusão da conta chega na Fase 6 |
| 7.6.x | 2 | Reautenticação federada | N/A | Sem federação |

Fora destes capítulos, mas ligado à sessão: cookie de refresh `HttpOnly`, `Secure`, `SameSite=Strict` e caminho restrito; CSRF por cabeçalho próprio e `Origin`; CSP com nonce e `strict-dynamic`, HSTS e demais cabeçalhos conferidos no CI (`npm run check:headers`, guarda de CSP nos testes e2e).

## Decisões (tomadas em 27/12/2026)

O Diego aceitou as oito recomendações.

| | Requisito | Decisão | Onde está |
|---|---|---|---|
| D1 | 6.3.3 MFA obrigatório (L2) | Convidar a ativar o MFA depois do login, enquanto estiver desligado, e torná-lo obrigatório antes do lançamento público (Fase 8). Para um app de saúde é o nível certo; o atrito é uma tela | Convite: feito (PR #30). Obrigatoriedade: tarefa 8.6 em `docs/06-planejamento-e-etapas.md` |
| D2 | 6.2.12 senhas vazadas | API Pwned Passwords com *k-anonymity*, falha aberta. A API precisa de saída de rede para `api.pwnedpasswords.com` (HTTPS); `HB_PWNED_PASSWORDS_URL` vazio desliga | Feito (PR #29) |
| D3 | 7.1.1 duração da sessão | Manter 14 dias ociosos e 30 de teto: token de acesso de 10 min, refresh rotativo com detecção de roubo, revogação imediata e lista de sessões compensam | Sem mudança |
| D4 | 7.5.2 reautenticar para encerrar sessões | Manter sem reautenticação: encerrar sessão protege a conta e, no pior caso, só obriga o dono a entrar de novo | Sem mudança |
| D5 | 6.1.1 bloqueio malicioso | Manter o bloqueio por conta (até 1 h), destravado pela redefinição de senha. Rever se aparecer abuso | Sem mudança |
| D6 | 6.4.4 perdeu celular e códigos | Processo de suporte com verificação (confirmar o e-mail e dados do cadastro) antes do lançamento | Lista da Fase 8 |
| D7 | 6.5.5 janela do TOTP | Manter ±1 passo (padrão dos apps autenticadores); o anti-reuso impede usar o mesmo código duas vezes | Sem mudança |
| D8 | 7.2.4 token novo depois de trocar a senha | Trocar a senha encerra todas as sessões e emite uma nova para quem trocou | Feito (PR #29) |
