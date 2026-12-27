#!/bin/sh
# Servidor S3 local (SeaweedFS) do Health Body. Só desenvolvimento e CI, só dados sintéticos.
# Uma única identidade, com a chave e o segredo do ambiente; sem identidade anônima (nada é público).
# Buckets, CORS e ciclo de vida são criados depois por apps/api/scripts/init_storage.py.
set -eu
: "${HB_S3_ACCESS_KEY:?defina HB_S3_ACCESS_KEY}"
: "${HB_S3_SECRET_KEY:?defina HB_S3_SECRET_KEY}"
umask 077
mkdir -p /etc/seaweedfs /data
cat > /etc/seaweedfs/s3.json <<JSON
{
  "identities": [
    {
      "name": "health-body",
      "credentials": [{ "accessKey": "${HB_S3_ACCESS_KEY}", "secretKey": "${HB_S3_SECRET_KEY}" }],
      "actions": ["Admin", "Read", "List", "Tagging", "Write"]
    }
  ]
}
JSON
exec weed server -dir=/data -ip=127.0.0.1 -ip.bind=0.0.0.0 -master.volumeSizeLimitMB=256 -volume.max=0 \
  -s3 -s3.port=8333 -s3.config=/etc/seaweedfs/s3.json -s3.allowedOrigins=""
