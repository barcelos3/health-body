# ADR 0001 · Stack e arquitetura de referência

- **Status:** aceita em 2026-12-24 (proposta em 2026-12-22)
- **Contexto:** o app guarda dados de saúde, processa PDFs com IA e precisa de bom desempenho e segurança. O processamento de PDF e IA é dominado por bibliotecas Python.
- **Decisão:** frontend **Next.js + TypeScript**; backend **FastAPI (Python 3.12)**; jobs **Celery + Redis**; banco **PostgreSQL 16 com RLS**; arquivos em **armazenamento S3-compatível**; infraestrutura em contêineres com **Terraform, Kubernetes e Argo CD**; observabilidade com **OpenTelemetry e Datadog**; CI no **GitHub Actions** com varreduras de segurança.
- **Alternativas:** NestJS (separaria API e IA em linguagens diferentes), MongoDB (sem RLS e com menos garantias), processamento síncrono na API (latência e risco de indisponibilidade).
- **Consequências:** boa aderência a IA e PDF; API leve com upload direto; necessidade de operar fila e worker; versões exatas serão fixadas na Fase 0 após consulta às documentações oficiais.
