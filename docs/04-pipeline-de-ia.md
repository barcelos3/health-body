# 04 · Pipeline de IA

**Regra de ouro:** o modelo de linguagem **extrai e explica**; as **regras determinísticas decidem** status e pontuação. Isso torna o resultado auditável, testável e menos sujeito a alucinação.

## Etapas

| # | Etapa | O que faz | Falha → |
|---|---|---|---|
| 1 | **Validação** | SHA-256 e tamanho iguais aos declarados; o arquivo começa com `%PDF-`; tamanho (≤ 20 MB) e páginas (≤ 100, decisão D3 da Fase 2); sem senha; sem conteúdo ativo (JavaScript, `Launch`, anexos, XFA). Feita com o `pypdf` num subprocesso sem as variáveis do ambiente e com teto de memória, CPU e tempo (decisão D7) | `rejected` |
| 2 | **Antivírus** | ClamAV (`clamd`, protocolo INSTREAM) no arquivo baixado da quarentena. Fora do ar, a tarefa tenta de novo; nada é guardado sem verificação. Aprovado, o PDF é cifrado com a chave da pessoa e guardado ([ADR 0007](adr/0007-cifra-dos-documentos-na-aplicacao.md)) | `rejected` |
| 3 | **Extração de texto** | O pdfplumber lê a camada de texto e as tabelas num subprocesso isolado; página sem texto vai para o **OCR** (pypdfium2 desenha a página, Tesseract `por` lê) com a confiança de cada palavra ([plano da Fase 3](plans/fase-3-extracao-dos-exames.md)) | `failed` com motivo |
| 4 | **Remoção de identificação** | Antes de qualquer envio ao LLM, só por regras (decisão D5 da Fase 3): só a região de resultados passa (do cabeçalho, só o laboratório e as datas); segmentos com rótulo de identificação saem inteiros; CPF, CNS, RG, telefone, e-mail, CEP, endereço, registro profissional, nome depois de "Dr(a)." e números longos viram marcadores; nome, e-mail e data de nascimento da conta são mascarados em qualquer lugar. Teste com identidades sintéticas em todos os laudos, com e sem OCR | bloqueia o envio |
| 5 | **Extração estruturada** | LLM com saída em **JSON Schema** devolve: laboratório, data de coleta, lista de resultados (nome original, valor, unidade, faixa de referência do laudo, marcador do laboratório) e a página de origem | nova tentativa com modelo maior; senão `needs_review` |
| 6 | **Normalização** | Casa o nome com o catálogo (`analyte_synonyms`, LOINC), converte unidades, completa a faixa pela tabela do catálogo (sexo e idade) quando o laudo não traz | resultado sem correspondência vai para revisão |
| 7 | **Validação de plausibilidade** | Valor dentro do intervalo plausível do analito, unidade coerente, data de coleta não futura, soma de percentuais do hemograma etc. | `needs_review` |
| 8 | **Status por regra** | Calcula o status de cada resultado (ver abaixo) | — |
| 9 | **Tendência** | Para cada analito com 2 ou mais datas: variação absoluta e percentual, inclinação robusta (Theil–Sen) por tempo, direção "melhorando", "estável" ou "piorando" em relação à faixa | — |
| 10 | **Pontuação** | Score por categoria e geral (ver abaixo) | — |
| 11 | **Insights** | LLM recebe só o resumo estruturado e sem identificação (resultados, status, tendências) e devolve insights em JSON; um validador confere as regras de segurança | descarta o insight inválido |
| 12 | **Publicação** | Grava no banco, invalida o cache e avisa o navegador | — |

Cada etapa é idempotente e registrada em `processing_events`. O mesmo PDF nunca é processado duas vezes.

## Status por resultado

Seja `x` o valor, `[L, H]` a faixa de referência e `W = H − L`.

| Status | Regra |
|---|---|
| `critical` | `x` fora dos limites críticos do catálogo (ex.: potássio, glicose muito baixa/alta) |
| `abnormal` | `x` fora da faixa por mais de 10% de `W` |
| `attention` | `x` fora da faixa por até 10% de `W`, ou dentro da faixa e a menos de 10% de `W` de um limite com tendência de piora |
| `normal` | dentro da faixa |

Os limiares ficam em configuração versionada e passam por **revisão de profissional de saúde** antes de qualquer lançamento.

## Pontuação de saúde (0 a 100)

1. **Nota por resultado `s`:** 100 dentro da faixa; cai linearmente até 70 na fronteira da faixa; entre 70 e 40 até 25% de `W` fora; abaixo de 40 além disso; 0 a 20 se crítico.
2. **Peso por tempo:** exames recentes valem mais, `w_t = exp(−Δdias / 180)`.
3. **Nota da categoria:** média ponderada das notas dos analitos da categoria (pesos de relevância clínica por analito) com o peso por tempo; ajuste de ±10 pela tendência.
4. **Nota geral:** média ponderada das categorias com cobertura mínima; a tela mostra a **cobertura** ("baseada em 6 de 9 categorias") para não passar falsa precisão.
5. **Explicabilidade:** cada nota abre a lista dos resultados que mais pesaram.

Todos os parâmetros são configuráveis e a fórmula é pública na documentação.

## Insights

Contrato de saída do modelo:

```json
{
  "insights": [
    {
      "scope": "analyte|exam|overall",
      "severity": "info|attention|important",
      "title": "texto curto",
      "body": "explicação em linguagem simples",
      "evidence_observation_ids": ["uuid", "..."],
      "questions_for_doctor": ["..."]
    }
  ]
}
```

**Guardrails (validados em código):**
- Todo insight precisa citar ao menos uma `evidence_observation_id` existente do mesmo usuário.
- Números e datas citados no texto são conferidos com as observações; divergência descarta o insight.
- Proibido: diagnóstico, nome de doença como conclusão, prescrição, dose, "pare de tomar". Lista de termos e verificação por classificador.
- Resultados `critical` sempre geram o aviso fixo "procure atendimento médico", escrito por regra, não pelo modelo.
- Rodapé permanente: "Informação educativa. Não substitui avaliação médica."
- Prompt versionado (`prompt_version`), modelo e hash da entrada gravados em `analysis_runs`.

## Privacidade na IA

- Só o resumo **sem identificação** vai ao provedor; nada de nome, CPF ou arquivo original.
- Contrato com o provedor sem retenção e sem treino com os dados, região no Brasil (ou UE se indisponível) e DPA assinado.
- O usuário pode revogar o consentimento de IA: o app continua mostrando valores e status por regra, sem insights.

## Avaliação e qualidade

| O que | Como |
|---|---|
| Extração | Conjunto de PDFs **sintéticos** de vários laboratórios e formatos (com e sem camada de texto), com gabarito; métrica F1 por campo, meta ≥ 98% nos numéricos. Medido em [`docs/evaluations/`](evaluations/README.md): 100% nos laudos com texto; 74,2% nos escaneados (OCR), que vão todos para a revisão |
| Normalização | Teste unitário do catálogo (sinônimos, unidades, conversões) |
| Status e score | Testes baseados em propriedades e casos de borda; revisão clínica por amostra |
| Insights | Conjunto dourado com verificação automática dos guardrails e revisão humana por amostra a cada mudança de prompt ou modelo |
| Regressão | Executa na CI; mudança de modelo ou prompt exige passar pelo conjunto dourado |
