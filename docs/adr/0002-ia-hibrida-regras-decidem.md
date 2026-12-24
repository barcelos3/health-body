# ADR 0002 · IA híbrida: o modelo extrai e explica, as regras decidem

- **Status:** aceita em 2026-12-24 (proposta em 2026-12-22)
- **Contexto:** resultados de saúde exigem previsibilidade, auditoria e proteção contra alucinação. O app não deve diagnosticar.
- **Decisão:** status por resultado, tendência e pontuação são calculados por **regras determinísticas e versionadas**. O LLM é usado para (a) extrair dados do laudo em JSON Schema e (b) redigir insights a partir do resumo estruturado e **sem identificação**. Todo insight deve citar evidências existentes; números e datas são conferidos em código; termos de diagnóstico e prescrição são bloqueados; valores críticos geram aviso fixo por regra.
- **Alternativas:** deixar o LLM pontuar (não auditável), usar só regras (insights pobres), enviar o PDF inteiro ao provedor (expõe identificação).
- **Consequências:** resultado reproduzível e testável; custo menor de IA; exige catálogo de analitos e revisão clínica dos limiares; insights são limitados ao que as evidências suportam.
