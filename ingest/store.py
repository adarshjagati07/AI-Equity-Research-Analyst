"""The original PDFs in S3-compatible storage: MinIO locally, R2 in the cloud."""

import hashlib
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

from app.core.config import Settings


def key(content_hash: str) -> str:
    return f"filings/{content_hash}.pdf"


class Store:
    def __init__(self, settings: Settings) -> None:
        names = ("s3_endpoint_url", "s3_access_key", "s3_secret_key", "s3_bucket")
        if missing := [name.upper() for name in names if not getattr(settings, name)]:
            raise RuntimeError(f"{', '.join(missing)} not set; see .env.example")
        self.bucket = settings.s3_bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key.get_secret_value(),
            aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
            region_name="auto",  # R2 expects this; MinIO ignores it
        )

    def create_bucket(self) -> None:
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except ClientError as error:
            if error.response["Error"]["Code"] != "404":
                raise
            self.client.create_bucket(Bucket=self.bucket)

    def put(self, path: Path, content_hash: str) -> None:
        """Upload once. The name is the hash, so an existing object is the same file."""
        try:
            self.client.head_object(Bucket=self.bucket, Key=key(content_hash))
        except ClientError as error:
            if error.response["Error"]["Code"] != "404":
                raise
            self.client.upload_file(str(path), self.bucket, key(content_hash))

    def get(self, content_hash: str) -> bytes:
        data = self.client.get_object(Bucket=self.bucket, Key=key(content_hash))["Body"].read()
        if hashlib.sha256(data).hexdigest() != content_hash:
            raise ValueError(f"{key(content_hash)} does not match its hash")
        return data
