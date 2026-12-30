# apps/web

Interface do Health Body (Next.js 16, App Router, React 19, TypeScript estrito, Tailwind CSS v4).

**Status:** Fase 3 (leitura dos exames): Documentos com a leitura e Exames prontos; revisão no PR 10. Fase 1. Telas de entrada (PR 9a) e da conta (PR 9b) prontas: cadastro, confirmação de e-mail, login com MFA, recuperação de senha, Perfil de saúde, Segurança e Privacidade.

| Comando | O que faz |
|---|---|
| `npm ci` | Instala as dependências (versões fixas no `package-lock.json`) |
| `npm run dev` | Servidor de desenvolvimento em `http://localhost:3000` |
| `npm run lint` | ESLint (`eslint-config-next`) |
| `npm run typecheck` | `tsc --noEmit` |
| `npm test` | Vitest + Testing Library (jsdom) |
| `npm run build` | Build de produção |
| `npm run check:headers` | Depois do build: sobe `next start` e confere CSP com nonce, HSTS e os demais cabeçalhos de verdade |
| `npm run e2e` | e2e com Playwright (prefira `make e2e` na raiz, que carrega o `.env` e compila antes) |
| `npm run contracts` / `contracts:check` | Gera (ou confere) `src/lib/api/schema.d.ts` a partir de `packages/contracts/openapi.json` |

Requer Node.js 22.22.2 ou mais novo (ver `.nvmrc`).

**Tokens:** `src/app/globals.css` importa `design/tokens/tokens.css` e `design/tokens/tailwind.css`. Não defina cores, raios ou tamanhos de fonte à mão; use os utilitários gerados (`bg-surface`, `text-fg-muted`, `bg-attention-bg`…). Para mudar um token, altere no Penpot e rode `make tokens` na raiz.

## Telas de entrada

Iguais ao Penpot (arquivo "Health Body - Design System e Telas", páginas Telas Desktop e Telas Mobile). Rotas em pt-BR, as mesmas dos links dos e-mails:

| Rota | Telas do Penpot |
|---|---|
| `/entrar` | Login, Login erro, Login bloqueado, MFA, MFA usar código de recuperação |
| `/criar-conta` | Cadastro e, depois do envio, Verificar e-mail |
| `/verificar-email#token=` | E-mail confirmado e Link inválido (com pedido de link novo) |
| `/esqueci-senha` | Esqueci a senha e Enviado |
| `/nova-senha#token=` | Nova senha e Link inválido |
| `/` | Entrada autenticada provisória ("Olá, nome", Sair) até o Resumo |

- **Etapas na mesma página:** "Confirme seu e-mail", o MFA e o código de recuperação trocam de etapa sem navegar, então o e-mail e o `mfa_token` ficam só na memória, nunca na URL. O token dos links de e-mail é lido do fragmento uma vez e apagado do endereço (`history.replaceState`).
- **Erros:** a API manda códigos; as mensagens ficam em `src/lib/api/problems.ts`. Formulário com mais de um erro mostra um resumo com link para cada campo, que recebe o foco; cada campo traz `aria-invalid` e a mensagem ligada por `aria-describedby`. Bloqueio de login e limite do MFA mostram a contagem regressiva do `Retry-After`.
- **Senha:** medidor com o zxcvbn (`@zxcvbn-ts`, dicionários comum, inglês e português), carregado só nas telas de senha. Ele é igual ou mais exigente que o servidor, que continua decidindo. `autocomplete` correto em todos os campos (`email`, `current-password`, `new-password`, `one-time-code`, `bday`, `nickname`), colar liberado e botão de mostrar a senha com `aria-pressed`.
- **Código do MFA:** um único campo real com `autocomplete="one-time-code"` (aceita colar e o preenchimento do sistema), desenhado como seis caixas; envia sozinho ao completar 6 dígitos.
- **Consentimentos:** o cadastro mostra os textos de `src/content/consent.json`, exportado do catálogo pela API (`make contracts`), e envia a versão do texto mostrado. O texto completo abre num `<dialog>` nativo.
- **Diferenças decididas em relação ao Penpot antigo, já corrigidas nele:** sem "Confiar neste dispositivo por 30 dias" (a API não tem e enfraqueceria o segundo fator); código de recuperação no formato real `xxxx-xxxx-xxxx`; aceite só dos Termos de uso, porque a Política de privacidade ainda não existe (pendência jurídica, documento 05).

## Telas da conta

| Rota | Telas do Penpot |
|---|---|
| `/perfil` | Perfil de saúde (dados de saúde e conta) |
| `/perfil/seguranca` | Segurança (senha, verificação em duas etapas, dispositivos conectados) |
| `/perfil/privacidade` | Privacidade e Revogar consentimento (consentimentos, seus dados, atividade da conta) |
| `/verificacao-em-duas-etapas` | MFA ativar e MFA códigos de recuperação; `?modo=novos-codigos` gera códigos novos; `?origem=convite` volta ao início ao concluir ou desistir |
| `/proteja-sua-conta` | MFA convite: depois de cada login sem MFA, convida a ativar ("Ativar agora" ou "Agora não"); quem já tem MFA segue para o início (ASVS 6.3.3, decisão D1) |

- **Moldura** (`src/components/account/account-shell.tsx`): barra lateral no desktop; no celular, barra de abas fixa embaixo (Resumo, Exames, Tendências, Documentos e, no meio, "Enviar exames", que leva a Documentos), com alvos de 48 px e a margem da área segura. Insights abre pelo Resumo e o Perfil pelo avatar (no topo do celular e no cabeçalho do desktop). "Voltar" só aparece nas telas de dentro e leva à aba de origem (`/exames/x` → `/exames`; o resto → `/`); as telas de primeiro nível não têm voltar. Sem sessão, vai para o login; se a sessão acabar (em outra aba, por exemplo), também. Um item de menu sem tela aparece como "em breve", sem link (hoje todos têm tela). A busca e o sino do topo do Penpot ficam para quando existirem.
- **Perfil:** data de nascimento, sexo biológico (controle segmentado com rádios), fuso (lista IANA do navegador), altura e peso (aceita vírgula). Com o consentimento de dados de saúde revogado, salvar explica e leva à Privacidade. O nome de exibição se muda aqui; o e-mail é só leitura.
- **Segurança:** trocar a senha pede a atual e mostra o medidor (todas as sessões são encerradas e esta recebe uma nova, que o web passa a usar sem pedir login). MFA ativo mostra a data de ativação e os códigos restantes; desativar pede a senha e um código do app ou de recuperação. Sessões com o rótulo do aparelho e o último acesso; encerrar uma ou todas as outras.
- **Privacidade:** consentimentos com "Ler", "Revogar" (com o diálogo do Penpot: efeitos e prazo de 30 dias) e "Aceitar" na versão vigente; termos não se revogam aqui. Os insights da IA (`ai_insights`, Fase 4) se ligam pelo diálogo do Penpot Insights / Consentimento (`InsightsConsentDialog`, o mesmo da tela Insights), e o diálogo de revogação avisa que os insights escritos são apagados. Com dados de saúde revogados, a data até quando os dados ficam guardados. Exportar e excluir conta aparecem desativados até a Fase 6. A atividade da conta mostra os eventos da auditoria em pt-BR, com o aparelho nos logins, e é recarregada quando um consentimento muda.
- **Ativar MFA:** QR code gerado no navegador (`qrcode`, SVG como imagem `data:`, permitido pela CSP), chave em grupos de 4 com botão de copiar, código de 6 dígitos; depois, os 10 códigos com copiar, baixar `.txt` e a confirmação "Guardei" antes de concluir.
- Os formulários de "Alterar senha" e de "Desativar" a verificação em duas etapas abrem dentro do próprio cartão (Penpot: Segurança / Alterar senha e Segurança / Desativar verificação).

## Documentos (Fase 2)

| Rota | Telas do Penpot |
|---|---|
| `/documentos` | Documentos, Documentos / Enviando, Vazio, Envio bloqueado, Excluir, Leitura desligada e Consentimento de IA |
| `/exames` e `/exames/{id}` | Exame lido / Desktop e Mobile (a lista `/exames` usa a mesma tabela) |
| `/exames/{id}/revisar` | Revisão assistida / Desktop e Mobile |
| `/exames/{id}` com estado (Fase 4) | Exame analisado / Desktop e Mobile |
| `/exames/analito/{slug}` (Fase 4) | Exame / LDL / Desktop e Mobile; com uma coleta só, Exame / LDL / Uma coleta / Desktop |
| `/insights` (Fase 4) | Insights, Insights / Desligados e Insights / Consentimento, Desktop e Mobile |
| `/` (Fase 5) | Resumo, Resumo / Vazio, Lendo o primeiro exame (Desktop e Mobile) e Carregando (Desktop); Busca / Aberta |
| `/tendencias` (Fase 5) | Tendências, Tendências / Comparar datas (Desktop e Mobile) e Uma coleta só (Desktop) |
| `/relatorio` (Fase 5) | Relatório / A4 |
| `/exames` com filtros e `/documentos` com a etapa (Fase 5) | Exames / Filtrado e Documentos / Processando com etapa, Desktop e Mobile |

- **Envio** (`src/lib/documents/use-uploads.ts`): o navegador confere tipo e tamanho (até 20 MB), calcula o SHA-256 (`crypto.subtle`), registra na API e envia **direto ao armazenamento** pela URL pré-assinada, com `XMLHttpRequest` (o `fetch` ainda não informa o progresso do envio). Até 3 arquivos ao mesmo tempo e 20 por lote; rede caída tenta de novo até 3 vezes; cancelar interrompe e apaga o registro; "Tentar de novo" recomeça. A CSP libera em `connect-src` só a origem do armazenamento (`HB_S3_PUBLIC_URL`, a mesma variável da API).
- **Progresso** (`src/lib/documents/events.ts`): lê o SSE de `/api/v1/documents/events` com `fetch` (o `EventSource` não manda `Authorization`), reconecta com `Last-Event-ID` e recarrega a lista a cada reconexão. Cada evento traz só o id; o estado vem de `GET /v1/documents/{id}`. Enquanto houver documento em verificação, a tela também consulta a cada 5 s.
- **Ver e baixar**: link de uso único da API. "Ver" abre a aba no próprio clique (senão o navegador bloqueia) e só depois recebe o endereço; "Baixar" navega para o link com `attachment`.
- **Moldura**: `AppShell` (`src/components/account/account-shell.tsx`) é a moldura comum das telas autenticadas; `AccountShell` é a do Perfil, com as abas. O conteúdo de Documentos só monta depois de a moldura recuperar a sessão.
- **Leitura (Fase 3)**: colunas Laboratório e Data da coleta (do resumo `exam` do documento), abas Todos, Processando, Revisar e Concluídos, e estados Processando, Revisar ("N valores a confirmar", leva ao exame), Concluído ("N resultados") e Falhou (motivo, com "Tentar ler de novo"). A ação principal muda com o estado; Ver, Baixar, Ver resultados e Excluir ficam em "Mais ações" (fecha com Esc e clique fora). Sem o consentimento de IA na versão vigente, aviso de leitura desligada, "Ligar leitura" em cada documento parado e o pedido depois de um envio (uma vez por sessão; "Agora não" guarda em `sessionStorage`). Ligar registra o consentimento com a versão do termo mostrado e pede a leitura (`POST /v1/documents/{id}/extract`) dos documentos guardados.
- **Exames** (`src/components/exams/`): `/exames` lista os laudos lidos (laboratório, coleta, resultados, Pronto ou Revisar); `/exames/{id}` mostra os resultados por categoria na ordem do laudo, com o nome como está no laudo, a página, a faixa do laudo (ou a do catálogo) e o que precisa de confirmação, mais "Ver laudo em PDF" e o rodapé "Informação educativa. Não substitui avaliação médica.". O número sai em pt-BR (`Intl.NumberFormat`).
- **Revisão** (`src/components/exams/review-page.tsx`, [ADR 0009](../../docs/adr/0009-pdf-desenhado-no-navegador-com-pdfjs.md)): a página do laudo é desenhada com o pdf.js (`src/lib/pdf/pdf.ts`, carregado só nesta tela, `useWasm` e XFA desligados) e a linha do valor é destacada com a caixa gravada pelo worker (`pdf-page.tsx`); as outras linhas a conferir na mesma página ficam tracejadas. Na fila entram só os valores com motivo de revisão e a data da coleta, se faltar. Conferir sem mudar só marca na tela; corrigir grava na hora o que mudou (`PATCH /v1/observations/{id}`, a unidade e o analito vêm de `GET /v1/analytes`); "Não consigo ler" tira o número e o valor fica fora das análises; "Salvar revisão" (`POST /v1/exams/{id}/confirm`) só libera com tudo conferido. O número é lido em pt-BR (`src/lib/exams/parse.ts`: "13,8", "4.500", "< 0,5"). Teclado: o foco vai para o valor ativo, Enter confere e passa ao próximo, a área do laudo rola pelo teclado; o progresso é anunciado por `aria-live`. No celular, um valor por vez com o trecho do laudo ampliado em volta da linha e "Ver página".
- **Estado e análise (Fase 4)** (`src/components/analysis/`, `src/lib/exams/labels.ts`): num exame pronto, cada resultado mostra o selo (Normal, Atenção, Alterado, Crítico ou Sem faixa, sempre com texto) e o detalhe ("Acima da faixa", "Perto do limite e subindo", "Fora das análises"); o nome do analito leva à página dele. Valor crítico mostra o aviso fixo no topo ("Potássio em 6,8 mmol/L, muito acima da faixa. Procure atendimento médico."), escrito por regra, e a lista de exames marca "N valores críticos". A página do analito (`GET /v1/analytes/{slug}/series`) tem a última coleta com o selo e a variação contra a anterior, o gráfico (SVG próprio, `series-chart.tsx`, com a faixa sombreada, o laboratório novo tracejado e um resumo em `aria-label`; a tabela é o equivalente para leitores de tela), os períodos 6 meses, 1 ano e Tudo, o sinal "Subindo há N coletas seguidas", o primeiro exame, a variação e o número de exames no período, e o histórico com o link para cada exame. Com uma coleta só, "Sem dados suficientes para a tendência"; sem coletas, o convite para enviar exames.
- **Insights (Fase 4, PR 12a)** (`src/components/insights/`): `/insights` mostra a base ("Com base em 5 coletas, de mar/25 a dez/26 · atualizados em ..."), o aviso fixo de valor crítico, os cartões (selo da severidade nas cores do estado: Informativo, Atenção, Importante; título e texto da IA; "Em que se baseia" com valor e mês de cada evidência, cada uma levando ao exame; "Para conversar com seu médico"; "Ver {analito}") e o rodapé fixo. Desligados: o board Insights / Desligados e o diálogo do termo (`InsightsConsentDialog`); ligar e "Atualizar" só pedem uma rodada, e a tela consulta de novo a cada 3 s, por até 90 s, até a data de atualização mudar. Dentro do intervalo de 10 minutos, o botão fica desligado e a tela diz a partir de que horas dá para atualizar. Na página do analito, "O que a IA notou" mostra os insights do analito (e os gerais que o citam) ou o convite para ligar. O item Insights do menu passa a ter link. **Diferenças em relação ao Penpot:** o texto do insight usa "há N meses" e durações ("em 21 meses") em vez de "mar/25", porque o resumo que vai à IA não tem datas (D3); a lista "Em que se baseia" mostra o mês porque vem do banco. A página do analito não tem o cartão "Sobre o LDL" (a explicação do exame precisa de textos revisados no catálogo); o insight fica num bloco próprio. No celular, a tela Insights se abre pelo Resumo e pela página do analito.
- **Resumo (Fase 5, PR 6)** (`src/components/home/summary-page.tsx`): `/` é o Resumo, numa ida a `GET /v1/dashboard`. Mostra a pontuação geral com o rótulo das regras (Ótimo, Bom, Atenção, Precisa de cuidado), a diferença em pontos contra o exame anterior e "Baseada em N de M categorias · não é diagnóstico"; as categorias com nota e o selo; o exame em destaque (escolhido pela API) com o gráfico, a variação e o sinal de várias coletas na mesma direção; até 3 insights com "Ver todos" ou o convite para ligar; e os resultados do último exame com referência, estado e tendência. Estados: carregando (blocos com `aria-busy`), vazio (convite e os 3 passos), lendo o primeiro exame, e o aviso "N documentos em leitura" quando já há dados. O aviso de valor crítico e o do código de recuperação (`/?recuperacao=N`) ficam no topo. No celular, o título é "Olá, Marina" com o dia da semana; no desktop, "Resumo da sua saúde". Os dados do Resumo são pedidos de dentro da moldura, que só monta o conteúdo depois de recuperar a sessão (sem 401 e segunda tentativa). **Diferenças em relação ao Penpot:** "Lendo o primeiro exame" ainda não mostra as 5 etapas (a API não expõe a etapa; entra no PR 10); as categorias são cartões com número e selo em vez de anéis; o destaque não tem os períodos 6 meses, 1 ano e Tudo (ficam na página do analito, aberta por "Ver histórico"); a tabela não tem a coluna Coleta, porque todos os resultados são do mesmo exame, cuja data está no subtítulo.
- **Tendências (Fase 5, PR 7)** (`src/components/trends/`): `/tendencias` junta `GET /v1/scores`, `GET /v1/trends` e `GET /v1/compare` (sem datas: as duas últimas coletas). "Evolução da nota de saúde": a nota geral e as 3 categorias com a nota mais baixa na última coleta, de 0 a 100, cada série com cor e traço próprios (`score-chart.tsx`, SVG próprio), botões para mostrar e esconder as categorias, a variação desde a primeira coleta e "Ver os números", a tabela equivalente. "Desde a última coleta": as datas comparadas, melhoraram, pioraram e estáveis, com os nomes. "O que mudou": os que melhoraram ou pioraram, com antes → depois, a variação em % e o filtro Todos, Melhoraram e Pioraram. "Atenção à direção": os exames com 3 ou mais coletas seguidas na mesma direção, com onde a última está ("ainda normal", "perto do limite", "fora da faixa"), e o aviso "Isso é um sinal para acompanhar, não um diagnóstico.". Com uma coleta só ou nenhuma, o convite para enviar exames. Tendências passou a ter link no menu e nas abas. **Diferenças em relação ao Penpot:** "Comparar datas" e "Comparar analitos" entram no PR 8; "Estáveis" diz "Mudança pequena perto da faixa de referência" em vez de "Variação menor que 5%", porque a regra compara com a largura da faixa, não com o valor.
- **Diferenças em relação ao Penpot**: as telas de exame seguem os boards Exame lido / Desktop e Mobile (criados em 28/12/2026 a partir de Exames, sem situação, nota da categoria e histórico, que são da Fase 4); no web os grupos seguem a ordem do catálogo (Hemograma antes de Lipídios), e o board mostra Lipídios primeiro. "Processando" não mostra a etapa ("Etapa 3 de 5") nem a barra, porque a API ainda não expõe a etapa. Na página do analito (Fase 4) ficam para depois o cartão "O que é o LDL" (o catálogo ainda não tem o texto de cada analito; o insight do analito entra no PR 12), a escada de referências (Ótimo, Desejável, Limítrofe, Alto: o catálogo tem uma faixa só) e a coluna Documento do histórico (o nome do arquivo é cifrado; o link leva ao exame, que abre o PDF).

## Testes e2e (Playwright)

`e2e/fase-1.spec.ts` e `e2e/fase-2.spec.ts`, com a API de verdade (uvicorn com PostgreSQL, Redis e Mailpit), o worker (Celery, com SeaweedFS e ClamAV; o Playwright espera o "ready" no log) e o build de produção (`next start`, CSP estrita). `make up-av migrate` e depois `make e2e` na raiz (ele também libera a porta 3310 no CORS do armazenamento); localmente usa o Chrome instalado (`HB_E2E_CHANNEL=chrome`), no CI o Chromium do Playwright (job `e2e (Playwright)`).

- Cadastro, link do e-mail (lido no Mailpit), login, ativação do MFA com o código calculado da chave na tela, login com o app, login com código de recuperação e recusa do código reutilizado.
- Recuperação de senha com a sessão de outro navegador caindo; bloqueio com contagem regressiva; login só com teclado; axe (WCAG 2.2 A e AA, sem violação grave) em todas as telas da fase; celular sem rolagem lateral e com "Sair da conta".
- Fase 2: 20 PDFs ao mesmo tempo guardados sem nenhuma requisição à própria origem levar o arquivo (o PUT vai ao armazenamento e a URL não leva o nome); EICAR dentro de um PDF válido recusado pelo ClamAV e arquivo que não é PDF recusado pela validação; ver (aba com link de uso único, que não serve duas vezes), baixar (mesmo conteúdo e nome) e excluir; uma pessoa sem acesso a nada da outra; axe em Documentos vazia e com documento; celular sem rolagem lateral. Os PDFs são montados no próprio teste (`buildPdf`), e o EICAR em tempo de execução.
- Uma guarda em todo teste falha com qualquer violação de CSP ou erro de JavaScript.

## API: proxy `/api`

O navegador só fala com a própria origem. `src/app/api/[...path]/route.ts` repassa `/api/v1/*` para `HB_API_URL` (lida no servidor a cada requisição; nunca chega ao navegador). Regras, em `src/lib/api/proxy.ts`:

- Só caminhos `/v1/...` com segmentos simples (sem `..`, `%2f`, espaços); query de até 2048 caracteres. Fora disso, `404` sem tocar a API.
- Só cabeçalhos conhecidos nos dois sentidos. Para a API: `accept`, `accept-language`, `authorization`, `content-type`, `origin`, `user-agent`, `x-requested-with`, `x-request-id`, `x-forwarded-for` e, do cookie, **só** o `hb_refresh`. De volta: `content-type`, `cache-control`, `retry-after`, `www-authenticate`, `x-request-id` e todos os `Set-Cookie`.
- Corpo de até 1 MiB (declarado ou não), 15 s de tempo limite (`504`), API fora do ar `502`, sem `HB_API_URL` `503`, redirecionamento da API vira `502`. Respostas com `Cache-Control: no-store` quando a API não define e CSP `default-src 'none'`.
- **IP do cliente:** o `next start` não acrescenta o IP da conexão ao `X-Forwarded-For`; repassa o que recebeu (e só preenche quando o cabeçalho vem vazio). Por isso o web **não pode ficar exposto direto**: em produção, um balanceador de confiança na frente dele acrescenta o IP real, e a API usa `HB_TRUSTED_PROXY_COUNT` igual ao número desses balanceadores (o Next não conta). Localmente, `0`.
- A API precisa de `HB_REFRESH_COOKIE_PATH=/api/v1/auth` (o caminho que o navegador vê).

Para desenvolver com a API: na raiz `make up migrate`, a API em `cd apps/api && set -a && . ../../.env && set +a && uv run uvicorn health_body_api.main:create_app --factory --port 8000`, e o web em `cd apps/web && set -a && . ../../.env && set +a && npm run dev`.

## Cabeçalhos de segurança

- **CSP com nonce por requisição** (`src/proxy.ts`, política em `src/lib/security/headers.ts`): `script-src 'self' 'nonce-…' 'strict-dynamic'`, `style-src 'self' 'nonce-…'`, `connect-src 'self'`, `object-src 'none'`, `base-uri 'none'`, `frame-ancestors 'none'`, `form-action 'self'`, `upgrade-insecure-requests`. Sem `unsafe-inline` nem `unsafe-eval` em produção; em desenvolvimento entram `unsafe-eval` (pilha de erro do React), `unsafe-inline` em estilos e `ws:` (HMR).
- **Toda página é renderizada por requisição** (`await connection()` e `export const instant = false` no layout raiz). Com `cacheComponents`, uma página pré-renderizada no build sairia com scripts sem nonce e o navegador bloquearia todos eles (testado no Chrome: tela sem JavaScript). Custo: sem casca estática nem cache de CDN nas páginas; os arquivos de `_next/static` continuam em cache.
- Fixos em todas as respostas (`next.config.ts`): `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, `Cross-Origin-Opener-Policy` e `Cross-Origin-Resource-Policy: same-origin`, `Permissions-Policy` sem câmera, microfone, localização, pagamento e USB, e HSTS de 2 anos com subdomínios e `preload` (só em produção). Sem `X-Powered-By`.

## Cliente tipado e sessão

- `src/lib/api/client.ts`: `api` (openapi-fetch) com os tipos de `src/lib/api/schema.d.ts`, gerados do contrato. Mudou a API: `make contracts` na raiz; o CI falha se o contrato ou os tipos estiverem desatualizados.
- `src/lib/api/session.ts`: o token de acesso fica **só na memória** (nada em `localStorage`, `sessionStorage` ou cookie legível). Ao abrir a página, `refreshSession()` usa o cookie HttpOnly para pegar um token novo. Toda requisição leva `Authorization` e `X-Requested-With: health-body`; com `401`, renova uma vez (uma só renovação em andamento para várias requisições) e repete; renova antes de usar um token a menos de 30 s de vencer. Em login, cadastro, refresh e afins o `401` não dispara renovação. `logout()` limpa a memória mesmo com a API fora.
