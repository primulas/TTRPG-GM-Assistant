import os
import mimetypes
from typing import Optional, Dict, Any
from urllib.parse import quote, urlparse, unquote
from services.storage.base import BaseStorageProvider

class S3StorageProvider(BaseStorageProvider):
    """S3-compatible Object Storage provider (AWS S3, Cloudflare R2, Backblaze B2, Wasabi, MinIO)."""

    def __init__(
        self,
        bucket_name: str,
        region: str = "us-east-1",
        access_key_id: Optional[str] = None,
        secret_access_key: Optional[str] = None,
        endpoint_url: Optional[str] = None,
        public_base_url: Optional[str] = None,
        paths_config: Optional[Dict[str, str]] = None
    ):
        self.bucket_name = (bucket_name or "").strip()
        self.region = (region or "us-east-1").strip()
        self.region_name = self.region
        self.access_key_id = (access_key_id or "").strip() or None
        self.secret_access_key = (secret_access_key or "").strip() or None
        self.endpoint_url = (endpoint_url or "").strip() or None
        self.public_base_url = (public_base_url or "").strip() or None

        # Default category path conventions
        default_paths = {
            "creature_tokens": "token art/",
            "creature_art": "creature art/",
            "maps": "maps/",
            "sounds": "sounds/"
        }
        self.paths = default_paths
        if paths_config:
            self.paths.update(paths_config)
            if "token_art" in paths_config and "creature_tokens" not in paths_config:
                self.paths["creature_tokens"] = paths_config["token_art"]

        self._client = None

    def _get_client(self):
        if self._client is not None:
            return self._client
        import boto3
        from botocore.config import Config

        boto_kwargs: Dict[str, Any] = {
            "service_name": "s3",
            "region_name": self.region,
            "config": Config(
                signature_version="s3v4",
                connect_timeout=10,
                read_timeout=15,
                retries={"max_attempts": 3}
            )
        }

        if self.access_key_id and self.secret_access_key:
            boto_kwargs["aws_access_key_id"] = self.access_key_id
            boto_kwargs["aws_secret_access_key"] = self.secret_access_key

        if self.endpoint_url:
            boto_kwargs["endpoint_url"] = self.endpoint_url

        self._client = boto3.client(**boto_kwargs)
        return self._client

    def is_configured(self) -> bool:
        if not self.bucket_name:
            return False
        # If explicit credentials are provided or AWS environment credentials are available
        if self.access_key_id and self.secret_access_key:
            return True
        # Check standard AWS environment variables
        if os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY"):
            return True
        # Check standard AWS profile or instance role
        return bool(self.bucket_name)

    def _get_category_prefix(self, category: str) -> str:
        raw_prefix = self.paths.get(category, "")
        if not raw_prefix:
            return ""
        # Strip leading slashes, ensure trailing slash if non-empty
        clean_prefix = raw_prefix.strip().lstrip("/\\")
        if clean_prefix and not clean_prefix.endswith("/"):
            clean_prefix += "/"
        return clean_prefix

    def _build_s3_key(self, category: str, filename: str) -> str:
        prefix = self._get_category_prefix(category)
        return f"{prefix}{filename}"

    def get_public_url(self, category: str, filename: str) -> str:
        prefix = self._get_category_prefix(category)
        full_key = f"{prefix}{filename}"
        
        # URL-encode the key components while preserving forward slashes
        encoded_key = "/".join(quote(part) for part in full_key.split("/"))

        # 1. Custom Public CDN or R2 worker domain
        if self.public_base_url:
            base = self.public_base_url.rstrip("/")
            return f"{base}/{encoded_key}"

        # 2. Custom S3 endpoint (e.g. MinIO, Cloudflare R2 direct)
        if self.endpoint_url:
            base = self.endpoint_url.rstrip("/")
            return f"{base}/{self.bucket_name}/{encoded_key}"

        # 3. Standard AWS S3 public bucket URL
        if self.region and self.region != "us-east-1":
            return f"https://{self.bucket_name}.s3.{self.region}.amazonaws.com/{encoded_key}"
        return f"https://{self.bucket_name}.s3.amazonaws.com/{encoded_key}"

    def _detect_content_type(self, filepath: str, explicit_type: Optional[str] = None) -> str:
        if explicit_type:
            return explicit_type
        lower_path = filepath.lower()
        if lower_path.endswith(".png"):
            return "image/png"
        elif lower_path.endswith(".jpg") or lower_path.endswith(".jpeg"):
            return "image/jpeg"
        elif lower_path.endswith(".webp"):
            return "image/webp"
        elif lower_path.endswith(".mp3"):
            return "audio/mpeg"
        elif lower_path.endswith(".wav"):
            return "audio/wav"
        
        guessed, _ = mimetypes.guess_type(filepath)
        return guessed or "application/octet-stream"

    def upload_file(
        self,
        local_path: str,
        category: str,
        remote_filename: Optional[str] = None,
        content_type: Optional[str] = None
    ) -> str:
        if not os.path.exists(local_path):
            raise FileNotFoundError(f"Source file not found at: {local_path}")

        filename = remote_filename or os.path.basename(local_path)
        s3_key = self._build_s3_key(category, filename)
        content_type = self._detect_content_type(local_path, content_type)

        client = self._get_client()
        with open(local_path, "rb") as f:
            file_data = f.read()

        client.put_object(
            Bucket=self.bucket_name,
            Key=s3_key,
            Body=file_data,
            ContentType=content_type
        )

        return self.get_public_url(category, filename)

    def delete_file_by_url(self, url: str) -> bool:
        """Deletes an S3 object given its public URL or key."""
        if not url or not self.bucket_name:
            return True
        try:
            parsed = urlparse(url)
            clean_path = unquote(parsed.path).lstrip("/")
            
            # If path starts with bucket_name/, strip it
            if clean_path.startswith(f"{self.bucket_name}/"):
                s3_key = clean_path[len(self.bucket_name) + 1:]
            else:
                s3_key = clean_path

            if not s3_key:
                return True

            client = self._get_client()
            client.delete_object(Bucket=self.bucket_name, Key=s3_key)
            print(f"[S3Storage] Deleted S3 object '{s3_key}' from bucket '{self.bucket_name}'")
            return True
        except Exception as e:
            print(f"[S3Storage] Error deleting object for url '{url}': {e}")
            return False

    def test_connection(self) -> Dict[str, Any]:
        if not self.bucket_name:
            return {
                "success": False,
                "message": "S3 Bucket Name is required.",
                "details": {}
            }
        try:
            client = self._get_client()
            probe_key = ".dnd_storage_connection_test.txt"
            
            # Put test probe
            client.put_object(
                Bucket=self.bucket_name,
                Key=probe_key,
                Body=b"D&D VTT Storage Probe OK",
                ContentType="text/plain"
            )
            # Verify head
            client.head_object(Bucket=self.bucket_name, Key=probe_key)
            # Clean up probe
            client.delete_object(Bucket=self.bucket_name, Key=probe_key)

            sample_token_url = self.get_public_url("creature_tokens", "sample_token.png")
            return {
                "success": True,
                "message": f"Successfully connected to bucket '{self.bucket_name}'! Read and write verified.",
                "details": {
                    "bucket": self.bucket_name,
                    "region": self.region,
                    "sample_token_url": sample_token_url
                }
            }
        except Exception as e:
            return {
                "success": False,
                "message": f"Storage connection failed: {str(e)}",
                "details": {"error": str(e)}
            }
