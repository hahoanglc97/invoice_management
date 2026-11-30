import hashlib
import os
import re
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

MAX_ORIGINAL_BYTES = 12 * 1024 * 1024
STORAGE_AREAS = ("originals", "temporary", "derivatives")


class StorageError(ValueError):
    pass


class OriginalStorage:
    def __init__(self, root: Path):
        self.root = root

    def check(self) -> None:
        for name in STORAGE_AREAS:
            directory = self.root / name
            if directory.is_symlink() or not directory.is_dir():
                raise StorageError("Missing private storage directory")
            with tempfile.TemporaryFile(dir=directory):
                pass

    def path_for(self, digest: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise StorageError("Invalid storage key")
        return self.root / "originals" / digest[:2] / digest

    @contextmanager
    def _original_shard(self, path: Path, *, create: bool = False):
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        originals = os.open(self.root / "originals", flags)
        try:
            if create:
                try:
                    os.mkdir(path.parent.name, mode=0o700, dir_fd=originals)
                except FileExistsError:
                    pass
            shard = os.open(path.parent.name, flags, dir_fd=originals)
            try:
                yield originals, shard
            finally:
                os.close(shard)
        finally:
            os.close(originals)

    def open_original(self, digest: str) -> BinaryIO:
        path = self.path_for(digest)
        with self._original_shard(path) as (_, shard):
            descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=shard)
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            os.close(descriptor)
            raise StorageError("Original is not a regular file")
        return os.fdopen(descriptor, "rb")

    def store_original(self, source: BinaryIO) -> str:
        digest = hashlib.sha256()
        size = 0
        temporary = self.root / "temporary"
        with tempfile.NamedTemporaryFile(dir=temporary) as staged:
            while chunk := source.read(64 * 1024):
                size += len(chunk)
                if size > MAX_ORIGINAL_BYTES:
                    raise StorageError("Original exceeds the byte limit")
                digest.update(chunk)
                staged.write(chunk)
            if size == 0:
                raise StorageError("Original is empty")
            staged.flush()
            os.fchmod(staged.fileno(), 0o400)
            os.fsync(staged.fileno())

            key = digest.hexdigest()
            destination = self.path_for(key)
            with self._original_shard(destination, create=True) as (originals, shard):
                try:
                    os.link(staged.name, key, dst_dir_fd=shard)
                except FileExistsError:
                    with self.open_original(key) as existing:
                        if hashlib.file_digest(existing, "sha256").hexdigest() != key:
                            raise StorageError("Existing original does not match its key") from None
                os.fsync(shard)
                os.fsync(originals)
        return key
