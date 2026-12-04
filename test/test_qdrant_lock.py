"""A locked embedded database must never look like an empty retrieval result."""
from unittest.mock import patch

import pytest

from embedding.vector_store import LegalVectorStore

pytestmark = pytest.mark.req("NFR5.2")


def test_embedded_lock_explains_server_migration_and_keeps_cause(tmp_path):
    original = RuntimeError("Storage folder is already accessed by another instance of Qdrant client.")
    with patch("embedding.vector_store.QdrantClient", side_effect=original):
        with pytest.raises(RuntimeError, match="QDRANT_EMBEDDED_LOCKED") as caught:
            LegalVectorStore(storage_path=str(tmp_path / "store"))
    assert caught.value.__cause__ is original
    assert "QDRANT_URL" in str(caught.value)


def test_other_client_errors_are_not_reclassified_as_lock(tmp_path):
    original = RuntimeError("corrupted collection")
    with patch("embedding.vector_store.QdrantClient", side_effect=original):
        with pytest.raises(RuntimeError) as caught:
            LegalVectorStore(storage_path=str(tmp_path / "store"))
    assert caught.value is original


def test_real_embedded_lock_does_not_delete_or_replace_storage(tmp_path):
    storage = str(tmp_path / "store")
    first = LegalVectorStore(storage_path=storage, dimension=2, create_if_missing=True)
    try:
        with pytest.raises(RuntimeError, match="QDRANT_EMBEDDED_LOCKED"):
            LegalVectorStore(storage_path=storage, dimension=2)
        assert first.client.collection_exists(first.collection_name)
    finally:
        first.client.close()
    reopened = LegalVectorStore(storage_path=storage, dimension=2)
    reopened.client.close()
