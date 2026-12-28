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

**Varredura** (`health_body.sweep_documents`, a cada `HB_SWEEP_EVERY_SECONDS`): expira envios abertos há mais de `HB_PENDING_UPLOAD_MINUTES` (apaga a quarentena) e reenfileira documentos parados em `uploaded` (`HB_STUCK_UPLOADED_MINUTES`) ou `scanning` (`HB_STUCK_SCANNING_MINUTES`), pelas funções `expire_stale_uploads` e `stuck_documents` do banco. Também reenfileira a leitura de documentos parados em `extracting` há mais de `HB_STUCK_EXTRACTING_MINUTES` (função `stuck_extractions`, migração `0009`).

**Leitura** (`health_body.read_document`, `reading.py`, Fase 3): enfileirada logo depois de `stored`. Sem o consentimento de IA da pessoa, o documento continua `stored` e o evento `awaiting_ai_consent` avisa a tela (decisão D6); com `HB_LLM_PROVIDER=none`, também continua `stored`. Com consentimento e provedor: `extracting`, decifra o PDF na memória, lê o texto e faz OCR das páginas só de imagem (subprocesso isolado), tira a identificação com os dados de `worker_person()`, extrai com o modelo, normaliza e grava exame, resultados e a execução (`extraction_runs`) numa transação. Termina em `ready`, `review` (algum motivo de revisão) ou `failed` com `fail_reason`. Pode rodar de novo: os resultados anteriores do documento são trocados, e uma execução `ok` com a mesma entrada no mesmo documento não chama o provedor de novo (cache por pessoa, D9). Falha passageira tenta de novo até 8 vezes. O texto do laudo nunca é gravado.

## Leitura do laudo (Fase 3)

Os módulos abaixo formam a leitura, ligada à tarefa `health_body.read_document` desde o PR 7b. As telas de consentimento, de exames e de revisão entram nos PRs 9 e 10.

- **Isolamento comum** (`isolation.py`): toda biblioteca que interpreta o conteúdo do PDF roda num subprocesso `python -I`, com ambiente vazio, teto de memória, CPU e arquivos abertos, sem gravação em disco e com tamanho máximo de resposta. A validação (`inspect_pdf.py`) e a leitura do texto usam o mesmo mecanismo.
- **Texto** (`extract_text.py`, `pdfplumber` 0.11.11): palavras com a posição na página, agrupadas em segmentos (mesma altura forma uma linha; um espaço horizontal de mais de 12 pontos divide a linha, para colunas não se misturarem). Página com menos de 30 letras e números, ou coberta pela metade ou mais por imagem e com pouco texto, é marcada como imagem e vai para o OCR. Limites: 512 MiB e 60 s por documento, 6.000 palavras por página; estourou, `too_complex` (inclusive um PDF de 1 MB que descompacta para 700 MB, testado). O texto nunca é gravado.

- **OCR** (`ocr.py`): para cada página marcada como imagem, o pypdfium2 desenha a página a 300 dpi em tons de cinza (no máximo 40 megapixels; se for preciso descer abaixo de 150 dpi, `too_large`) e o Tesseract 5 (`por`, modo de página automático) lê pela entrada e pela saída padrão, sem arquivo temporário. Devolve as palavras com a posição em pontos do PDF, a confiança de cada uma e a confiança da página. Uma página por subprocesso (1 GiB, 60 s de CPU, 90 s), até 20 páginas por documento. Sem OCRmyPDF nem pytesseract (decisão D1 do plano da Fase 3). Precisa dos pacotes `tesseract-ocr` e `tesseract-ocr-por` (no Fedora, `tesseract` e `tesseract-langpack-por`).

- **Remoção de identificação** (`deidentify.py`, decisão D5): três camadas de regras, sem modelo de NER. (1) Região de resultados: o cabeçalho vai até a última linha de identificação acima do primeiro exame reconhecido pelo catálogo, e dele só passam o nome do laboratório e as datas de coleta e liberação. (2) Segmentos que começam com rótulo de identificação ("Paciente:", "CPF:", "Protocolo:"...) saem inteiros; nos outros, CPF, CNS, RG, telefone (só com DDD entre parênteses ou celular começando por 9, para faixas como "1500-4500" não virarem telefone), e-mail, CEP, endereço, CRM e afins, nome depois de "Dr(a)." e números com 10 dígitos ou mais viram marcadores. (3) Nome, e-mail e data de nascimento da conta são mascarados onde aparecerem. A comparação ignora acento e maiúsculas. O relatório conta o que saiu por tipo, sem conteúdo. Cada segmento que passa guarda o índice do segmento de origem.

Os testes leem todos os laudos sintéticos e conferem que cada valor do gabarito aparece na página certa. Na remoção de identificação: nenhum valor impresso, nenhuma parte de nome e nenhuma sequência de 6 dígitos de documento chega à saída, nos 36 laudos com texto e nos 36 escaneados lidos por OCR; todos os resultados, o laboratório e a data de coleta continuam (nos escaneados, a limpeza tira 5 de 449 valores que o OCR leu, e o teste exige no máximo 3%). No OCR, a amostra de um laudo escaneado por layout acerta 92% dos valores (medido em 27/12/2026; o teste exige 85%); os erros são confusões típicas ("I" no lugar de "1", espaço depois da vírgula) e todo valor lido por OCR vai para a revisão. Sem o Tesseract na máquina, os testes de OCR são pulados (no CI são obrigatórios). Os laudos escaneados vêm de `make fixtures-scanned`; no CI são gerados antes dos testes.

- **Extração por IA** (`llm.py`, `extraction.py`, [ADR 0008](../../docs/adr/0008-provedor-de-ia-e-o-que-vai-para-ele.md)): o texto sem identificação vai ao provedor uma linha visual da página por linha de texto, com as colunas separadas por " | " e cada trecho com o índice do segmento de origem. O prompt é versionado em `prompts/extraction/<versão>.md` e a resposta é conferida contra `packages/contracts/extraction.schema.json`. Até 3 tentativas (2 no modelo principal, 1 no de reserva); resposta fora do schema ou com caracteres de controle não é usada; sem resposta válida, o laudo vai para revisão; erro passageiro do provedor sobe para a tarefa tentar mais tarde. Todo valor precisa estar no texto da linha indicada (senão, `value_not_in_source`). Modo JSON por padrão (`HB_LLM_RESPONSE_FORMAT`): no `gpt-4.1` de testes, o modo estrito de JSON Schema quebrava letras acentuadas.
- **Respostas gravadas:** `uv run python scripts/record_llm.py --env-file <.env do recurso de testes>` roda os 36 laudos sintéticos com o modelo real e grava as respostas em `tests/fixtures/llm/<versão do prompt>/`; o CI as reproduz com o `FakeProvider`. Gravado em 28/12/2026 com o `gpt-4.1`: 494 de 494 valores, nomes, unidades, faixas e datas certos, nenhum valor fora do texto, 1 marcação de "fora da faixa" errada, cerca de 1.450 tokens de entrada e 920 de saída por laudo. Mudou o prompt ou a montagem do texto: grave de novo.
- **Avaliação** (`evaluation.py`, decisão D8; resultados em [`docs/evaluations/`](../../docs/evaluations/README.md)): F1 por campo (analito, valor, unidade, faixa, marcação), data, laboratório, parte que vai para revisão, tokens e custo por laudo. No CI, `tests/test_evaluation.py` mede as respostas gravadas. Com o modelo real, `uv run python scripts/evaluate_llm.py --env-file <.env do recurso de testes> --models gpt-4.1-mini,gpt-4.1 [--scanned] [--out ../../docs/evaluations/<data>.md]`; os escaneados (`--scanned`) precisam do Tesseract, que no Fedora roda na imagem de OCR com o `.env` montado só para leitura (`docker run ... -v <.env>:/secrets/env:ro ... --env-file /secrets/env`). No GitHub, o workflow manual **avaliacao-ia**.
- **Custo** (`pricing.py`): cada leitura grava `extraction_runs.cost_estimate` em USD, com os preços Data Zone por 1 milhão de tokens tirados da API de preços do Azure (data da consulta no arquivo). Modelo fora da tabela fica sem custo.
- **Modelos de raciocínio** (família GPT-5): recusam `temperature=0`. O adaptador descobre isso no primeiro erro 400 e passa a chamá-los sem temperatura e com `reasoning_effort` (`HB_LLM_REASONING_EFFORT`, padrão `low`).

- **Normalização** (`normalize.py`, decisão D7): casa o nome com o catálogo (exato; nome muito parecido vai para revisão), lê o número no formato brasileiro com o qualificador (`<`, `>`), converte a unidade (e o % do leucograma diferencial pelo total de leucócitos), lê a faixa do laudo ou usa a do catálogo para o sexo e a idade, e marca os motivos de revisão: `ocr`, `low_confidence`, `implausible`, `unit_unknown`, `unmatched`, `fuzzy_match`, `not_numeric`, `value_not_in_source` e, no exame, data ausente, inválida ou futura. Nas respostas gravadas dos 36 laudos, os 494 resultados casam com o analito certo, sem nenhum motivo de revisão.

O worker usa a configuração da API (`health_body_api.config`) para armazenamento, chaves e limites, pela dependência local `health-body-api`, para os dois nunca discordarem.

