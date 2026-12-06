"""Lightweight drop-in plugin loader, registry, and safe archive installer."""

import ast
import importlib.util
import io
import os
import re
import shutil
import stat
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from services.app_paths import get_app_paths, is_path_within_root


_PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,48}$")
MAX_PLUGIN_ZIP_BYTES = 25 * 1024 * 1024
MAX_PLUGIN_UNCOMPRESSED_BYTES = 75 * 1024 * 1024
MAX_PLUGIN_FILE_COUNT = 500


_AGENT_ALIASES: Dict[str, str] = {
    "the_loremaster": "the_loremaster",
    "loremaster": "the_loremaster",
    "the_smith": "the_smith",
    "smith": "the_smith",
    "the_artist": "the_artist",
    "artist": "the_artist",
}


def normalize_agent_key(agent_name: str) -> str:
    """Normalize agent identifiers such as 'loremaster' and 'the_loremaster'."""
    cleaned = (agent_name or "").strip().lower()
    return _AGENT_ALIASES.get(cleaned, cleaned)


class PluginContext:
    """Registration surface passed to each plugin's register(context) entry point."""

    def __init__(self, app: FastAPI, manager: "PluginManager", plugin_id: str, plugin_dir: Path) -> None:
        self.app = app
        self._manager = manager
        self.plugin_id = plugin_id
        self.plugin_dir = plugin_dir
        self._mounted_static = False

    def register_metadata(
        self,
        name: str,
        version: str = "1.0.0",
        description: str = "",
        frontend_entry: Optional[str] = None,
        static_dir: Optional[str] = "static",
    ) -> None:
        """Declare plugin display metadata and optionally mount its static JS bundle."""
        frontend_script_url: Optional[str] = None
        if static_dir:
            candidate_dir = (self.plugin_dir / static_dir).resolve()
            try:
                candidate_dir.relative_to(self.plugin_dir.resolve())
            except ValueError:
                candidate_dir = self.plugin_dir.resolve()
            if candidate_dir.is_dir():
                mount_prefix = f"/plugins/{self.plugin_id}/static"
                if not self._mounted_static:
                    self.app.mount(
                        mount_prefix,
                        StaticFiles(directory=str(candidate_dir)),
                        name=f"plugin_static_{self.plugin_id}",
                    )
                    self._mounted_static = True
                if frontend_entry:
                    clean_entry = frontend_entry.lstrip("/")
                    entry_path = (candidate_dir / clean_entry).resolve()
                    if entry_path.is_file():
                        frontend_script_url = f"{mount_prefix}/{clean_entry}"

        self._manager._set_metadata(
            self.plugin_id,
            {
                "id": self.plugin_id,
                "name": name or self.plugin_id,
                "version": version or "1.0.0",
                "description": description or "",
                "frontend_script_url": frontend_script_url,
            },
        )

    def register_agent_tools(
        self,
        agent_names: Iterable[str],
        factory: Callable[[Any], List[Callable[..., Any]]],
    ) -> None:
        """Attach dynamic agent tool factories for one or more in-app agents."""
        self._manager._add_agent_tool_factory(agent_names, factory)

    def register_agent_prompt_addendum(self, agent_names: Iterable[str], text: str) -> None:
        """Append system prompt guidance for one or more in-app agents."""
        self._manager._add_agent_prompt_addendum(agent_names, text)


class PluginManager:
    """Discovers, installs, and tracks local plugins across bundled and user-data directories."""

    def __init__(self, plugins_dir: Optional[Path] = None) -> None:
        self._explicit_plugins_dir = plugins_dir is not None
        self._plugins_dir = plugins_dir or (Path(__file__).resolve().parent.parent / "plugins")
        self._metadata: Dict[str, Dict[str, Any]] = {}
        self._errors: List[Dict[str, str]] = []
        self._tool_factories: Dict[str, List[Callable[[Any], List[Callable[..., Any]]]]] = {}
        self._prompt_addenda: Dict[str, List[str]] = {}
        self._disabled: bool = False
        self._loaded: bool = False

    def get_writable_plugins_dir(self) -> Path:
        """Return the writable plugins directory (persistent across app upgrades)."""
        if self._explicit_plugins_dir:
            return self._plugins_dir
        return Path(get_app_paths().plugins_dir)

    def _get_search_dirs(self) -> List[Path]:
        if self._explicit_plugins_dir:
            return [self._plugins_dir]
        dirs = [self._plugins_dir]
        writable = self.get_writable_plugins_dir()
        try:
            if writable.resolve() != self._plugins_dir.resolve():
                dirs.append(writable)
        except OSError:
            dirs.append(writable)
        return dirs

    def reset(self) -> None:
        self._metadata.clear()
        self._errors.clear()
        self._tool_factories.clear()
        self._prompt_addenda.clear()
        self._disabled = False
        self._loaded = False

    def _set_metadata(self, plugin_id: str, meta: Dict[str, Any]) -> None:
        existing = self._metadata.get(plugin_id, {})
        merged = dict(existing)
        merged.update(meta)
        self._metadata[plugin_id] = merged

    def install_plugin_zip(
        self,
        zip_bytes: bytes,
        filename: Optional[str] = None,
        target_root: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Validate and atomically extract a local plugin ZIP into the writable plugins directory."""
        if not zip_bytes:
            raise ValueError("Plugin archive is empty.")
        if len(zip_bytes) > MAX_PLUGIN_ZIP_BYTES:
            raise ValueError("Plugin archive exceeds the 25 MB limit.")

        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes), "r")
        except zipfile.BadZipFile as exc:
            raise ValueError("Uploaded file is not a valid .zip archive.") from exc

        with zf:
            infos = zf.infolist()
            if len(infos) > MAX_PLUGIN_FILE_COUNT:
                raise ValueError(f"Plugin archive contains too many entries (max {MAX_PLUGIN_FILE_COUNT}).")

            total_uncompressed = 0
            entries: List[Tuple[zipfile.ZipInfo, List[str]]] = []
            for info in infos:
                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    raise ValueError(f"Symbolic links are not allowed in plugin archives: '{info.filename}'")
                raw_name = info.filename or ""
                if raw_name.startswith(("/", "\\")) or ":" in raw_name.split("/")[0]:
                    raise ValueError(f"Absolute or drive paths are not allowed: '{raw_name}'")
                parts = [p for p in raw_name.replace("\\", "/").split("/") if p and p != "."]
                if not parts or parts[0] == "__MACOSX":
                    continue
                if any(p == ".." for p in parts):
                    raise ValueError(f"Path traversal segments are not allowed: '{raw_name}'")
                total_uncompressed += info.file_size
                if total_uncompressed > MAX_PLUGIN_UNCOMPRESSED_BYTES:
                    raise ValueError("Extracted plugin size exceeds the 75 MB limit.")
                if not info.is_dir():
                    entries.append((info, parts))

            if not entries:
                raise ValueError("Plugin archive does not contain any files.")

            root_entry = next((e for e in entries if e[1] == ["plugin.py"]), None)
            if root_entry is not None:
                stem = Path(filename or "plugin").stem.lower()
                plugin_id = re.sub(r"[^a-z0-9_-]+", "_", stem).strip("._-")
                strip_count = 0
                plugin_py_info = root_entry[0]
            else:
                top_dirs = {parts[0] for _, parts in entries if len(parts) >= 2}
                has_top_files = any(len(parts) < 2 for _, parts in entries)
                if has_top_files or len(top_dirs) != 1:
                    raise ValueError("Archive must place plugin.py at root or inside a single <plugin_id>/ folder.")
                raw_top = next(iter(top_dirs))
                plugin_id = raw_top.lower()
                strip_count = 1
                plugin_py_match = next((info for info, parts in entries if parts == [raw_top, "plugin.py"]), None)
                if plugin_py_match is None:
                    raise ValueError(f"Missing required entry point '{raw_top}/plugin.py'.")
                plugin_py_info = plugin_py_match

            if not _PLUGIN_ID_RE.match(plugin_id):
                raise ValueError(
                    "Invalid plugin folder name. Use 2-49 lowercase letters, digits, underscores, or hyphens."
                )

            plugin_src = zf.read(plugin_py_info).decode("utf-8", errors="strict")
            try:
                tree = ast.parse(plugin_src)
            except SyntaxError as exc:
                raise ValueError(f"Syntax error in plugin.py line {exc.lineno}: {exc.msg}") from exc

            has_register = any(
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "register"
                for node in tree.body
            )
            if not has_register:
                raise ValueError("plugin.py must define a top-level register(context) function.")

            dest_root = (target_root or self.get_writable_plugins_dir()).resolve()
            dest_root.mkdir(parents=True, exist_ok=True)
            final_dir = (dest_root / plugin_id).resolve()
            if not is_path_within_root(str(final_dir), str(dest_root)):
                raise ValueError("Invalid destination plugin directory.")

            with tempfile.TemporaryDirectory(prefix=f"plugin_stage_{plugin_id}_", dir=str(dest_root)) as stage_tmp:
                stage_plugin_dir = Path(stage_tmp) / plugin_id
                stage_plugin_dir.mkdir(parents=True, exist_ok=True)
                stage_root_str = str(stage_plugin_dir.resolve())
                for info, parts in entries:
                    rel_parts = parts[strip_count:]
                    if not rel_parts:
                        continue
                    out_path = stage_plugin_dir.joinpath(*rel_parts).resolve()
                    if not is_path_within_root(str(out_path), stage_root_str):
                        raise ValueError(f"Invalid archive member destination: '{info.filename}'")
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src_f, open(out_path, "wb") as dst_f:
                        shutil.copyfileobj(src_f, dst_f)

                if final_dir.exists():
                    shutil.rmtree(final_dir)
                shutil.move(str(stage_plugin_dir), str(final_dir))

        return {
            "success": True,
            "plugin_id": plugin_id,
            "install_path": str(final_dir),
            "restart_required": True,
        }

    def uninstall_plugin(self, plugin_id: str, target_root: Optional[Path] = None) -> Dict[str, Any]:
        """Remove an installed plugin folder from the writable plugins directory."""
        clean_id = (plugin_id or "").strip().lower()
        if not _PLUGIN_ID_RE.match(clean_id):
            raise ValueError("Invalid plugin identifier.")

        dest_root = (target_root or self.get_writable_plugins_dir()).resolve()
        target_dir = (dest_root / clean_id).resolve()
        if not is_path_within_root(str(target_dir), str(dest_root)) or target_dir == dest_root:
            raise ValueError("Invalid plugin directory path.")
        if not target_dir.is_dir():
            raise FileNotFoundError(f"Plugin '{clean_id}' was not found in writable plugins directory.")

        shutil.rmtree(target_dir)
        return {
            "success": True,
            "plugin_id": clean_id,
            "restart_required": True,
        }

    def _add_agent_tool_factory(
        self,
        agent_names: Iterable[str],
        factory: Callable[[Any], List[Callable[..., Any]]],
    ) -> None:
        for name in agent_names:
            norm = normalize_agent_key(name)
            if not norm:
                continue
            self._tool_factories.setdefault(norm, []).append(factory)

    def _add_agent_prompt_addendum(self, agent_names: Iterable[str], text: str) -> None:
        cleaned = (text or "").strip()
        if not cleaned:
            return
        for name in agent_names:
            norm = normalize_agent_key(name)
            if not norm:
                continue
            self._prompt_addenda.setdefault(norm, []).append(cleaned)

    def is_disabled(self) -> bool:
        return self._disabled

    def list_plugins(self) -> List[Dict[str, Any]]:
        return list(self._metadata.values())

    def get_plugin_errors(self) -> List[Dict[str, str]]:
        return list(self._errors)

    def get_agent_tools(self, agent_name: str, toolkit: Any) -> List[Callable[..., Any]]:
        norm = normalize_agent_key(agent_name)
        tools: List[Callable[..., Any]] = []
        for factory in self._tool_factories.get(norm, []):
            try:
                built = factory(toolkit)
                if built:
                    tools.extend(built)
            except Exception as exc:
                print(f"[PluginManager] Failed to build plugin tools for {norm}: {exc}")
        return tools

    def get_agent_prompt_addenda(self, agent_name: str) -> str:
        norm = normalize_agent_key(agent_name)
        chunks = self._prompt_addenda.get(norm, [])
        return "\n".join(chunks).strip()

    def load_plugins(self, app: FastAPI) -> List[Dict[str, Any]]:
        """Discover and register all valid plugins across bundled and writable plugin directories."""
        self.reset()
        disable_flag = os.getenv("GM_ASSISTANT_DISABLE_PLUGINS", "").strip().lower()
        if disable_flag in ("1", "true", "yes", "on"):
            self._disabled = True
            self._loaded = True
            return []

        writable_dir = self.get_writable_plugins_dir().resolve()
        candidates: Dict[str, Tuple[Path, bool]] = {}
        for scan_dir in self._get_search_dirs():
            if not scan_dir.is_dir():
                continue
            is_writable = scan_dir.resolve() == writable_dir
            for child in sorted(scan_dir.iterdir(), key=lambda p: p.name.lower()):
                if not child.is_dir():
                    continue
                if child.name.startswith(".") or child.name.startswith("_") or child.name == "__pycache__":
                    continue
                if not (child / "plugin.py").is_file():
                    continue
                candidates[child.name] = (child, is_writable)

        for plugin_id in sorted(candidates.keys(), key=str.lower):
            child, is_writable = candidates[plugin_id]
            entry_file = child / "plugin.py"
            child_str = str(child.resolve())
            if child_str not in sys.path:
                sys.path.insert(0, child_str)

            try:
                mod_name = f"gm_plugin_{plugin_id}"
                spec = importlib.util.spec_from_file_location(mod_name, str(entry_file))
                if spec is None or spec.loader is None:
                    raise ImportError(f"Could not build module spec for {entry_file}")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                register_fn = getattr(module, "register", None)
                if not callable(register_fn):
                    raise AttributeError(f"Plugin '{plugin_id}' plugin.py must define register(context).")

                context = PluginContext(app=app, manager=self, plugin_id=plugin_id, plugin_dir=child)
                register_fn(context)
                if plugin_id not in self._metadata:
                    context.register_metadata(name=plugin_id, version="1.0.0")
                self._metadata[plugin_id]["removable"] = is_writable
                self._metadata[plugin_id]["source_dir"] = child_str
            except Exception as exc:
                print(f"[PluginManager] Failed to load plugin '{plugin_id}': {exc}")
                self._errors.append({"id": plugin_id, "error": str(exc)})

        self._loaded = True
        return self.list_plugins()


plugin_manager = PluginManager()
