import os
import chromadb
from pypdf import PdfReader
from typing import List, Dict, Any

from services.app_paths import get_app_paths

class RAGService:
    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or get_app_paths().chroma_dir
        os.makedirs(self.db_path, exist_ok=True)
        # Initialize chroma client. Uses ONNX runtime for local embeddings by default.
        self.client = chromadb.PersistentClient(path=self.db_path)

    def _get_collection_name(self, campaign_id: str) -> str:
        # Chroma collection names must be valid identifiers
        clean_id = str(campaign_id).replace("-", "_")
        return f"campaign_{clean_id}"

    def ingest_pdf(self, file_path: str, campaign_id: str) -> int:
        """Parses a PDF, chunks text, and embeds it into the campaign's Chroma collection."""
        reader = PdfReader(file_path)
        text_chunks = []
        metadatas = []
        ids = []

        # Simple chunking by page for rulebooks (could be refined to semantic chunking later)
        for i, page in enumerate(reader.pages):
            text = page.extract_text()
            if text and len(text.strip()) > 50:
                # Basic cleanup
                clean_text = text.replace("\n", " ").replace("  ", " ").strip()
                
                # Split large pages into ~1000 character chunks to avoid token bloat
                chunk_size = 1000
                for j in range(0, len(clean_text), chunk_size):
                    chunk = clean_text[j:j+chunk_size]
                    if len(chunk) > 50:
                        chunk_id = f"page_{i+1}_chunk_{j}"
                        text_chunks.append(chunk)
                        metadatas.append({"source": os.path.basename(file_path), "page": i+1})
                        ids.append(chunk_id)

        if not text_chunks:
            return 0

        # Get or create collection
        collection_name = self._get_collection_name(campaign_id)
        collection = self.client.get_or_create_collection(name=collection_name)

        # Upsert into Chroma (automatically embeds using all-MiniLM-L6-v2)
        # Batching helps with large documents
        batch_size = 100
        for i in range(0, len(text_chunks), batch_size):
            collection.upsert(
                documents=text_chunks[i:i+batch_size],
                metadatas=metadatas[i:i+batch_size],
                ids=ids[i:i+batch_size]
            )

        return len(text_chunks)

    def ingest_rulebook_sections(self, sections: List[Dict[str, Any]], campaign_id: str, rulebook_title: str, system: str = "Universal") -> int:
        """Chunks structured rulebook sections (chapter, section, content) and embeds them into Chroma with citation metadata."""
        if not sections:
            return 0

        text_chunks = []
        metadatas = []
        ids = []

        import re
        import hashlib
        safe_title = re.sub(r'[^a-zA-Z0-9_]', '_', rulebook_title)[:24]
        title_hash = hashlib.sha256((rulebook_title or "").strip().lower().encode("utf-8")).hexdigest()[:8]

        for sec_idx, sec in enumerate(sections):
            ch_title = sec.get("chapter_title", "General") or "General"
            sec_title = sec.get("section_title", "General") or "General"
            raw_content = sec.get("content", "").strip()
            if not raw_content:
                continue

            # Break large section contents into ~900-character chunks prioritizing paragraph boundaries
            paragraphs = raw_content.split("\n\n")
            current_chunk = ""
            chunk_num = 0

            for para in paragraphs:
                para_clean = para.strip()
                if not para_clean:
                    continue
                if len(current_chunk) + len(para_clean) < 900:
                    current_chunk += ("\n\n" + para_clean if current_chunk else para_clean)
                else:
                    if current_chunk:
                        chunk_id = f"rb_{safe_title}_{title_hash}_s{sec_idx}_c{chunk_num}"
                        text_chunks.append(current_chunk)
                        metadatas.append({
                            "source": rulebook_title,
                            "system": system,
                            "chapter": ch_title,
                            "section": sec_title,
                            "citation": f"{rulebook_title} | {ch_title} > {sec_title}"
                        })
                        ids.append(chunk_id)
                        chunk_num += 1
                    current_chunk = para_clean

            if current_chunk:
                chunk_id = f"rb_{safe_title}_{title_hash}_s{sec_idx}_c{chunk_num}"
                text_chunks.append(current_chunk)
                metadatas.append({
                    "source": rulebook_title,
                    "system": system,
                    "chapter": ch_title,
                    "section": sec_title,
                    "citation": f"{rulebook_title} | {ch_title} > {sec_title}"
                })
                ids.append(chunk_id)

        if not text_chunks:
            return 0

        collection_name = self._get_collection_name(campaign_id)
        collection = self.client.get_or_create_collection(name=collection_name)

        batch_size = 100
        for i in range(0, len(text_chunks), batch_size):
            collection.upsert(
                documents=text_chunks[i:i+batch_size],
                metadatas=metadatas[i:i+batch_size],
                ids=ids[i:i+batch_size]
            )

        return len(text_chunks)

    def delete_rulebook_vectors(self, campaign_id: str, rulebook_title: str) -> bool:
        """Removes all indexed chunks associated with a specific rulebook title from the Chroma vector collection."""
        collection_name = self._get_collection_name(campaign_id)
        try:
            collection = self.client.get_collection(name=collection_name)
            collection.delete(where={"source": rulebook_title})
            return True
        except Exception as e:
            print(f"[RAGService] Note deleting vectors for '{rulebook_title}': {e}")
            return False

    def query_rules(self, query: str, campaign_id: str, n_results: int = 3, system_filter: str = None) -> str:
        """Queries the campaign's specific knowledge base for relevant rules with official citation breadcrumbs."""
        collection_name = self._get_collection_name(campaign_id)
        
        try:
            collection = self.client.get_collection(name=collection_name)
        except Exception:
            # Collection doesn't exist, meaning no rules have been uploaded yet.
            return ""

        norm_filter = system_filter
        if system_filter:
            sf_low = system_filter.lower()
            if "5.5" in sf_low or "2024" in sf_low:
                norm_filter = "D&D 5.5e"
            elif "2014" in sf_low or ("5e" in sf_low and "5.5" not in sf_low):
                norm_filter = "D&D 5e"

        query_kwargs = {
            "query_texts": [query],
            "n_results": n_results
        }
        if norm_filter:
            query_kwargs["where"] = {"system": norm_filter}

        try:
            results = collection.query(**query_kwargs)
        except Exception:
            results = None

        documents = results.get("documents", [[]])[0] if results else []

        # Fallback to unfiltered query if system-filtered query yielded 0 documents
        if not documents and norm_filter:
            try:
                unfiltered_kwargs = {
                    "query_texts": [query],
                    "n_results": n_results
                }
                results = collection.query(**unfiltered_kwargs)
                documents = results.get("documents", [[]])[0] if results else []
            except Exception:
                documents = []

        metadatas = results.get("metadatas", [[]])[0] if results and results.get("metadatas") else []
        distances = results.get("distances", [[]])[0] if results and results.get("distances") else []
        
        if not documents:
            return ""

        # Filter out chunks that exceed relevance distance threshold
        relevant_docs = []
        for i, doc in enumerate(documents):
            dist = distances[i] if i < len(distances) else 0.0
            if dist <= 1.35:
                meta = metadatas[i] if i < len(metadatas) and metadatas[i] else {}
                citation = meta.get("citation") or meta.get("source") or f"Rule Segment {i+1}"
                relevant_docs.append(f"[{citation}]:\n{doc}\n\n")

        if not relevant_docs:
            return ""

        # Format retrieved chunks with authoritative citations
        formatted_context = "--- OFFICIAL RULES & COMPENDIUM CITATIONS ---\n" + "".join(relevant_docs) + "--------------------------------------------\n"

        return formatted_context

rag_service = RAGService()

