import os
import shutil
from typing import Optional, Dict, Any
from services.storage.base import BaseStorageProvider

class LocalStorageProvider(BaseStorageProvider):
    """Local disk storage provider serving assets via FastAPI /static mount."""

    def __init__(self, paths_config: Optional[Dict[str, str]] = None):
        from services.app_paths import BACKEND_DIR, get_app_paths
        self.backend_dir = BACKEND_DIR
        self.static_uploads_dir = get_app_paths().uploads_dir
        os.makedirs(self.static_uploads_dir, exist_ok=True)
        
        # Default category subfolders
        default_paths = {
            "creature_tokens": "",
            "creature_art": "",
            "maps": "maps",
            "sounds": "recordings"
        }
        self.paths = default_paths
        if paths_config:
            self.paths.update(paths_config)

    def is_configured(self) -> bool:
        return True

    def _get_target_folder(self, category: str) -> str:
        subfolder = self.paths.get(category, "")
        clean_subfolder = subfolder.strip("/\\")
        target_dir = os.path.join(self.static_uploads_dir, clean_subfolder) if clean_subfolder else self.static_uploads_dir
        os.makedirs(target_dir, exist_ok=True)
        return target_dir

    def upload_file(
        self,
        local_path: str,
        category: str,
        remote_filename: Optional[str] = None,
        content_type: Optional[str] = None
    ) -> str:
        if not os.path.exists(local_path):
            raise FileNotFoundError(f"Local source file not found at: {local_path}")

        target_dir = self._get_target_folder(category)
        filename = remote_filename or os.path.basename(local_path)
        dest_path = os.path.join(target_dir, filename)

        # Copy only if source and destination are different
        if os.path.abspath(local_path) != os.path.abspath(dest_path):
            shutil.copy2(local_path, dest_path)

        return self.get_public_url(category, filename)

    def get_public_url(self, category: str, filename: str) -> str:
        subfolder = self.paths.get(category, "").strip("/\\")
        if subfolder:
            return f"/static/uploads/{subfolder}/{filename}"
        return f"/static/uploads/{filename}"

    def delete_file_by_url(self, url: str) -> bool:
        if not url:
            return True
        try:
            clean_url = url.split("?")[0].replace("\\", "/")
            if "/static/uploads/" in clean_url:
                rel_upload = clean_url.split("/static/uploads/")[-1]
                full_path = os.path.join(self.static_uploads_dir, rel_upload)
                if os.path.exists(full_path) and os.path.isfile(full_path):
                    os.remove(full_path)
                    print(f"[LocalStorage] Deleted asset file: {full_path}")
            elif "/static/" in clean_url:
                rel_path = clean_url.split("/static/")[-1]
                full_path = os.path.join(self.backend_dir, "static", rel_path)
                if os.path.exists(full_path) and os.path.isfile(full_path):
                    os.remove(full_path)
                    print(f"[LocalStorage] Deleted asset file: {full_path}")
            return True
        except Exception as e:
            print(f"[LocalStorage] Error deleting file for url '{url}': {e}")
            return False

    def test_connection(self) -> Dict[str, Any]:
        test_file = os.path.join(self.static_uploads_dir, ".local_storage_probe")
        try:
            with open(test_file, "w") as f:
                f.write("ok")
            if os.path.exists(test_file):
                os.remove(test_file)
            return {
                "success": True,
                "message": "Local disk storage is ready and writeable.",
                "details": {"storage_dir": self.static_uploads_dir}
            }
        except Exception as e:
            return {
                "success": False,
                "message": f"Local storage write test failed: {str(e)}",
                "details": {}
            }
