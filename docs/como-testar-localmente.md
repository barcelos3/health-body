# Como testar o app no computador

Passo a passo para usar o Health Body localmente, como uma pessoa usaria: criar a conta, entrar e enviar laudos. Conferido em 28/12/2026, no fim da Fase 3, PR 6.

> **Use só laudos sintéticos** (`tests/fixtures/pdfs/`). Nunca envie um exame real, nem localmente: o ambiente local não tem as proteções de produção e a leitura por IA usa um recurso de testes.

## O que dá para testar hoje

| Funciona | Ainda não (entra nos próximos PRs) |
|---|---|
| Cadastro com confirmação por e-mail, login, sair, recuperar a senha | Ver os resultados lidos no app (Fase 3, PRs 8 a 10): o worker já lê depois de guardar, mas só com o provedor de IA configurado (abaixo) e o consentimento de IA dado; a tela do exame ainda não existe |
| Verificação em duas etapas (MFA) com um app autenticador, códigos de recuperação | Revisão dos valores e tela do exame com dados de verdade (Fase 3, PRs 9 e 10) |
| Perfil, consentimentos e revogação, sessões, atividade da conta | Status, tendências, pontuação e insights (Fase 4) e dashboard (Fase 5) |
| Documentos: enviar vários PDFs, progresso em tempo real, antivírus, ver, baixar e excluir | |

## Pré-requisitos (uma vez)

- Docker com Compose.
- [uv](https://docs.astral.sh/uv/) (instala o Python 3.12 sozinho).
- Node.js 22.22.2 ou mais novo.
- Opcional, só para os testes de OCR: `sudo dnf install tesseract tesseract-langpack-por` (Fedora) ou `sudo apt install tesseract-ocr tesseract-ocr-por` (Debian/Ubuntu).

```bash
cp .env.example .env        # valores de desenvolvimento, já prontos
make install                # dependências do web, da API e do worker
```

## Subir o ambiente

```bash
make up-av migrate          # banco, Redis, armazenamento S3, e-mails de teste e antivírus; migrações e catálogo
make dev                    # API, worker e web juntos, com os logs neste terminal (Ctrl+C para os três)
```

Se o Docker Desktop estiver parado, use `DOCKER_CONTEXT=default make up-av migrate`. O antivírus leva cerca de 1 minuto para carregar as assinaturas na primeira vez.

| O quê | Endereço |
|---|---|
| App | http://localhost:3000 |
| E-mails enviados pelo app (Mailpit) | http://127.0.0.1:8125 |
| API e documentação interativa | http://localhost:8000/docs |

## Conferir que está tudo de pé

Com o `make dev` rodando, noutro terminal:

```bash
make smoke
```

Ele cria uma conta nova pelo web, confirma o e-mail pelo Mailpit, entra, envia um laudo sintético e espera o worker guardar. No fim, mostra o e-mail da conta criada; a senha de teste está na constante `PASSWORD` de `scripts/smoke_local.py` (o script não imprime senhas).

## Testar como uma pessoa

1. Abra http://localhost:3000 e crie uma conta em **Criar conta**. Use um e-mail inventado (por exemplo `voce@example.com`): nada sai do computador, os e-mails ficam no Mailpit. A senha precisa ser longa (frases funcionam bem).
2. Abra o Mailpit (http://127.0.0.1:8125), abra o e-mail "Confirme seu e-mail" e clique no link.
3. Entre com o e-mail e a senha. O app sugere ligar a verificação em duas etapas: dá para testar com qualquer app autenticador (o QR code aparece na tela).
4. Vá em **Documentos** e envie PDFs de `tests/fixtures/pdfs/` (pode arrastar vários de uma vez). Cada arquivo passa por "Enviando", "Verificando" e "Guardado"; depois dá para ver, baixar e excluir.
5. Para ver uma recusa, envie um arquivo que não é PDF renomeado para `.pdf`: ele aparece como recusado, com o motivo.
6. Em **Perfil**, teste as abas de segurança (trocar a senha, sessões abertas), privacidade (revogar o consentimento de dados de saúde bloqueia novos envios) e a atividade da conta.

## Ler laudos com a IA (opcional)

Por padrão (`HB_LLM_PROVIDER=none`) o documento para em "Guardado". Para o worker ler os resultados, ponha no `.env` `HB_LLM_PROVIDER=azure`, `HB_LLM_ENDPOINT`, `HB_LLM_API_KEY`, `HB_LLM_API_VERSION=2024-10-21` e `HB_LLM_DEPLOYMENT=gpt-4.1-mini` e `HB_LLM_FALLBACK_DEPLOYMENT=gpt-4o` (os modelos de produção, ADR 0008) do recurso de testes (no caso do Diego, os valores `AZURE_OPENAI_*` do `.env` do engenheiro-ia), reinicie o `make dev` e dê o consentimento de IA em Perfil. Envie só laudos sintéticos. O resultado aparece por enquanto só no banco (`exams`, `observations`, `extraction_runs`) e no estado do documento (`ready`, `review` ou `failed`); a tela vem nos PRs 9 e 10.

## Problemas comuns

| O que acontece | O que fazer |
|---|---|
| `make up-av` falha com "Cannot connect to the Docker daemon" | `DOCKER_CONTEXT=default make up-av migrate` |
| O documento fica em "Verificando" | O antivírus ainda está carregando (veja `make ps`) ou o `make dev` não está rodando; o worker tenta de novo sozinho |
| O e-mail de confirmação não chega | Ele está no Mailpit (http://127.0.0.1:8125), não na sua caixa de verdade |
| A senha é recusada por ter aparecido em vazamentos | O app consulta a base de senhas vazadas; escolha outra. Sem internet, deixe `HB_PWNED_PASSWORDS_URL=` vazio no `.env` |
| Muitas tentativas bloquearam o login ou o cadastro | Os limites por IP e por e-mail duram alguns minutos; use outro e-mail ou espere |
| Porta 3000 ou 8000 ocupada | Pare o outro processo, ou o `make dev` anterior (Ctrl+C no terminal dele) |

## Testes automatizados

```bash
make test       # testes dos três apps (precisam do make up-av migrate)
HB_E2E_CHANNEL=chrome make e2e   # e2e com API, worker e web de verdade, em portas próprias
```

Para parar os serviços do Docker: `make down`. Os dados locais (contas, documentos) continuam nos volumes do Docker para a próxima vez.
