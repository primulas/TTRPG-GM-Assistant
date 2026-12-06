import os
from typing import Optional
from dotenv import load_dotenv

load_dotenv()

from services.keychain import keychain_service

class Settings:
    PROJECT_NAME: str = "TTRPG GM Assistant"
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./gm_assistant.db")
    
    # LLM Provider settings
    # Supported: "gemini", "ollama", "openai"
    LLM_BACKEND: str = os.getenv("LLM_BACKEND", "gemini").lower()
    
    # Provider-specific config (routed via OS Keyring with tiered fallback)
    @property
    def GEMINI_API_KEY(self) -> Optional[str]:
        return keychain_service.get_secret("GEMINI_API_KEY")

    @property
    def OPENAI_API_KEY(self) -> Optional[str]:
        return keychain_service.get_secret("OPENAI_API_KEY")

    @property
    def DISCORD_BOT_TOKEN(self) -> Optional[str]:
        return keychain_service.get_secret("DISCORD_BOT_TOKEN")

    OLLAMA_URL: str = os.getenv("OLLAMA_URL", "http://localhost:11434")
    
    # Default Models (routed through centralized ModelRegistry with env override support)
    @property
    def DEFAULT_GEMINI_MODEL(self) -> str:
        from services.model_registry import model_registry
        return model_registry.get_model("text_primary")

    DEFAULT_LOCAL_MODEL: str = os.getenv("DEFAULT_LOCAL_MODEL", "llama3")
    DEFAULT_OPENAI_MODEL: str = os.getenv("DEFAULT_OPENAI_MODEL", "gpt-4o-mini")

    # Context Limits
    GEMINI_TOKEN_LIMIT: int = 2000000
    LOCAL_TOKEN_LIMIT: int = int(os.getenv("LOCAL_TOKEN_LIMIT", "8192"))

    # Cloud Storage & S3 Settings (Environment fallbacks)
    @property
    def AWS_ACCESS_KEY_ID(self) -> Optional[str]:
        return keychain_service.get_secret("AWS_ACCESS_KEY_ID")

    @property
    def AWS_SECRET_ACCESS_KEY(self) -> Optional[str]:
        return keychain_service.get_secret("AWS_SECRET_ACCESS_KEY")

    AWS_REGION: str = os.getenv("AWS_REGION", "us-east-1")
    S3_BUCKET_NAME: Optional[str] = os.getenv("S3_BUCKET_NAME")
    S3_ENDPOINT_URL: Optional[str] = os.getenv("S3_ENDPOINT_URL")
    S3_PUBLIC_BASE_URL: Optional[str] = os.getenv("S3_PUBLIC_BASE_URL")

    # Public Bug Reporting Endpoint (optional Cloudflare Worker Proxy to GitHub Issues)
    DEFAULT_BUG_REPORT_PROXY_URL: str = "https://gm-assistant-bug-proxy.primulas.workers.dev"

    @property
    def BUG_REPORT_PROXY_URL(self) -> str:
        env_val = os.getenv("BUG_REPORT_PROXY_URL")
        if env_val is not None:
            return env_val.strip()
        return self.DEFAULT_BUG_REPORT_PROXY_URL

    # Battle Map Synthesis Engine Settings ("gemini" or "local_sd")
    BATTLE_MAP_ENGINE: str = os.getenv("BATTLE_MAP_ENGINE", "gemini").lower()
    LOCAL_SD_MODEL_ID: str = os.getenv("LOCAL_SD_MODEL_ID", "stabilityai/stable-diffusion-xl-base-1.0")
    LOCAL_SD_CONTROLNET_ID: str = os.getenv("LOCAL_SD_CONTROLNET_ID", "diffusers/controlnet-canny-sdxl-1.0")
    LOCAL_SD_DEVICE: str = os.getenv("LOCAL_SD_DEVICE", "cuda")

settings = Settings()


