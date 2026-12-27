# ADR 0007 · Cifra dos PDFs na aplicação, com chave por pessoa, depois do antivírus

- **Status:** aceita em 2026-12-27 (decisão D2 do [plano da Fase 2](../plans/fase-2-armazenamento-e-envio-de-pdfs.md)). Atualiza a [ADR 0003](0003-armazenamento-e-criptografia.md) no "como" da chave por pessoa; o resto da ADR 0003 continua valendo.
- **Contexto:** a ADR 0003 pedia criptografia em repouso com chave por pessoa via KMS do provedor (SSE-KMS). Na prática isso depende do provedor e não tem equivalente local: na AWS, uma chave KMS por pessoa tem custo mensal por chave; o Azure limita os *encryption scopes* por conta; o KES do MinIO foi descontinuado junto com o MinIO. O envio precisa continuar direto do navegador ao armazenamento e o arquivo precisa passar pelo antivírus antes de ser guardado.
- **Decisão:**
  - O navegador envia o PDF para a **quarentena** por URL pré-assinada (tipo, tamanho e SHA-256 amarrados na assinatura). Nada da quarentena fica mais de 1 dia (regra de ciclo de vida).
  - O worker valida e passa no antivírus. Aprovado, cifra com **AES-256-GCM** usando a chave de dados da pessoa (DEK, 32 bytes) e o id do documento como dado associado, grava no bucket de documentos e apaga a quarentena.
  - A DEK fica em `user_keys`, **embrulhada** pela chave mestra (KEK) com o id da pessoa como dado associado e a versão da KEK. A KEK vem de `HB_STORAGE_KEK` agora e do Key Vault na Fase 7; é diferente da chave das colunas (`HB_DATA_ENCRYPTION_KEY`).
  - Trocar a KEK reembrulha as DEKs sem tocar nos arquivos (`apps/api/scripts/rotate_storage_kek.py`).
  - Ver e baixar passam pela API, que decifra em memória. A página pede um link de uso único (60 s), porque o token de acesso fica só na memória e uma aba nova não teria como mandá-lo. O PDF sai com `nosniff`, `no-store` e CSP `default-src 'none'`; sem `sandbox`, que faz o visualizador de PDF do Chrome recusar o arquivo (`ERR_BLOCKED_BY_CLIENT`).
  - Excluir a conta (Fase 6) apaga a linha de `user_keys`: todos os arquivos da pessoa ficam ilegíveis mesmo em backups (*crypto-shredding*).
- **Alternativas:**
  - SSE-KMS com uma chave por pessoa no provedor: preso ao provedor, sem versão local e com custo ou limite por chave. Recusada.
  - Cifrar no navegador antes do envio: o antivírus e a validação não conseguiriam ler o arquivo. Recusada.
  - SSE-C (chave enviada a cada requisição): com URL pré-assinada, o navegador teria de receber a chave. Recusada.
- **Consequências:**
  - Funciona igual no computador e em qualquer nuvem; a exclusão vira apagar uma linha.
  - A leitura passa pela API (o envio não), o que custa banda da API; os arquivos são pequenos (até 20 MB) e lidos raramente.
  - A API e o worker precisam da KEK: ela nunca vai para log e, na Fase 7, só existe no cofre.
  - Na quarentena o arquivo fica por pouco tempo sem a chave da pessoa, só com a criptografia do servidor de armazenamento.
