import os
from typing import Optional, Dict, Any
from sqlalchemy.orm import Session

from config import settings
from services.storage.base import BaseStorageProvider
from services.storage.local import LocalStorageProvider
from services.storage.s3 import S3StorageProvider

def create_storage_provider_from_config(config: Dict[str, Any], campaign_id: Optional[str] = None) -> BaseStorageProvider:
    """Instantiates a storage provider from a configuration dictionary."""
    if not config or not config.get("enabled", False):
        paths = config.get("paths") or config.get("folder_paths") if config else None
        return LocalStorageProvider(paths_config=paths)

    provider_type = (config.get("provider") or "s3").lower()

    if provider_type in ("s3", "aws_s3", "r2", "wasabi", "b2", "custom_s3"):
        from services.keychain import keychain_service
        auth_mode = config.get("auth_mode", "env")
        access_key = config.get("access_key_id")
        secret_key = config.get("secret_access_key")

        if auth_mode == "custom":
            if (not secret_key or secret_key == "********") and campaign_id:
                secret_key = keychain_service.get_secret("secret_access_key", namespace=f"AntiGravityDND_custom_{campaign_id}")
        else: # auth_mode == "env"
            access_key = keychain_service.get_secret("AWS_ACCESS_KEY_ID") or access_key or settings.AWS_ACCESS_KEY_ID
            secret_key = keychain_service.get_secret("AWS_SECRET_ACCESS_KEY") or secret_key or settings.AWS_SECRET_ACCESS_KEY

        bucket_name = config.get("bucket_name") or settings.S3_BUCKET_NAME or os.getenv("S3_BUCKET_NAME")
        region = config.get("region") or config.get("region_name") or settings.AWS_REGION or os.getenv("AWS_REGION", "us-east-1")
        endpoint_url = config.get("endpoint_url") or settings.S3_ENDPOINT_URL or os.getenv("S3_ENDPOINT_URL")
        public_base_url = config.get("public_base_url") or settings.S3_PUBLIC_BASE_URL or os.getenv("S3_PUBLIC_BASE_URL")
        paths = config.get("paths") or config.get("folder_paths")

        return S3StorageProvider(
            bucket_name=bucket_name,
            region=region,
            access_key_id=access_key,
            secret_access_key=secret_key,
            endpoint_url=endpoint_url,
            public_base_url=public_base_url,
            paths_config=paths
        )

    # Fallback to local storage
    return LocalStorageProvider(paths_config=config.get("paths") or config.get("folder_paths"))

def get_campaign_storage_provider(
    campaign_id: Optional[str] = None,
    db: Optional[Session] = None
) -> BaseStorageProvider:
    """Resolves and returns the active storage provider for a specific campaign or global fallback."""
    if campaign_id and db:
        from db.models import Campaign
        campaign = db.query(Campaign).filter_by(id=campaign_id).first()
        if campaign and campaign.cloud_storage_config:
            config = dict(campaign.cloud_storage_config)
            return create_storage_provider_from_config(config, campaign_id=str(campaign.id))


    # Check global settings fallback
    if settings.S3_BUCKET_NAME:
        global_config = {
            "enabled": True,
            "provider": "s3",
            "bucket_name": settings.S3_BUCKET_NAME,
            "region": settings.AWS_REGION,
            "access_key_id": settings.AWS_ACCESS_KEY_ID,
            "secret_access_key": settings.AWS_SECRET_ACCESS_KEY,
            "endpoint_url": settings.S3_ENDPOINT_URL,
            "public_base_url": settings.S3_PUBLIC_BASE_URL,
            "auth_mode": "env",
            "paths": {
                "creature_tokens": "token art/",
                "creature_art": "creature art/",
                "maps": "maps/",
                "sounds": "sounds/"
            }
        }
        return create_storage_provider_from_config(global_config)

    return LocalStorageProvider()
