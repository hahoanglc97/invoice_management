import hashlib
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import pytest

from app.core.storage import MAX_ORIGINAL_BYTES, STORAGE_AREAS, OriginalStorage, StorageError


def prepared_storage(root):
    for name in STORAGE_AREAS:
        (root / name).mkdir()
    return OriginalStorage(root)


def test_preserves_bytes_and_deduplicates_concurrent_writes(tmp_path):
    store = prepared_storage(tmp_path)
    payload = b"synthetic original bytes"
    expected = hashlib.sha256(payload).hexdigest()
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: store.store_original(BytesIO(payload)), range(8)))
    assert results == [expected] * 8
    with store.open_original(expected) as original:
        assert original.read() == payload
    assert list((tmp_path / "temporary").iterdir()) == []


def test_rejects_invalid_keys_oversized_and_empty_inputs(tmp_path):
    store = prepared_storage(tmp_path)
    for value in ("../temporary/payload", "A" * 64, "abc"):
        with pytest.raises(StorageError):
            store.open_original(value)
    for value in (b"", b"x" * (MAX_ORIGINAL_BYTES + 1)):
        with pytest.raises(StorageError):
            store.store_original(BytesIO(value))
    assert not list((tmp_path / "originals").iterdir())
    assert not list((tmp_path / "temporary").iterdir())


def test_readiness_requires_private_directories(tmp_path):
    store = prepared_storage(tmp_path)
    store.check()
    (tmp_path / "derivatives").rmdir()
    (tmp_path / "derivatives").symlink_to(tmp_path / "temporary")
    with pytest.raises(StorageError):
        store.check()


def test_rejects_symlink_shard(tmp_path):
    store = prepared_storage(tmp_path)
    source = b"outside the original store"
    key = hashlib.sha256(source).hexdigest()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / key).write_bytes(source)
    (tmp_path / "originals" / key[:2]).symlink_to(outside)
    with pytest.raises(OSError):
        store.open_original(key)
    with pytest.raises(OSError):
        store.store_original(BytesIO(source))
    assert (outside / key).read_bytes() == source
