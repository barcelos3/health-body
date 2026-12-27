# apps/worker

Worker do Health Body (Python 3.12, Celery com Redis): antivírus, leitura e extração dos PDFs, normalização, regras e insights.

**Status:** Fase 2: validação, antivírus, cifra e guarda dos PDFs enviados. A extração entra na Fase 3.

| Comando | O que faz |
|---|---|
| `uv sync` | Cria o ambiente e instala as versões fixas do `uv.lock` |
| `uv run celery -A health_body_worker.celery_app worker -B -l info` | Sobe o worker com a varredura periódica (`-B`; em produção, um `beat` separado). Precisa do `make up-av` (Redis, PostgreSQL, SeaweedFS e ClamAV) e do `.env` |
| `uv run ruff check . && uv run ruff format --check .` | Lint e formatação |
| `uv run mypy` | Tipos (modo estrito) |
| `uv run pytest` | Testes. Os de integração usam o PostgreSQL, o SeaweedFS e o ClamAV do `make up-av` e são ignorados sem eles; no CI (`HB_REQUIRE_DB=1`, `HB_REQUIRE_CLAMAV=1`) falham |

Configuração por variáveis de ambiente com prefixo `HB_`, por exemplo `HB_REDIS_URL`.

## Processamento de um documento (Fase 2)

A API publica `health_body.process_document` com só os ids (pessoa e documento) depois do envio. O worker:

1. Abre o documento com o papel `hb_worker` e a pessoa declarada (RLS). Só segue se estiver `uploaded` ou `scanning`; consentimento de dados de saúde revogado para tudo sem mudar o estado.
2. Marca `scanning`, baixa da quarentena e confere tamanho e SHA-256 contra o declarado (`hash_mismatch`).
3. **Validação** (`inspect_pdf.py`, `pypdf` 7.4.2): começa com `%PDF-` (`not_pdf`), lê (`corrupted`), sem senha (`encrypted`), até `HB_MAX_PDF_PAGES` páginas (`too_many_pages`), sem JavaScript, `Launch`, anexos, XFA nem formulário de envio (`active_content`). Roda num subprocesso `python -I` com ambiente vazio (nenhuma variável `HB_*`) e limites aplicados antes de ler o arquivo: memória (`HB_INSPECT_MEMORY_MB`, 512), CPU (`HB_INSPECT_CPU_SECONDS`, 20), tempo (`HB_INSPECT_TIMEOUT_SECONDS`, 30), nenhuma gravação em disco. Se o subprocesso morrer, o arquivo é recusado.
4. **Antivírus** (`clamav.py`): `clamd` por INSTREAM em `HB_CLAMAV_HOST:HB_CLAMAV_PORT`. Vírus: `malware`, com o nome da assinatura no evento. Fora do ar: nova tentativa mais tarde, nada é guardado.
5. **Guarda**: cifra com a chave da pessoa (ADR 0007), grava em `HB_S3_DOCUMENTS_BUCKET`, marca `stored` com as páginas e apaga a quarentena. Se a pessoa excluiu o documento no meio do caminho, o objeto recém-gravado é apagado.

Cada passo grava em `processing_events`. Falhas passageiras (banco, armazenamento, antivírus) tentam de novo até 10 vezes, com espera crescente.

**Varredura** (`health_body.sweep_documents`, a cada `HB_SWEEP_EVERY_SECONDS`): expira envios abertos há mais de `HB_PENDING_UPLOAD_MINUTES` (apaga a quarentena) e reenfileira documentos parados em `uploaded` (`HB_STUCK_UPLOADED_MINUTES`) ou `scanning` (`HB_STUCK_SCANNING_MINUTES`), pelas funções `expire_stale_uploads` e `stuck_documents` do banco.

O worker usa a configuração da API (`health_body_api.config`) para armazenamento, chaves e limites, pela dependência local `health-body-api`, para os dois nunca discordarem.

