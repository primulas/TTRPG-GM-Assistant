import json
import os
import sys
import uuid
import logging
import threading
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List
from dotenv import dotenv_values

logger = logging.getLogger("keychain_service")

DEFAULT_NAMESPACE = "TTRPG_GM_Assistant"
VAULT_PREFIX = "vault:"
SENSITIVE_KEYS: List[str] = [
    "GEMINI_API_KEY",
    "OPENAI_API_KEY",
    "DISCORD_BOT_TOKEN",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
]


def mask_api_key_hint(secret: Optional[str]) -> str:
    """Return a non-secret last-4 hint for an API key without exposing the secret."""
    cleaned = (secret or "").strip()
    if not cleaned:
        return "..."
    if len(cleaned) <= 4:
        return f"...{cleaned}"
    return f"...{cleaned[-4:]}"


class KeychainService:
    """Service providing secure storage of API keys and secrets via OS Keyrings.

    Priority chain:
      1. Process Environment Variables (os.environ)
      2. OS Keyring (Windows Credential Manager / Apple Keychain / SecretService)
      3. Plaintext .env file fallback
    """

    def __init__(self, namespace: str = DEFAULT_NAMESPACE):
        self.namespace = namespace
        self._keyring_available: Optional[bool] = None
        self._backend_name: str = "Unknown"
        self._memory_secrets: Dict[str, str] = {}
        self._profile_lock = threading.Lock()
        self._check_keyring_backend()

    @staticmethod
    def _is_memory_backend() -> bool:
        return (os.getenv("GM_ASSISTANT_KEYCHAIN_BACKEND") or "").strip().lower() == "memory"

    def _check_keyring_backend(self) -> None:
        if self._is_memory_backend():
            self._keyring_available = True
            self._backend_name = "InMemoryTestVault"
            return
        try:
            import keyring
            backend = keyring.get_keyring()
            self._backend_name = backend.__class__.__name__

            # Check for fail / null backends
            from keyring.backends import fail
            if isinstance(backend, fail.Keyring) or "fail" in self._backend_name.lower():
                self._keyring_available = False
                self._log_security_warning("Keyring returned a failing / null backend.")
            else:
                self._keyring_available = True
        except Exception as e:
            self._keyring_available = False
            self._backend_name = "Error"
            self._log_security_warning(f"Failed to initialize OS Keyring: {e}")

    def _log_security_warning(self, reason: str) -> None:
        msg = (
            "\n"
            + "=" * 72 + "\n"
            + f"[SECURITY WARNING] Native OS Keyring is unavailable ({reason})!\n"
            + "Operating in degraded plaintext fallback mode. Secrets are NOT encrypted at rest.\n"
            + "=" * 72 + "\n"
        )
        print(msg, file=sys.stderr)
        logger.warning(msg)

    def is_available(self) -> bool:
        if self._is_memory_backend():
            return True
        if self._keyring_available is None:
            self._check_keyring_backend()
        return bool(self._keyring_available)

    def get_status(self) -> Dict[str, Any]:
        if self._is_memory_backend():
            return {
                "keychain_available": True,
                "backend_name": "InMemoryTestVault",
                "warning": None,
            }
        available = self.is_available()
        warning = None
        if not available:
            warning = (
                "OS Keyring unavailable. The application is running in degraded plaintext fallback mode; "
                "secrets are read from environment variables or .env files rather than the OS credential manager."
            )
        return {
            "keychain_available": available,
            "backend_name": self._backend_name,
            "warning": warning,
        }

    def get_secret(self, key_name: str, namespace: Optional[str] = None) -> Optional[str]:
        target_namespace = namespace or self.namespace

        # Priority 1: os.environ
        env_val = os.environ.get(key_name)
        if env_val:
            return env_val.strip()

        if self._is_memory_backend():
            mem_val = self._memory_secrets.get(f"{target_namespace}::{key_name}")
            if mem_val:
                return mem_val.strip()
            return None

        # Priority 2: OS Keyring
        if self.is_available():
            try:
                import keyring
                secret = keyring.get_password(target_namespace, key_name)
                if secret:
                    # Cache in os.environ for fast subsequent in-memory access
                    os.environ[key_name] = secret
                    return secret.strip()
            except Exception as e:
                logger.debug(f"Keyring read error for '{key_name}': {e}")

        # Priority 3: Fallback to backend/.env
        env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
        if os.path.exists(env_path):
            values = dotenv_values(env_path)
            fallback = values.get(key_name)
            if fallback:
                cleaned = fallback.strip()
                os.environ[key_name] = cleaned
                return cleaned

        return None

    def set_secret(self, key_name: str, value: str, namespace: Optional[str] = None) -> bool:
        target_namespace = namespace or self.namespace
        cleaned_val = (value or "").strip()

        # Update process memory
        if cleaned_val:
            os.environ[key_name] = cleaned_val
        else:
            os.environ.pop(key_name, None)

        if self._is_memory_backend():
            mem_key = f"{target_namespace}::{key_name}"
            if cleaned_val:
                self._memory_secrets[mem_key] = cleaned_val
            else:
                self._memory_secrets.pop(mem_key, None)
            return True

        if not self.is_available():
            logger.warning(f"Keyring unavailable; cannot save '{key_name}' to OS vault.")
            return False

        try:
            import keyring
            if cleaned_val:
                keyring.set_password(target_namespace, key_name, cleaned_val)
            else:
                try:
                    keyring.delete_password(target_namespace, key_name)
                except Exception:
                    pass
            return True
        except Exception as e:
            logger.error(f"Failed to write '{key_name}' to OS Keyring: {e}")
            return False

    def delete_secret(self, key_name: str, namespace: Optional[str] = None) -> bool:
        target_namespace = namespace or self.namespace
        os.environ.pop(key_name, None)

        if self._is_memory_backend():
            self._memory_secrets.pop(f"{target_namespace}::{key_name}", None)
            return True

        if not self.is_available():
            return False

        try:
            import keyring
            keyring.delete_password(target_namespace, key_name)
            return True
        except Exception as e:
            logger.debug(f"Keyring delete_password for '{key_name}': {e}")
            return False

    # === NAMED API KEY VAULT PROFILES ===
    @staticmethod
    def _profile_store_path() -> str:
        from services.app_paths import get_app_paths
        return os.path.join(get_app_paths().data_dir, "api_key_profiles.json")

    @staticmethod
    def _profile_secret_name(profile_id: str) -> str:
        return f"GEMINI_KEY_PROFILE:{profile_id}"

    def _read_profiles_unlocked(self) -> List[Dict[str, Any]]:
        path = self._profile_store_path()
        if not os.path.exists(path):
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return [
                    {
                        "id": str(item.get("id", "")).strip(),
                        "label": str(item.get("label", "")).strip(),
                        "hint": str(item.get("hint", "...")).strip(),
                        "created_at": str(item.get("created_at", "")).strip(),
                    }
                    for item in data
                    if isinstance(item, dict) and item.get("id")
                ]
        except Exception as e:
            logger.warning(f"Failed reading API key profile metadata: {e}")
        return []

    def _write_profiles_unlocked(self, profiles: List[Dict[str, Any]]) -> None:
        path = self._profile_store_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(profiles, f, indent=2)

    def list_api_key_profiles(self) -> List[Dict[str, Any]]:
        """List non-secret saved API key profile metadata (labels and last-4 hints only)."""
        with self._profile_lock:
            return self._read_profiles_unlocked()

    def get_api_key_profile(self, profile_id: str) -> Optional[Dict[str, Any]]:
        clean_id = (profile_id or "").strip()
        if not clean_id:
            return None
        with self._profile_lock:
            for item in self._read_profiles_unlocked():
                if item.get("id") == clean_id:
                    return item
        return None

    def get_api_key_profile_secret(self, profile_id: str) -> str:
        """Resolve a saved vault profile's raw secret from memory cache or OS Keyring."""
        clean_id = (profile_id or "").strip()
        if not clean_id:
            return ""
        secret_name = self._profile_secret_name(clean_id)
        mem_key = f"{self.namespace}::{secret_name}"
        cached = self._memory_secrets.get(mem_key)
        if cached:
            return cached.strip()
        if self._is_memory_backend() or not self.is_available():
            return ""
        try:
            import keyring
            val = keyring.get_password(self.namespace, secret_name)
            if val:
                cleaned = val.strip()
                self._memory_secrets[mem_key] = cleaned
                return cleaned
        except Exception as e:
            logger.debug(f"Failed reading vault profile secret '{clean_id}': {e}")
        return ""

    def save_api_key_profile(self, secret: str, label: Optional[str] = None) -> Dict[str, Any]:
        """Store an API key in OS Keyring under a named profile and persist non-secret metadata."""
        cleaned = (secret or "").strip()
        if not cleaned:
            raise ValueError("API key cannot be empty.")

        hint = mask_api_key_hint(cleaned)
        requested_label = (label or "").strip()

        with self._profile_lock:
            profiles = self._read_profiles_unlocked()
            # Deduplicate identical secrets while allowing label updates
            for item in profiles:
                existing_secret = self.get_api_key_profile_secret(item["id"])
                if existing_secret and existing_secret == cleaned:
                    if requested_label and requested_label != item.get("label"):
                        item["label"] = requested_label
                        self._write_profiles_unlocked(profiles)
                    return dict(item)

            profile_id = uuid.uuid4().hex[:12]
            profile = {
                "id": profile_id,
                "label": requested_label or f"Gemini Key ({hint})",
                "hint": hint,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            secret_name = self._profile_secret_name(profile_id)
            mem_key = f"{self.namespace}::{secret_name}"
            self._memory_secrets[mem_key] = cleaned

            if not self._is_memory_backend() and self.is_available():
                try:
                    import keyring
                    keyring.set_password(self.namespace, secret_name, cleaned)
                except Exception as e:
                    logger.error(f"Failed storing profile secret '{profile_id}' to OS Keyring: {e}")

            profiles.append(profile)
            self._write_profiles_unlocked(profiles)
            return dict(profile)

    def delete_api_key_profile(self, profile_id: str) -> bool:
        """Delete a named API key profile from OS Keyring and metadata storage."""
        clean_id = (profile_id or "").strip()
        if not clean_id:
            return False

        secret_name = self._profile_secret_name(clean_id)
        mem_key = f"{self.namespace}::{secret_name}"
        self._memory_secrets.pop(mem_key, None)

        if not self._is_memory_backend() and self.is_available():
            try:
                import keyring
                keyring.delete_password(self.namespace, secret_name)
            except Exception as e:
                logger.debug(f"Keyring delete for profile '{clean_id}': {e}")

        with self._profile_lock:
            profiles = self._read_profiles_unlocked()
            remaining = [p for p in profiles if p.get("id") != clean_id]
            if len(remaining) == len(profiles):
                return False
            self._write_profiles_unlocked(remaining)
            return True

    def migrate_env_to_keychain(self) -> Dict[str, Any]:
        """Scans backend/.env for sensitive secrets, moves them to OS Keyring,

        and sanitizes the .env file so no active credentials remain in plaintext on disk.
        """
        if not self.is_available():
            self._log_security_warning("Cannot perform .env migration because OS Keyring is unavailable.")
            return {"migrated": [], "status": "skipped_keyring_unavailable"}

        backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env_path = os.path.join(backend_dir, ".env")
        if not os.path.exists(env_path):
            return {"migrated": [], "status": "no_env_file"}

        values = dotenv_values(env_path)
        migrated_keys = []

        for key in SENSITIVE_KEYS:
            val = values.get(key)
            if val and val.strip() and not val.strip().startswith("your_") and not val.strip().startswith("<"):
                cleaned = val.strip()
                # Save into OS Keyring
                ok = self.set_secret(key, cleaned)
                if ok:
                    migrated_keys.append(key)
                    logger.info(f"Successfully migrated '{key}' from .env into OS Keyring.")

        if not migrated_keys:
            return {"migrated": [], "status": "no_secrets_to_migrate"}

        # Sanitize backend/.env by commenting out or replacing migrated secrets
        try:
            with open(env_path, "r", encoding="utf-8") as f:
                lines = f.readlines()

            new_lines = []
            for line in lines:
                stripped = line.strip()
                should_comment = False
                for key in migrated_keys:
                    if stripped.startswith(f"{key}=") or stripped.startswith(f"{key} ="):
                        new_lines.append(f"# {key} migrated to native OS Credential Manager (DPAPI)\n")
                        should_comment = True
                        break
                if not should_comment:
                    new_lines.append(line)

            with open(env_path, "w", encoding="utf-8") as f:
                f.writelines(new_lines)

            logger.info(f"Sanitized backend/.env (migrated keys: {migrated_keys})")
            return {"migrated": migrated_keys, "status": "success"}
        except Exception as e:
            logger.error(f"Failed to sanitize .env file after migration: {e}")
            return {"migrated": migrated_keys, "status": f"partial_error: {e}"}

# Global singleton
keychain_service = KeychainService()


def resolve_api_key_value(raw_or_ref: Optional[str]) -> str:
    """Resolve a vault pointer ('vault:<id>') or raw key string into a usable API key, else ''."""
    cleaned = (raw_or_ref or "").strip()
    if not cleaned:
        return ""
    if cleaned.startswith(VAULT_PREFIX):
        profile_id = cleaned[len(VAULT_PREFIX):].strip()
        return keychain_service.get_api_key_profile_secret(profile_id)
    return cleaned


def resolve_campaign_api_key(campaign: Any) -> str:
    """Resolve a campaign's explicitly assigned API key strictly without global auto-fallback."""
    if campaign is None:
        return ""
    return resolve_api_key_value(getattr(campaign, "gemini_api_key", None))


def describe_campaign_api_key(campaign: Any) -> Dict[str, Any]:
    """Describe non-secret campaign API key attachment status (vault, legacy, or offline)."""
    raw = (getattr(campaign, "gemini_api_key", None) or "").strip() if campaign is not None else ""
    if not raw:
        return {
            "configured": False,
            "mode": "offline",
            "profile_id": None,
            "label": None,
            "hint": None,
        }
    if raw.startswith(VAULT_PREFIX):
        profile_id = raw[len(VAULT_PREFIX):].strip()
        profile = keychain_service.get_api_key_profile(profile_id)
        secret = keychain_service.get_api_key_profile_secret(profile_id)
        if profile and secret:
            return {
                "configured": True,
                "mode": "vault",
                "profile_id": profile_id,
                "label": profile.get("label") or f"Gemini Key ({profile.get('hint', '...')})",
                "hint": profile.get("hint") or mask_api_key_hint(secret),
            }
        return {
            "configured": False,
            "mode": "offline",
            "profile_id": None,
            "label": None,
            "hint": None,
        }
    return {
        "configured": True,
        "mode": "legacy",
        "profile_id": None,
        "label": "Campaign Key",
        "hint": mask_api_key_hint(raw),
    }
