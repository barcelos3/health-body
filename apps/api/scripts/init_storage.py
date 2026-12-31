"""Prepara o armazenamento local e do CI: buckets, CORS da quarentena e ciclo de vida. Pode rodar várias vezes.

- Quarentena: recebe o PUT do navegador (CORS só da origem da web e das de `HB_STORAGE_EXTRA_ORIGINS`, separadas por
  vírgula, como a porta dos testes e2e; só PUT; só os cabeçalhos assinados) e apaga
  qualquer objeto com mais de `HB_QUARANTINE_EXPIRE_DAYS` dias.
- Documentos: sem CORS; só a API e o worker leem e gravam.
- Exportações (Fase 6): sem CORS; o worker grava o ZIP cifrado, a API entrega; apaga qualquer objeto com mais de um
  dia (a exportação vale 24 horas; a varredura do worker apaga antes).

Uso: `uv run python scripts/init_storage.py` (lê a configuração HB_* do ambiente).
"""

import os
import sys
import time
from urllib.parse import urlsplit

from botocore.exceptions import ClientError

from health_body_api.config import Settings
from health_body_api.storage import ObjectStore


def web_origin(settings: Settings) -> str:
    parts = urlsplit(settings.web_base_url)
    return f"{parts.scheme}://{parts.netloc}"


def allowed_origins(settings: Settings) -> list[str]:
    extra = [o.strip().rstrip("/") for o in os.environ.get("HB_STORAGE_EXTRA_ORIGINS", "").split(",") if o.strip()]
    for origin in extra:
        parts = urlsplit(origin)
        if parts.scheme not in ("http", "https") or not parts.netloc or parts.path:
            raise SystemExit(f"origem inválida em HB_STORAGE_EXTRA_ORIGINS: {origin}")
    return list(dict.fromkeys([web_origin(settings), *extra]))


def wait_until_writable(store: ObjectStore, timeout: float = 120) -> None:
    """Depois de subir, o SeaweedFS responde ao /healthz antes de aceitar gravações: espera uma gravação de verdade."""
    s3 = store._s3
    deadline = time.monotonic() + timeout
    while True:
        try:
            s3.put_object(Bucket=store.documents, Key="_prontidao", Body=b"ok")
            s3.delete_object(Bucket=store.documents, Key="_prontidao")
            return
        except Exception:
            if time.monotonic() > deadline:
                raise
            time.sleep(2)


def main() -> int:
    settings = Settings()
    store = ObjectStore(settings)
    s3 = store._s3
    for bucket in (store.quarantine, store.documents, store.exports):
        try:
            s3.create_bucket(Bucket=bucket)
            print(f"bucket {bucket} criado")
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
                raise
            print(f"bucket {bucket} já existia")
    s3.put_bucket_cors(
        Bucket=store.quarantine,
        CORSConfiguration={
            "CORSRules": [
                {
                    "ID": "envio-pelo-navegador",
                    "AllowedOrigins": allowed_origins(settings),
                    "AllowedMethods": ["PUT"],
                    "AllowedHeaders": ["content-type", "x-amz-checksum-sha256"],
                    "MaxAgeSeconds": 600,
                }
            ]
        },
    )
    s3.put_bucket_lifecycle_configuration(
        Bucket=store.quarantine,
        LifecycleConfiguration={
            "Rules": [
                {
                    "ID": "quarentena-curta",
                    "Status": "Enabled",
                    "Filter": {"Prefix": ""},
                    "Expiration": {"Days": settings.quarantine_expire_days},
                }
            ]
        },
    )
    s3.put_bucket_lifecycle_configuration(
        Bucket=store.exports,
        LifecycleConfiguration={
            "Rules": [
                {"ID": "exportacao-curta", "Status": "Enabled", "Filter": {"Prefix": ""}, "Expiration": {"Days": 1}}
            ]
        },
    )
    wait_until_writable(store)
    origins = ", ".join(allowed_origins(settings))
    print(f"CORS da quarentena: {origins}; expiração: {settings.quarantine_expire_days} dia(s); pronto")
    return 0


if __name__ == "__main__":
    sys.exit(main())
