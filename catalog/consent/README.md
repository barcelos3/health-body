# catalog/consent

Textos de consentimento e de termos, versionados: `<tipo>/<versão>.md`. A versão vigente de cada tipo fica em `apps/api/src/health_body_api/consent.py`; o cadastro grava tipo, versão, data e `ip_hash`.

**Os textos atuais são RASCUNHOS técnicos, pendentes de revisão jurídica** (ver `docs/05-seguranca-e-privacidade.md`). Eles precisam da aprovação de quem responde juridicamente pelo projeto antes de qualquer lançamento público. Mudou um texto: crie um arquivo com versão nova e suba a versão em `consent.py`; quem aceitou a anterior é chamado a aceitar de novo.

| Tipo | Quando é pedido |
|---|---|
| `terms` | No cadastro (`2026-12-27` acrescentou a idade mínima de 18 anos) |
| `health_data` | No cadastro, em caixa própria e desmarcada (LGPD, art. 11, I) |
| `ai_processing` | No primeiro envio de PDF (Fase 2) |
| `ai_insights` | Ao ligar os insights, em Insights ou em Privacidade (Fase 4). Separado da leitura: outra finalidade e outro conteúdo (o resumo dos resultados) |
