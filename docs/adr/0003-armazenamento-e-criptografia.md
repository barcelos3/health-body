# ADR 0003 · Armazenamento de PDFs e criptografia por usuário

- **Status:** aceita em 2026-12-24 (proposta em 2026-12-22). A chave por usuário passou a ser feita na aplicação, depois do antivírus: ver a [ADR 0007](0007-cifra-dos-documentos-na-aplicacao.md)
- **Contexto:** cada usuário guarda vários PDFs sensíveis; é preciso desempenho no envio, isolamento entre usuários e direito de exclusão efetivo (LGPD).
- **Decisão:** bucket privado com prefixo por usuário; envio e leitura por **URL pré-assinada de curta duração**; criptografia em repouso com **chave por usuário (envelope encryption via KMS)**; versionamento e ciclo de vida; exclusão da conta faz *crypto-shredding* além de apagar objetos. Metadados no PostgreSQL com **RLS**; colunas sensíveis criptografadas.
- **Alternativas:** guardar PDFs no banco (peso e backup), uma chave única da aplicação (sem isolamento nem exclusão criptográfica), proxy do upload pela API (gargalo).
- **Consequências:** upload escalável e isolamento forte; complexidade de gestão de chaves; é preciso testar rotação de chaves e restauração.
