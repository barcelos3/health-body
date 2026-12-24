# Política de segurança

O Health Body trata **dados de saúde**, então a segurança é requisito central. Veja o modelo de ameaças e os controles em [docs/05-seguranca-e-privacidade.md](docs/05-seguranca-e-privacidade.md).

## Como reportar uma vulnerabilidade

Use **Security → Report a vulnerability** neste repositório (relato privado do GitHub). Não abra issue pública nem inclua dados pessoais ou de saúde no relato.

Compromisso: confirmar o recebimento em até 5 dias úteis e informar o plano de correção após a triagem.

## Regras do repositório

- Este repositório é **público**. Nunca versionar segredos, `.env`, chaves, dumps de banco nem exames reais.
- Testes usam apenas PDFs **sintéticos** (`tests/fixtures/pdfs`).
- A CI roda varredura de segredos (gitleaks) a cada push e PR.
