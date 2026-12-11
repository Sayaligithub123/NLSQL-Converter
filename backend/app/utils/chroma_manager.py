import os
import logging
from typing import List, Dict, Any

from chromadb import PersistentClient
from chromadb.api.types import Document, Embedding

logger = logging.getLogger("nlsql.chroma_manager")

# Base directory for all Chroma collections – keep it inside the project root.
_CHROMA_ROOT = os.getenv("CHROMA_DB_PATH", "./chroma_db")

# Ensure the directory exists.
os.makedirs(_CHROMA_ROOT, exist_ok=True)


def _collection_name(user_id: str, connection_id: str) -> str:
    """Return a deterministic collection name that isolates one user's connection.

    The name is safe for Chroma (alphanumeric + underscores).
    """
    safe_user = user_id.replace("-", "_")
    safe_conn = connection_id.replace("-", "_")
    return f"{safe_user}__{safe_conn}"


def get_client() -> PersistentClient:
    """Create (or reuse) a persistent Chroma client.

    The client is cheap to instantiate; we keep a module‑level singleton.
    """
    return PersistentClient(path=_CHROMA_ROOT)


def get_collection(user_id: str, connection_id: str):
    """Retrieve (or create) the Chroma collection for a user/connection pair.

    The collection stores one document per table – the document text is the
    compact schema snippet produced by ``schema_inspector.get_schema``.
    """
    client = get_client()
    name = _collection_name(user_id, connection_id)
    if name in client.list_collections():
        return client.get_collection(name)
    # Create a new empty collection with default embedding function (sentence‑transformers).
    return client.create_collection(name)


def index_schema(
    user_id: str,
    connection_id: str,
    schema_dict: Dict[str, Any],
) -> None:
    """Index the supplied ``schema_dict`` (output of ``get_schema``) into Chroma.

    Each table becomes a separate document so that retrieval can focus on the
    relevant tables only.
    """
    collection = get_collection(user_id, connection_id)
    # Remove previous entries to avoid stale data.
    try:
        collection.delete(ids=collection.get(ids=None)["ids"])
    except Exception:
        # Collection may be empty – ignore.
        pass

    documents: List[Document] = []
    ids: List[str] = []
    metadatas: List[Dict] = []
    for table_name, cols in schema_dict.get("tables", {}).items():
        lines = [f"Table `{table_name}`:"]
        for c in cols:
            pk = " [PK]" if c.get("key") == "PRI" else ""
            fk = " [FK]" if c.get("key") == "MUL" else ""
            nullable = " NOT NULL" if not c.get("nullable", True) else ""
            lines.append(
                f"- {c['column']} ({c['type']}){pk}{fk}{nullable}"
            )
        doc_text = "\n".join(lines)
        documents.append(doc_text)
        ids.append(f"{connection_id}__{table_name}")
        metadatas.append({"table": table_name})

    if documents:
        collection.add(documents=documents, ids=ids, metadatas=metadatas)
        logger.info(
            "Indexed %d tables for user %s connection %s", len(documents), user_id, connection_id
        )


def retrieve_schema_chunks(
    user_id: str, connection_id: str, query: str, top_k: int = 5
) -> List[str]:
    """Retrieve the most relevant schema documents for ``query``.

    Returns a list of document texts (compact table definitions). If the collection
    does not exist or is empty, an empty list is returned.
    """
    collection = get_collection(user_id, connection_id)
    try:
        results = collection.query(
            query_texts=[query],
            n_results=top_k,
        )
    except Exception as exc:
        logger.warning("Chroma query failed: %s", exc)
        return []
    # ``results['documents']`` is a list of lists (one list per query).
    docs = results.get("documents", [[]])[0]
    return docs
