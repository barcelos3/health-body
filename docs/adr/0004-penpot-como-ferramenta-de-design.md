# ADR 0004 · Penpot como ferramenta de design

- **Status:** aceita em 2026-12-24 (proposta em 2026-12-24)
- **Contexto:** o projeto precisa de design system e telas antes e durante o desenvolvimento, com tokens que o código consuma e com a possibilidade de o agente de IA ajudar a construir e auditar o design.
- **Decisão:** usar o **Penpot** (open source) em modo *self-hosted* local, conectado ao Kiro pelo servidor **MCP** do próprio Penpot. Design system com tokens em camadas, componentes com estados e exportação de tokens para CSS variables e Tailwind em `design/`.
- **Alternativas:** Figma (SaaS; o fluxo atual não tem edição por agente), mockups em HTML (sem componentes nem tokens reutilizáveis), ferramenta só de prototipagem.
- **Consequências:** dados de design sob controle do projeto e integração direta com o agente; é preciso manter a instância (backup e atualização em passos pequenos) e a aba do Penpot ativa durante sessões MCP. Instalação e operação documentadas no vault.
