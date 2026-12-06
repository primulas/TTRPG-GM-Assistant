from abc import ABC, abstractmethod
from typing import Optional, Dict, Any

class BaseStorageProvider(ABC):
    """Abstract Base Class for pluggable TTRPG asset storage providers."""

    @abstractmethod
    def is_configured(self) -> bool:
        """Returns True if the provider has valid configuration to upload files."""
        pass

    @abstractmethod
    def upload_file(
        self,
        local_path: str,
        category: str,
        remote_filename: Optional[str] = None,
        content_type: Optional[str] = None
    ) -> str:
        """Uploads a local file into the category destination and returns a public URL.
        
        Args:
            local_path: Absolute path to the file on the local filesystem.
            category: One of 'creature_tokens', 'creature_art', 'maps', 'sounds'.
            remote_filename: Optional custom target filename. If None, derived from local_path.
            content_type: Optional explicit MIME type (e.g. 'image/png').
            
        Returns:
            The public URL (HTTPS or local static URL) to access the asset.
        """
        pass

    @abstractmethod
    def get_public_url(self, category: str, filename: str) -> str:
        """Resolves the direct public URL for a given category and filename."""
        pass

    @abstractmethod
    def delete_file_by_url(self, url: str) -> bool:
        """Deletes a file given its public URL or storage path. Returns True if deleted or successfully handled."""
        pass

    @abstractmethod
    def test_connection(self) -> Dict[str, Any]:
        """Tests write and read access to the destination storage.
        
        Returns:
            dict with 'success': bool, 'message': str, and optional 'details'.
        """
        pass
