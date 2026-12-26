r"""Build (or rebuild) the knowledge base. Wipes the Chroma collection and indexes the three clinic documents.
    cd backend && .venv\Scripts\python scripts\build_index.py
Run it again whenever a document or EMBEDDING_MODEL changes. The app never builds the index itself."""
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
warnings.filterwarnings("ignore")

from app import config, rag  # noqa: E402  (loads .env)


def main() -> None:
    print(f"Documents : {config.DOCS_DIR}")
    print(f"Embeddings: {config.embedding_model()} (local)")
    print(f"Chroma    : {config.CHROMA_DIR}")
    chunks = rag.build_index()
    per_file = {}
    for c in chunks:
        per_file[c.metadata["source"]] = per_file.get(c.metadata["source"], 0) + 1
    print(f"\nIndexed {len(chunks)} chunks: " + ", ".join(f"{k} {v}" for k, v in per_file.items()))
    longest = max(chunks, key=lambda c: len(c.page_content))
    print(f"Longest chunk: {len(longest.page_content)} characters ({longest.metadata['chunk_id']})")
    split = [c for c in chunks if not c.metadata["chunk_id"].endswith("::0")]
    print(f"Chunks from sections that had to be split further: {len(split)}")
    step = max(1, len(chunks) // 4)
    for c in chunks[::step][:4]:
        print("\n--- sample chunk ---")
        print(c.metadata)
        print(c.page_content[:260] + ("..." if len(c.page_content) > 260 else ""))


if __name__ == "__main__":
    main()
