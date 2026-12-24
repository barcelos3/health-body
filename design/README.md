# design

O design system e as telas do Health Body ficam no **Penpot** (self-hosted, local), projeto **Health Body**, arquivo **Health Body - Design System e Telas**. O arquivo de design **não** é versionado aqui; este diretório guarda o que o código consome.

| Conteúdo | Descrição | Situação |
|---|---|---|
| `tokens/health-body.tokens.json` | Tokens exportados do Penpot (conjuntos `core`, `semantic-light`, `semantic-dark`) | Pronto |
| `tokens/tokens.css` | CSS variables `--hb-*`; tema claro em `:root`, escuro em `[data-theme="dark"]` e por `prefers-color-scheme` | Gerado |
| `tokens/tailwind.css` | `@theme inline` e variante `dark` para o Tailwind v4 | Gerado |
| `exports/` | Ícones e imagens exportados do Penpot (SVG) | Conforme as telas |

**Como usar no `apps/web`**

```css
@import "tailwindcss";
@import "../../design/tokens/tokens.css";
@import "../../design/tokens/tailwind.css";
```

Utilitários gerados: `bg-canvas`, `bg-surface`, `bg-subtle`, `text-fg`, `text-fg-secondary`, `text-fg-muted`, `text-fg-on-brand`, `border-line`, `border-line-strong`, `bg-brand`, `bg-brand-hover`, `bg-brand-subtle`, `ring-focus`, `bg-normal-bg`, `text-normal-fg` (e o mesmo para `attention`, `abnormal`, `critical`), `rounded-sm` a `rounded-2xl`, `text-xs` a `text-5xl`, `font-sans`, `h-touch`/`min-h-touch`. O tema escuro liga com `data-theme="dark"` no `<html>`.

**Atualizar os tokens**: altere no Penpot, exporte para `tokens/health-body.tokens.json` e rode `make tokens`. O CI (`design.yml`) roda `make tokens-check`, que falha se as saídas estiverem desatualizadas ou se algum par de texto e fundo ficar abaixo de 4,5:1 em qualquer tema.

**Regras**
- Tokens em camadas: primitiva → semântica → componente. Componentes usam só tokens.
- Contraste mínimo WCAG 2.2 AA; alvo de toque de 44 px; estados de foco, hover, desabilitado e erro em todo componente interativo.
- Telas de exemplo usam **somente dados fictícios**.
- Mudança de token ou componente atualiza o arquivo no Penpot e este diretório no mesmo PR.

Decisão e ferramenta: [ADR 0004](../docs/adr/0004-penpot-como-ferramenta-de-design.md).
