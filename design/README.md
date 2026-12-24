# design

O design system e as telas do Health Body ficam no **Penpot** (self-hosted, local), projeto **Health Body**, arquivo **Health Body - Design System e Telas**. O arquivo de design **não** é versionado aqui; este diretório guarda o que o código consome.

| Conteúdo | Descrição | Situação |
|---|---|---|
| `tokens/` | Tokens exportados (JSON) e as saídas em CSS variables e Tailwind | Fase 0 (tarefa 0.10) |
| `exports/` | Ícones e imagens exportados do Penpot (SVG) | Conforme as telas |

**Regras**
- Tokens em camadas: primitiva → semântica → componente. Componentes usam só tokens.
- Contraste mínimo WCAG 2.2 AA; alvo de toque de 44 px; estados de foco, hover, desabilitado e erro em todo componente interativo.
- Telas de exemplo usam **somente dados fictícios**.
- Mudança de token ou componente atualiza o arquivo no Penpot e este diretório no mesmo PR.

Decisão e ferramenta: [ADR 0004](../docs/adr/0004-penpot-como-ferramenta-de-design.md).
