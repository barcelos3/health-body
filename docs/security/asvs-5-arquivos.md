# Checklist ASVS 5.0: arquivos (V5)

Fecho da Fase 2. Confere o envio, a guarda e a entrega dos PDFs contra o [OWASP ASVS 5.0.0](https://github.com/OWASP/ASVS/tree/v5.0.0/5.0/en), capítulo [V5 File Handling](https://github.com/OWASP/ASVS/blob/v5.0.0/5.0/en/0x14-V5-File-Handling.md). Mesmo formato do [checklist de autenticação e sessão](asvs-5-autenticacao-e-sessao.md).

- **Nível alvo:** L2 (dados de saúde). Itens de L3 entram quando já atendidos ou baratos.
- **Data:** 2026-12-27, sobre a `main` depois dos PRs #31 a #38 e do PR 8 da Fase 2.
- **Requisitos resumidos com palavras próprias**; o texto oficial está no link acima (licença CC BY-SA 4.0).
- **Estados:** Atende · Parcial (atende com ressalva registrada) · Não atende · N/A (não se aplica).
- **Evidência:** testes da API em `apps/api/tests/`, do worker em `apps/worker/tests/`, do web em `apps/web/src/**/*.test.tsx` e e2e em `apps/web/e2e/fase-2.spec.ts`.

## V5.1 Documentação

| # | Nível | Resumo do requisito | Estado | Como atendemos / evidência |
|---|---|---|---|---|
| 5.1.1 | 2 | Documentar tipos, extensões e tamanho máximo (inclusive descompactado) aceitos, como os arquivos ficam seguros para baixar e o que acontece com arquivo malicioso | Atende | Só PDF (`application/pdf`, `.pdf`), até 20 MB e 100 páginas, 20 por vez, 500 documentos e 2 GB por pessoa (decisão D3, `apps/api/README.md`). O conteúdo do PDF não é descompactado nesta fase; o `pypdf` tem limites próprios de estrutura. Malicioso: recusado com o motivo, objeto apagado, evento registrado (`apps/worker/README.md`). Entrega: link de uso único, `nosniff`, CSP sem fontes (`apps/api/README.md`) |

## V5.2 Envio e conteúdo

| # | Nível | Resumo do requisito | Estado | Como atendemos / evidência |
|---|---|---|---|---|
| 5.2.1 | 1 | Só aceitar tamanhos que a aplicação processa sem perda de desempenho ou negação de serviço | Atende | Teto declarado na API (`422 too_large`), amarrado na assinatura do PUT (`Content-Length`; diferente dá `403`) e conferido de novo pelo worker ao ler (`read(max_bytes)`). O binário não passa pela API no envio. Leitura em subprocesso com teto de memória, CPU e tempo (`test_documents_api.py`, `test_storage.py`, `test_pipeline.py::test_objeto_ausente_ou_grande_demais_e_recusado`) |
| 5.2.2 | 1 | Extensão esperada e conteúdo do tipo certo (bytes mágicos, biblioteca especializada) para todo arquivo (L2) | Atende | O navegador recusa o que não é PDF antes de enviar; o worker exige `%PDF-` no início do arquivo (sem lixo antes, contra arquivos poliglotas) e lê com o `pypdf`; ilegível, com senha, com JavaScript, `Launch`, anexos, XFA ou formulário de envio é recusado (`test_inspect_pdf.py`, e2e "arquivo que não é PDF") |
| 5.2.3 | 2 | Arquivos compactados conferidos contra tamanho descompactado e número de arquivos antes de descompactar | N/A | Não aceitamos arquivos compactados. Os fluxos comprimidos dentro do PDF não são descompactados na Fase 2; na Fase 3, a leitura descompacta só no subprocesso isolado, com teto de 512 MiB de memória, 60 s e 6.000 palavras por página; um PDF que descompacta demais vira `too_complex` (pendência A1, resolvida no PR 3 da Fase 3, `extract_text.py` e `isolation.py`, com teste de um PDF de 1 MB que descompacta para 700 MB). Anexos dentro do PDF são recusados |
| 5.2.4 | 3 | Cota de espaço e de número de arquivos por pessoa | Atende | 500 documentos e 2 GB por pessoa, 20 envios abertos, 60 por hora (`test_limite_de_envios_abertos_de_documentos_e_de_espaco`, `test_limite_de_envios_por_hora`) |
| 5.2.5 | 3 | Sem links simbólicos em compactados | N/A | Não aceitamos arquivos compactados |
| 5.2.6 | 3 | Recusar imagens grandes demais em pixels | Atende (por analogia) | Não aceitamos imagens. No OCR dos escaneados (Fase 3, PR 4), cada página é desenhada com teto de 40 megapixels (abaixo de 150 dpi, `too_large`), até 20 páginas, uma por subprocesso com 1 GiB e 60 s de CPU (`ocr.py`) |

## V5.3 Guarda

| # | Nível | Resumo do requisito | Estado | Como atendemos / evidência |
|---|---|---|---|---|
| 5.3.1 | 1 | Arquivos enviados numa pasta pública não são executados no servidor | Atende | Nada é público: os buckets recusam acesso sem assinatura (`403`) e nenhum servidor executa o que está neles. Os documentos guardados ficam cifrados, e o navegador nunca chega ao bucket de documentos (sem CORS) (`test_a_url_de_envio_nao_serve_para_ler_nem_para_outra_chave`, `test_cors_libera_so_a_origem_da_web_e_so_o_put`) |
| 5.3.2 | 1 | Caminhos montados com dados internos, não com o nome do arquivo enviado | Atende | Chaves dos objetos só com ids (`<user_id>/<document_id>`); o nome enviado é só exibido, sem caminho, cifrado no banco (`test_as_chaves_usam_so_ids`, e2e "20 PDFs", que confere que a URL do PUT não leva o nome) |
| 5.3.3 | 3 | Processamento no servidor ignora caminhos vindos do usuário (zip slip) | N/A | Nenhuma descompactação nem extração de arquivos no servidor |

## V5.4 Entrega

| # | Nível | Resumo do requisito | Estado | Como atendemos / evidência |
|---|---|---|---|---|
| 5.4.1 | 2 | Validar ou ignorar o nome enviado e informar um nome no `Content-Disposition` | Atende | O nome é normalizado no registro (só o nome, NFC, 1 a 255 caracteres, sem controle) e a resposta de ver ou baixar sempre leva `Content-Disposition` com ele (`test_link_de_uso_unico_abre_o_pdf_decifrado`, e2e "ver, baixar e excluir", que confere o nome do arquivo baixado) |
| 5.4.2 | 2 | Nome do arquivo codificado (RFC 6266) para não injetar nada na resposta | Atende | `filename` em ASCII com aspas, barra invertida e ponto e vírgula trocados por `_`, e `filename*=UTF-8''` com codificação por cento (`test_nome_no_content_disposition_nao_injeta_nada`) |
| 5.4.3 | 2 | Arquivos de fontes não confiáveis passam por antivírus antes de serem servidos | Atende | ClamAV em todo arquivo antes de guardar; fora do ar, nada é guardado e a tarefa tenta de novo; só documentos `stored` têm link (`test_clamav.py` com EICAR real, `test_antivirus_fora_do_ar_deixa_para_depois_sem_guardar`, e2e "PDF com vírus (EICAR)") |

## Fora do capítulo, ligados ao tema

- **Isolamento entre pessoas:** RLS em `documents`, `processing_events` e `user_keys`; testes com duas pessoas em todas as rotas e no worker; e2e "uma pessoa não alcança os documentos da outra".
- **Cifra em repouso com chave por pessoa:** ADR 0007; arquivo trocado entre documentos ou entre pessoas não decifra (`test_keys.py`).
- **Integridade:** SHA-256 declarado assinado na URL (`400 BadDigest`) e conferido de novo pelo worker (`hash_mismatch`).
- **Leitura isolada:** subprocesso sem as variáveis do ambiente, com teto de memória, CPU, tempo e sem gravação em disco (`test_limites_do_subprocesso_valem_de_verdade`). Contêiner sem rede na Fase 7.

## Pendências registradas

| | O quê | Quando |
|---|---|---|
| A1 | Teto de tamanho descompactado dos fluxos do PDF e de pixels por página quando a extração e o OCR começarem (5.2.3 e 5.2.6, por analogia) | **Resolvida** na Fase 3 (PRs 3 e 4) |
| A2 | Leitura do PDF num contêiner sem rede e sem privilégios (`NetworkPolicy`), no lugar do subprocesso | Fase 7 |
| A3 | Armazenamento da nuvem escolhida (adaptador e mesmos testes do SeaweedFS) e KEK no Key Vault | Fase 7 |
