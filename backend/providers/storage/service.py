from abc import ABC, abstractmethod
from pathlib import Path

import boto3
from botocore.client import Config as BotoConfig

from backend.core.config import get_settings
from backend.core.exceptions import NotFoundError, ValidationError


class StorageProvider(ABC):
    """Abstract blob storage provider for raw and processed document artifacts."""

    @abstractmethod
    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        """Persist raw bytes under key and return canonical storage key."""

    @abstractmethod
    def get_bytes(self, key: str) -> bytes:
        """Retrieve raw bytes for key."""

    @abstractmethod
    def delete_object(self, key: str) -> None:
        """Delete an object by key."""

    @abstractmethod
    def create_presigned_upload_url(
        self, key: str, content_type: str = "application/octet-stream", expires_in: int = 900
    ) -> dict[str, str]:
        """Generate presigned upload URL and metadata."""

    @abstractmethod
    def create_presigned_download_url(self, key: str, expires_in: int = 900) -> str:
        """Generate presigned download URL."""


class LocalStorageProvider(StorageProvider):
    """Filesystem-backed storage provider for local dev and self-hosted single-node setups."""

    def __init__(self, root_dir: str) -> None:
        self.root = Path(root_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _resolve_safe(self, key: str) -> Path:
        clean_key = key.lstrip("/").replace("\\", "/")
        if ".." in clean_key.split("/"):
            raise ValidationError("Invalid storage key path")
        target = (self.root / clean_key).resolve()
        if not str(target).startswith(str(self.root)):
            raise ValidationError("Storage path escapes root directory")
        return target

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        path = self._resolve_safe(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return key

    def get_bytes(self, key: str) -> bytes:
        path = self._resolve_safe(key)
        if not path.exists():
            raise NotFoundError(f"Stored object not found: {key}")
        return path.read_bytes()

    def delete_object(self, key: str) -> None:
        path = self._resolve_safe(key)
        if path.exists():
            path.unlink()

    def create_presigned_upload_url(
        self, key: str, content_type: str = "application/octet-stream", expires_in: int = 900
    ) -> dict[str, str]:
        settings = get_settings()
        return {
            "method": "PUT",
            "url": f"{settings.api_base_url}/v1/documents/local-upload/{key}",
            "storage_key": key,
            "content_type": content_type,
        }

    def create_presigned_download_url(self, key: str, expires_in: int = 900) -> str:
        settings = get_settings()
        return f"{settings.api_base_url}/v1/documents/local-download/{key}"


class S3StorageProvider(StorageProvider):
    """AWS S3 / S3-compatible object storage provider with presigned URLs."""

    def __init__(
        self,
        *,
        bucket_name: str,
        region: str,
        endpoint_url: str | None = None,
        aws_access_key_id: str | None = None,
        aws_secret_access_key: str | None = None,
    ) -> None:
        self.bucket = bucket_name
        self.client = boto3.client(
            "s3",
            region_name=region,
            endpoint_url=endpoint_url or None,
            aws_access_key_id=aws_access_key_id or None,
            aws_secret_access_key=aws_secret_access_key or None,
            config=BotoConfig(signature_version="s3v4"),
        )

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )
        return key

    def get_bytes(self, key: str) -> bytes:
        resp = self.client.get_object(Bucket=self.bucket, Key=key)
        return resp["Body"].read()

    def delete_object(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def create_presigned_upload_url(
        self, key: str, content_type: str = "application/octet-stream", expires_in: int = 900
    ) -> dict[str, str]:
        url = self.client.generate_presigned_url(
            "put_object",
            Params={"Bucket": self.bucket, "Key": key, "ContentType": content_type},
            ExpiresIn=expires_in,
        )
        return {
            "method": "PUT",
            "url": url,
            "storage_key": key,
            "content_type": content_type,
        }

    def create_presigned_download_url(self, key: str, expires_in: int = 900) -> str:
        return self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=expires_in,
        )


def get_storage_provider() -> StorageProvider:
    settings = get_settings()
    if settings.storage_backend == "s3":
        return S3StorageProvider(
            bucket_name=settings.s3_bucket_name,
            region=settings.s3_region,
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.aws_access_key_id,
            aws_secret_access_key=settings.aws_secret_access_key,
        )
    return LocalStorageProvider(settings.local_storage_path)
