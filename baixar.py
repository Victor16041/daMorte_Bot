import os
import tempfile

import boto3
from dotenv import load_dotenv

load_dotenv()

pasta = os.path.join(tempfile.gettempdir(), "musicas")
os.makedirs(pasta, exist_ok=True)

s3 = boto3.client(
    "s3",
    endpoint_url=os.getenv("BUCKET_ENDPOINT"),
    aws_access_key_id=os.getenv("BUCKET_ACCESS_KEY_ID"),
    aws_secret_access_key=os.getenv("BUCKET_SECRET_ACCESS_KEY"),
    region_name=os.getenv("BUCKET_REGION"),
)
bucket = os.getenv("BUCKET")

for pagina in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket):
    for obj in pagina.get("Contents", []):
        chave = obj["Key"]
        if not chave.endswith("/"):
            s3.download_file(bucket, chave, os.path.join(pasta, os.path.basename(chave)))

print("[S3] Músicas prontas, iniciando o bot")