"""Armazenamento de objetos pela API S3 (SeaweedFS no desenvolvimento; a nuvem entra na Fase 7).

Só a API S3 padrão: trocar o servidor não muda este código. O boto3 é síncrono, então cada chamada de rede roda em
thread. Nenhum nome de arquivo vai para a chave do objeto: as chaves usam só ids (`<user_id>/<document_id>`).
"""

import asyncio
import base64
from dataclasses import dataclass
from typing import TYPE_CHECKING

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from health_body_api.config import Settings

if TYPE_CHECKING:
    from mypy_boto3_s3.client import S3Client
    from mypy_boto3_s3.type_defs import ObjectIdentifierTypeDef

PDF_CONTENT_TYPE = "application/pdf"


class StorageNotConfiguredError(RuntimeError):
    pass


@dataclass(frozen=True)
class PresignedUpload:
    """URL e cabeçalhos que o navegador precisa mandar iguais: eles fazem parte da assinatura."""

    url: str
    headers: dict[str, str]
    expires_in: int


def _client(settings: Settings, endpoint: str) -> "S3Client":
    if settings.s3_access_key is None or settings.s3_secret_key is None:
        raise StorageNotConfiguredError("HB_S3_ACCESS_KEY e HB_S3_SECRET_KEY são obrigatórios")
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=settings.s3_region,
        aws_access_key_id=settings.s3_access_key.get_secret_value(),
        aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            # Sem somas de verificação automáticas: a do envio é a SHA-256 declarada, assinada na URL.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            retries={"max_attempts": 3, "mode": "standard"},
            connect_timeout=3,
            read_timeout=30,
        ),
    )


class ObjectStore:
    def __init__(self, settings: Settings) -> None:
        if not settings.s3_endpoint_url:
            raise StorageNotConfiguredError("HB_S3_ENDPOINT_URL é obrigatório")
        self.settings = settings
        self.quarantine = settings.s3_quarantine_bucket
        self.documents = settings.s3_documents_bucket
        self.exports = settings.s3_exports_bucket
        self._s3 = _client(settings, settings.s3_endpoint_url)
        # A assinatura inclui o host: a URL do navegador é assinada com o endereço que ele usa.
        self._signer = _client(settings, settings.s3_public_url or settings.s3_endpoint_url)

    def presign_upload(self, key: str, *, size: int, sha256: bytes) -> PresignedUpload:
        """PUT na quarentena que só aceita este tamanho, este tipo e este SHA-256, por poucos minutos."""
        checksum = base64.b64encode(sha256).decode()
        ttl = self.settings.upload_url_ttl_seconds
        url = self._signer.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": self.quarantine,
                "Key": key,
                "ContentType": PDF_CONTENT_TYPE,
                "ContentLength": size,
                "ChecksumSHA256": checksum,
            },
            ExpiresIn=ttl,
            HttpMethod="PUT",
        )
        return PresignedUpload(
            url=url,
            headers={"Content-Type": PDF_CONTENT_TYPE, "x-amz-checksum-sha256": checksum},
            expires_in=ttl,
        )

    async def size_of(self, bucket: str, key: str) -> int | None:
        """Tamanho do objeto, ou None se não existe."""

        def head() -> int | None:
            try:
                return int(self._s3.head_object(Bucket=bucket, Key=key)["ContentLength"])
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                    return None
                raise

        return await asyncio.to_thread(head)

    async def read(self, bucket: str, key: str, *, max_bytes: int) -> bytes:
        """Lê o objeto inteiro, recusando o que passar de `max_bytes` (o tamanho declarado não é confiável)."""

        def get() -> bytes:
            body = self._s3.get_object(Bucket=bucket, Key=key)["Body"]
            try:
                data = body.read(max_bytes + 1)
            finally:
                body.close()
            if len(data) > max_bytes:
                raise ValueError("objeto maior que o limite")
            return data

        return await asyncio.to_thread(get)

    async def write(self, bucket: str, key: str, data: bytes) -> None:
        await asyncio.to_thread(
            self._s3.put_object, Bucket=bucket, Key=key, Body=data, ContentType="application/octet-stream"
        )

    async def delete_prefix(self, bucket: str, prefix: str) -> int:
        """Apaga todos os objetos que começam com `prefix` (a pasta de uma pessoa: `<user_id>/`). Devolve quantos."""
        if not prefix.endswith("/") or len(prefix) < 2:
            raise ValueError("prefixo precisa ser uma pasta, como '<user_id>/'")

        def run() -> int:
            removed = 0
            paginator = self._s3.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
                keys: list[ObjectIdentifierTypeDef] = [{"Key": o["Key"]} for o in page.get("Contents", [])]
                if keys:
                    self._s3.delete_objects(Bucket=bucket, Delete={"Objects": keys, "Quiet": True})
                    removed += len(keys)
            return removed

        return await asyncio.to_thread(run)

    async def delete(self, bucket: str, key: str) -> None:
        """Apaga o objeto. Apagar o que não existe não é erro."""
        await asyncio.to_thread(self._s3.delete_object, Bucket=bucket, Key=key)


def quarantine_key(user_id: object, document_id: object) -> str:
    return f"{user_id}/{document_id}"


def document_key(user_id: object, document_id: object) -> str:
    return f"{user_id}/{document_id}"


def export_key(user_id: object, export_id: object) -> str:
    return f"{user_id}/{export_id}.zip"
