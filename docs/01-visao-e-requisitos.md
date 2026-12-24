# 01 · Visão e Requisitos

## Visão

**Health Body** é um aplicativo para acompanhar a saúde a partir dos exames laboratoriais da própria pessoa. O usuário se cadastra, envia PDFs de exames e recebe um acompanhamento inteligente: valores extraídos e organizados por data, status de cada resultado, tendências ao longo do tempo, uma pontuação de saúde por categoria e insights em linguagem simples, tudo em um dashboard.

**Princípios**
1. **Privacidade primeiro.** Dado de saúde é dado pessoal sensível. Cada usuário só enxerga os próprios dados, tudo é criptografado e o usuário pode exportar ou apagar tudo.
2. **A IA explica, a regra decide.** Status e pontuação saem de regras determinísticas e auditáveis. O modelo de linguagem extrai texto e redige insights, mas não define o resultado clínico.
3. **Informativo, não diagnóstico.** O app não diagnostica, não prescreve e sempre orienta conversar com um profissional de saúde.
4. **Desempenho percebido.** O envio de PDFs é direto ao armazenamento e o processamento é assíncrono, com o progresso visível em tempo real.

## Personas

| Persona | Necessidade | Como o app ajuda |
|---|---|---|
| **Paciente recorrente** (check-up anual, doença crônica) | Ver a evolução de colesterol, glicose, TSH etc. ao longo dos anos | Linha do tempo por exame, tendência e alertas de variação |
| **Pessoa que quer prevenir** | Entender o que o laudo significa | Insights em linguagem simples e perguntas para levar ao médico |
| **Cuidador** (fase futura) | Acompanhar exames de um familiar | Perfis dependentes com consentimento |

## Escopo

### MVP (versão 1)
| ID | Requisito funcional |
|---|---|
| RF-01 | Cadastro com e-mail e senha, verificação de e-mail e aceite de termos e consentimento específico para dados de saúde |
| RF-02 | Login seguro com MFA opcional (TOTP), recuperação de senha e encerramento de sessões |
| RF-03 | Perfil de saúde: data de nascimento, sexo biológico, altura e peso (usados para faixas de referência) |
| RF-04 | Espaço de armazenamento privado por usuário, com envio de **vários PDFs** de uma vez, lista, visualização, download e exclusão |
| RF-05 | Validação do arquivo (tipo, tamanho, antivírus) e acompanhamento do processamento em tempo real |
| RF-06 | Extração dos resultados: analito, valor, unidade, faixa de referência, data de coleta e laboratório |
| RF-07 | Revisão assistida: o usuário confirma ou corrige valores com baixa confiança |
| RF-08 | Status por resultado (normal, atenção, alterado, crítico) com base na faixa de referência |
| RF-09 | Análise temporal: tendência por analito considerando as **datas** de coleta |
| RF-10 | **Pontuação de saúde** por categoria e geral, com explicação de como foi calculada |
| RF-11 | **Insights da IA** por exame e geral, sempre ligados às evidências (resultados citados) |
| RF-12 | Dashboard: resumo, linha do tempo, gráficos por analito, categorias e alertas |
| RF-13 | Exportar os dados (JSON e PDF do relatório) e excluir a conta com todos os dados |
| RF-14 | Trilha de auditoria visível ao usuário (acessos e downloads dos próprios dados) |
| RF-15 | **Laboratório de origem** visível em documentos, resultados e histórico; gráficos marcam a troca de laboratório e cada ponto usa a faixa de referência do próprio laudo |

### Fora do MVP (roadmap)
- Aplicativo móvel nativo e notificações push; integração com wearables e Apple Saúde/Google Fit.
- Perfis de dependentes, compartilhamento com médico por link temporário, exportação FHIR.
- Exames de imagem e laudos descritivos; comparação com população de referência.

## Requisitos não funcionais

| ID | Requisito | Meta |
|---|---|---|
| RNF-01 | Latência da API (sem IA) | p95 < 300 ms |
| RNF-02 | Dashboard | LCP < 2,5 s em 4G; resposta de dados < 500 ms com cache |
| RNF-03 | Processamento de um PDF de até 5 páginas | p90 < 90 s da confirmação do envio ao resultado |
| RNF-04 | Precisão da extração (campos numéricos) | ≥ 98% no conjunto de teste sintético; baixa confiança sempre vai à revisão |
| RNF-05 | Disponibilidade (MVP) | 99,5% mensal |
| RNF-06 | Segurança | Aderência ao OWASP ASVS nível 2; sem dados de saúde em logs |
| RNF-07 | Privacidade | LGPD: consentimento específico, direitos do titular, minimização para a IA |
| RNF-08 | Acessibilidade | WCAG 2.2 AA; gráficos com alternativa textual |
| RNF-09 | Observabilidade | Traces, métricas e logs estruturados sem dados pessoais; alertas de SLO |
| RNF-10 | Idioma | Português do Brasil (i18n preparado) |

## Riscos de produto e regulatório

| Risco | Mitigação |
|---|---|
| O app ser considerado *software como dispositivo médico* (SaMD) | Posicionar como informativo e educacional, sem diagnóstico nem conduta; validar o enquadramento com assessoria regulatória (ANVISA, RDC 657/2022) antes de qualquer lançamento público |
| Insight clínico incorreto ou alarmista | Status por regra, insights com evidência obrigatória, linguagem controlada, regras de "procure atendimento" para valores críticos e revisão por profissional de saúde |
| Extração errada de valor | Confiança por campo, validações de plausibilidade e revisão assistida |
| Vazamento de dados de saúde | Ver [05 · Segurança e Privacidade](05-seguranca-e-privacidade.md) |
| Custo de IA | Cache por hash do documento, modelo menor na extração, limites por usuário |
