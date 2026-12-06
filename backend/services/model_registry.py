"""Centralized Gemini model registry with optional remote manifest refresh and 404 fallback."""

from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, TypeVar

import requests

from services.app_paths import BACKEND_DIR, get_app_paths

T = TypeVar("T")

DEFAULT_MANIFEST_URL = (
    "https://raw.githubusercontent.com/primulas/TTRPG-GM-Assistant/main/backend/data/models.json"
)
CACHE_TTL_SECONDS = 24 * 60 * 60
VALID_ROLES = ("text_primary", "text_fallback", "image_primary", "image_fallback")

_FALLBACK_ROLE_MAP = {
    "text_primary": "text_fallback",
    "image_primary": "image_fallback",
}

_ENV_OVERRIDE_MAP = {
    "text_primary": "DEFAULT_GEMINI_MODEL",
    "image_primary": "PRIMARY_IMAGE_MODEL",
    "image_fallback": "FALLBACK_IMAGE_MODEL",
}


def _validate_manifest(data: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        return None
    models = data.get("models")
    if not isinstance(models, dict):
        return None
    for role in VALID_ROLES:
        val = models.get(role)
        if not isinstance(val, str) or not val.strip():
            return None
    return {
        "schema_version": 1,
        "updated_at": str(data.get("updated_at") or ""),
        "models": {role: models[role].strip() for role in VALID_ROLES},
    }


class ModelRegistry:
    """Loads bundled Gemini model defaults, caches remote updates, and falls back on retired models."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._bundled_path = os.path.join(BACKEND_DIR, "data", "models.json")
        self._deprecation_warnings: List[Dict[str, str]] = []
        self._runtime_overrides: Dict[str, str] = {}
        self._source = "bundled"
        self._last_refreshed_at: Optional[str] = None
        self._manifest = self._load_initial_manifest()

    def _load_bundled_manifest(self) -> Dict[str, Any]:
        if os.path.exists(self._bundled_path):
            try:
                with open(self._bundled_path, "r", encoding="utf-8") as f:
                    parsed = _validate_manifest(json.load(f))
                    if parsed:
                        return parsed
            except Exception:
                pass
        return {
            "schema_version": 1,
            "updated_at": "2026-12-06",
            "models": {
                "text_primary": "gemini-3.5-flash",
                "text_fallback": "gemini-3.5-flash-lite",
                "image_primary": "gemini-nano-banana-2.1",
                "image_fallback": "gemini-3.1-flash-lite-image",
            },
        }

    def _cache_path(self) -> str:
        return os.path.join(get_app_paths().cache_dir, "models_cache.json")

    def _load_initial_manifest(self) -> Dict[str, Any]:
        bundled = self._load_bundled_manifest()
        cache_path = self._cache_path()
        if os.path.exists(cache_path):
            try:
                with open(cache_path, "r", encoding="utf-8") as f:
                    cached = json.load(f)
                validated = _validate_manifest(cached.get("manifest") if isinstance(cached, dict) else cached)
                if validated and validated.get("updated_at", "") >= bundled.get("updated_at", ""):
                    self._source = "remote_cache"
                    self._last_refreshed_at = str(cached.get("fetched_at") or "")
                    return validated
            except Exception:
                pass
        self._source = "bundled"
        return bundled

    def reload(self) -> None:
        """Reloads manifest state from bundled file and disk cache."""
        with self._lock:
            self._last_refreshed_at = None
            self._runtime_overrides.clear()
            self._manifest = self._load_initial_manifest()

    def refresh_if_stale(self, allow_network: bool = True, force: bool = False) -> bool:
        """Refreshes the remote models.json manifest when cache age exceeds 24 hours."""
        if not allow_network:
            return False
        cache_path = self._cache_path()
        if not force and os.path.exists(cache_path):
            age = time.time() - os.path.getmtime(cache_path)
            if age < CACHE_TTL_SECONDS:
                return False

        url = (
            os.environ["MODELS_MANIFEST_URL"]
            if "MODELS_MANIFEST_URL" in os.environ
            else DEFAULT_MANIFEST_URL
        ).strip()
        if not url:
            return False
        try:
            resp = requests.get(url, timeout=3)
            resp.raise_for_status()
            validated = _validate_manifest(resp.json())
            if not validated:
                return False
            fetched_at = datetime.now(timezone.utc).isoformat()
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump({"fetched_at": fetched_at, "manifest": validated}, f, indent=2)
            with self._lock:
                self._manifest = validated
                self._source = "remote_cache"
                self._last_refreshed_at = fetched_at
            return True
        except Exception:
            return False

    def get_model(self, role: str) -> str:
        """Returns active model ID for a role (env override > runtime discovery > manifest)."""
        with self._lock:
            return self.get_model_unlocked(role)

    def get_fallback_model(self, role: str) -> Optional[str]:
        """Returns the configured secondary model ID for a primary role."""
        fallback_role = _FALLBACK_ROLE_MAP.get(role)
        if not fallback_role:
            return None
        primary = self.get_model(role)
        fallback = self.get_model(fallback_role)
        return fallback if fallback and fallback != primary else None

    @staticmethod
    def is_model_retired_error(exc: Exception) -> bool:
        """Detects HTTP 404 / NOT_FOUND / retired-model errors from Gemini SDK exceptions."""
        status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
        if status_code == 404:
            return True
        msg = str(exc).lower()
        if "404" in msg and ("model" in msg or "not_found" in msg or "not found" in msg):
            return True
        return any(
            token in msg
            for token in (
                "not_found",
                "model_not_found",
                "is not found for api version",
                "no longer available",
                "has been deprecated",
                "is deprecated",
            )
        )

    @staticmethod
    def is_transient_overload_error(exc: Exception) -> bool:
        """Detects HTTP 503 overload or request timeout errors from Gemini SDK exceptions."""
        if isinstance(exc, TimeoutError):
            return True
        status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
        if status_code == 503:
            return True
        msg = str(exc).lower()
        if "503" in msg and any(
            token in msg for token in ("unavailable", "high demand", "overloaded")
        ):
            return True
        if any(
            token in msg
            for token in ("timed out", "readtimeout", "connecttimeout", "deadline_exceeded", "timeout")
        ):
            return True
        return False

    @staticmethod
    def is_quota_error(exc: Exception) -> bool:
        """Detects HTTP 429 / RESOURCE_EXHAUSTED / rate-limit errors from Gemini SDK exceptions."""
        status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
        if status_code == 429:
            return True
        msg = str(exc).lower()
        return any(
            token in msg
            for token in (
                "429",
                "resource_exhausted",
                "quota",
                "rate limit",
                "too many requests",
            )
        )

    def set_runtime_override(self, role: str, model_id: str) -> None:
        """Pins a session-discovered working model ID for a role without writing to disk."""
        cleaned = (model_id or "").strip()
        if not cleaned:
            return
        with self._lock:
            self._runtime_overrides[role] = cleaned

    @staticmethod
    def _parse_model_sort_key(name: str, is_image: bool = False) -> Tuple[int, int, int, int, int, str]:
        low = name.lower()
        m = re.search(r"(?:gemini|nano-banana)-(\d+)(?:\.(\d+))?", low)
        has_ver = 1 if m else 0
        major = int(m.group(1)) if m else 0
        minor = int(m.group(2) or 0) if m else 0
        non_lite = 0 if "lite" in low else 1
        extra = (1 if "nano-banana" in low else 0) if is_image else (0 if low.endswith("-latest") else 1)
        return (has_ver, major, minor, extra if is_image else non_lite, non_lite if is_image else extra, name)

    def discover_fallback_models(
        self,
        role: str,
        client: Any,
        exclude: Optional[Set[str]] = None,
        limit: int = 2,
    ) -> List[str]:
        """Queries client.models.list() to discover active compatible fallback models for a role."""
        if client is None:
            return []
        excluded = set(exclude or set())
        is_image = role.startswith("image_")
        try:
            listed = list(client.models.list())
        except Exception:
            return []

        candidates: List[str] = []
        seen: Set[str] = set()
        for m in listed:
            raw_name = str(getattr(m, "name", "") or "")
            short_name = raw_name.split("/")[-1].strip()
            if not short_name or short_name in excluded or short_name in seen:
                continue

            actions = (
                getattr(m, "supported_actions", None)
                or getattr(m, "supported_generation_methods", None)
                or []
            )
            if actions:
                act_str = " ".join(str(a).lower() for a in actions)
                if "generatecontent" not in act_str and "generate_content" not in act_str:
                    continue

            low = short_name.lower()
            if not low.startswith("gemini-"):
                continue

            if is_image:
                if "image" not in low and "nano-banana" not in low:
                    continue
                if any(tok in low for tok in ("exp", "tts", "audio", "embedding", "veo")):
                    continue
            else:
                if "flash" not in low:
                    continue
                if any(
                    tok in low
                    for tok in (
                        "image",
                        "tts",
                        "audio",
                        "embedding",
                        "live",
                        "veo",
                        "imagen",
                        "lyria",
                        "robotics",
                        "computer-use",
                        "exp",
                        "preview",
                        "banana",
                    )
                ):
                    continue

            seen.add(short_name)
            candidates.append(short_name)

        candidates.sort(
            key=lambda n: self._parse_model_sort_key(n, is_image=is_image),
            reverse=True,
        )
        return candidates[: max(0, limit)]

    def _record_deprecation_warning(self, role: str, failed_model: str, fallback_model: str, err: str) -> None:
        with self._lock:
            for existing in self._deprecation_warnings:
                if existing.get("role") == role and existing.get("failed_model") == failed_model:
                    return
            self._deprecation_warnings.append(
                {
                    "role": role,
                    "failed_model": failed_model,
                    "fallback_model": fallback_model,
                    "message": f"Model '{failed_model}' was unavailable/retired; switched to '{fallback_model}'.",
                    "detail": err[:240],
                    "recorded_at": datetime.now(timezone.utc).isoformat(),
                }
            )

    def clear_warnings(self) -> None:
        """Clears runtime deprecation warnings and discovered overrides (used in tests)."""
        with self._lock:
            self._deprecation_warnings.clear()
            self._runtime_overrides.clear()

    def call_with_model_fallback(
        self,
        role: str,
        fn: Callable[[str], T],
        client: Any = None,
    ) -> Tuple[T, str]:
        """Invokes `fn(model_id)` with 4-stage fallback: primary -> fallback -> refreshed manifest -> live discovery."""
        primary = self.get_model(role)
        tried: Set[str] = {primary}
        try:
            return fn(primary), primary
        except Exception as exc:
            first_exc = exc
            last_exc = exc
            retired = self.is_model_retired_error(exc)
            retryable_transient = self.is_transient_overload_error(exc) or self.is_quota_error(exc)
            if not (retired or retryable_transient):
                raise

            # Stage 2: configured secondary model for this role
            fallback = self.get_fallback_model(role)
            if fallback and fallback not in tried:
                tried.add(fallback)
                if retired:
                    self._record_deprecation_warning(role, primary, fallback, str(first_exc))
                try:
                    return fn(fallback), fallback
                except Exception as exc2:
                    last_exc = exc2
                    if not self.is_model_retired_error(exc2):
                        raise

            # Stage 3: if model retirement persisted, force-refresh remote models.json once
            if self.is_model_retired_error(last_exc):
                self.refresh_if_stale(allow_network=True, force=True)
                with self._lock:
                    refreshed_models = dict(self._manifest.get("models", {}))
                fallback_role = _FALLBACK_ROLE_MAP.get(role)
                refresh_candidates: List[str] = []
                for r in (role, fallback_role):
                    if r:
                        cid = (refreshed_models.get(r) or "").strip()
                        if cid and cid not in tried and cid not in refresh_candidates:
                            refresh_candidates.append(cid)
                for cand in refresh_candidates:
                    tried.add(cand)
                    try:
                        res = fn(cand)
                        self.set_runtime_override(role, cand)
                        self._record_deprecation_warning(role, primary, cand, str(first_exc))
                        return res, cand
                    except Exception as exc3:
                        last_exc = exc3
                        if not self.is_model_retired_error(exc3):
                            raise

            # Stage 4: live discovery from client.models.list() when manifest is stale/unlisted
            if self.is_model_retired_error(last_exc) and client is not None:
                for cand in self.discover_fallback_models(role, client, exclude=tried, limit=2):
                    tried.add(cand)
                    try:
                        res = fn(cand)
                        self.set_runtime_override(role, cand)
                        self._record_deprecation_warning(role, primary, cand, str(first_exc))
                        return res, cand
                    except Exception as exc4:
                        last_exc = exc4
                        if not self.is_model_retired_error(exc4):
                            raise

            raise last_exc

    def get_status(self) -> Dict[str, Any]:
        """Returns active models, source metadata, runtime overrides, and deprecation warnings."""
        with self._lock:
            has_env_override = any(bool((os.getenv(k) or "").strip()) for k in _ENV_OVERRIDE_MAP.values())
            if has_env_override:
                source = "env_override"
            elif self._runtime_overrides:
                source = "runtime_discovered"
            else:
                source = self._source
            models_snapshot = {role: self.get_model_unlocked(role) for role in VALID_ROLES}
            return {
                "schema_version": self._manifest.get("schema_version", 1),
                "updated_at": self._manifest.get("updated_at", ""),
                "source": source,
                "last_refreshed_at": self._last_refreshed_at,
                "models": models_snapshot,
                "runtime_overrides": dict(self._runtime_overrides),
                "deprecation_warnings": list(self._deprecation_warnings),
            }

    def get_model_unlocked(self, role: str) -> str:
        env_key = _ENV_OVERRIDE_MAP.get(role)
        if env_key:
            override = (os.getenv(env_key) or "").strip()
            if override:
                return override
        if role in self._runtime_overrides:
            return self._runtime_overrides[role]
        return self._manifest.get("models", {}).get(role, "gemini-3.5-flash")


model_registry = ModelRegistry()


def create_genai_client(
    api_key: str,
    timeout_ms: int = 45_000,
    max_attempts: int = 2,
) -> Any:
    """Creates a google-genai Client with bounded HTTP timeout and capped internal retries."""
    from google import genai
    from google.genai import types

    http_opts_cls = getattr(types, "HttpOptions", None)
    retry_opts_cls = getattr(types, "HttpRetryOptions", None)
    if http_opts_cls is not None:
        kwargs: Dict[str, Any] = {"timeout": int(timeout_ms)}
        if retry_opts_cls is not None:
            kwargs["retry_options"] = retry_opts_cls(
                attempts=max(1, int(max_attempts)),
                initial_delay=1.0,
                max_delay=4.0,
            )
        return genai.Client(api_key=api_key, http_options=http_opts_cls(**kwargs))
    return genai.Client(api_key=api_key)
