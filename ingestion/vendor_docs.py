"""CLI module for ingesting vendor documentation into ChromaDB.

Usage:
    python -m ingestion.vendor_docs --universe legacy
"""

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

import requests

from agent.config import load_config, get_universe_config

_BINARY_TEXT_EXTRACTORS = {".pdf", ".docx"}


def _extract_text(filepath: Path) -> str:
    """Extract text from a file, handling PDF and DOCX binary formats."""
    suffix = filepath.suffix.lower()

    if suffix == ".pdf":
        try:
            import pypdf
        except ImportError:
            print(f"  SKIP {filepath.name}: pypdf not installed (pip install pypdf)")
            return ""
        reader = pypdf.PdfReader(str(filepath))
        pages = []
        for page in reader.pages:
            text = page.extract_text()
            if text:
                pages.append(text)
        return "\n\n".join(pages)

    if suffix == ".docx":
        try:
            import docx
        except ImportError:
            print(f"  SKIP {filepath.name}: python-docx not installed (pip install python-docx)")
            return ""
        doc = docx.Document(str(filepath))
        return "\n\n".join(para.text for para in doc.paragraphs if para.text.strip())

    return filepath.read_text(encoding="utf-8", errors="replace")


def _chunk_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    """Split text into chunks by approximate token count (whitespace-split)."""
    words = text.split()
    chunks = []
    start = 0
    while start < len(words):
        end = start + chunk_size
        chunk = " ".join(words[start:end])
        if chunk.strip():
            chunks.append(chunk)
        start += chunk_size - overlap
    return chunks


def ingest(universe: str) -> None:
    cfg = load_config()
    univ_cfg = get_universe_config(universe, cfg)
    embedder_cfg = cfg.get("embedder", {})

    vd_cfg = univ_cfg.get("vendor_docs", {})
    if not vd_cfg:
        print(f"No vendor_docs config for universe '{universe}'. Add it to config.yaml.")
        sys.exit(1)
    collection_name = vd_cfg.get("collection")
    if not collection_name:
        print(f"No vendor_docs.collection configured for universe '{universe}'.")
        sys.exit(1)
    ingest_path_str = vd_cfg.get("ingest_path")
    if not ingest_path_str:
        print(f"No vendor_docs.ingest_path configured for universe '{universe}'.")
        sys.exit(1)
    ingest_path = Path(ingest_path_str)
    chunk_size = vd_cfg.get("chunk_size_tokens", 500)
    chunk_overlap = vd_cfg.get("chunk_overlap_tokens", 50)
    include_exts = set(vd_cfg.get("include_extensions", [".txt", ".md"]))

    embedder_endpoint = embedder_cfg.get("endpoint", "http://127.0.0.1:8081")
    doc_prefix = embedder_cfg.get("document_prefix", "search_document: ")

    if not ingest_path.exists():
        print(f"Ingest path does not exist: {ingest_path}")
        sys.exit(1)

    # Collect files
    files = [
        f for f in ingest_path.rglob("*")
        if f.is_file() and f.suffix.lower() in include_exts
    ]
    if not files:
        print(f"No matching files found in {ingest_path}")
        sys.exit(0)

    print(f"Found {len(files)} file(s) to ingest into '{collection_name}'")

    import chromadb
    chroma_endpoint = cfg.get("vector_store", {}).get("endpoint", "http://127.0.0.1:8000")
    parsed = urlparse(chroma_endpoint)
    chroma_host = parsed.hostname or "127.0.0.1"
    chroma_port = parsed.port or 8000
    client = chromadb.HttpClient(host=chroma_host, port=chroma_port)
    collection = client.get_or_create_collection(collection_name)

    total_chunks = 0
    for filepath in files:
        try:
            text = _extract_text(filepath)
        except Exception as e:
            print(f"  SKIP {filepath.name}: {e}")
            continue

        if not text.strip():
            print(f"  SKIP {filepath.name}: no extractable text")
            continue

        chunks = _chunk_text(text, chunk_size, chunk_overlap)
        if not chunks:
            continue

        for i, chunk in enumerate(chunks):
            doc_id = f"vd-{filepath.stem}-{i}"
            try:
                resp = requests.post(
                    f"{embedder_endpoint}/embedding",
                    json={"content": f"{doc_prefix}{chunk}"},
                    timeout=30,
                )
                resp.raise_for_status()
                embedding = resp.json().get("embedding", [])
            except Exception as e:
                print(f"  Embedding failed for {doc_id}: {e}")
                continue

            collection.upsert(
                ids=[doc_id],
                documents=[chunk],
                embeddings=[embedding] if embedding else None,
                metadatas=[{
                    "source": filepath.name,
                    "chunk_index": i,
                    "universe": universe,
                    "collection": collection_name,
                }],
            )
            total_chunks += 1

        print(f"  {filepath.name}: {len(chunks)} chunk(s)")

    print(f"Done. Upserted {total_chunks} chunk(s) into '{collection_name}'.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest vendor docs into ChromaDB")
    parser.add_argument("--universe", required=True, help="Universe name (e.g. legacy, new)")
    args = parser.parse_args()
    ingest(args.universe)


if __name__ == "__main__":
    main()
