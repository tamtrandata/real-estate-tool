"""Coordinate database writers and publish a completed update atomically."""
from __future__ import annotations

import fcntl
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import db


class UpdateBusy(RuntimeError):
    pass


@contextmanager
def writer(path: Path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")
    with lock_path.open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise UpdateBusy("Một lượt cập nhật khác đang chạy.") from exc
        fd, name = tempfile.mkstemp(prefix=".nhafinder-", suffix=".duckdb", dir=path.parent)
        os.close(fd)
        temporary = Path(name)
        guard = None
        try:
            if path.exists():
                wal = path.with_name(path.name + '.wal')
                if wal.exists():
                    raise RuntimeError('Cơ sở dữ liệu còn WAL; hãy khôi phục và checkpoint trước khi cập nhật.')
                guard = db.connect(path, read_only=True)
                if wal.exists():
                    raise RuntimeError('Cơ sở dữ liệu còn WAL; hãy khôi phục và checkpoint trước khi cập nhật.')
                shutil.copyfile(path, temporary)
            else:
                temporary.unlink()
            con = db.connect(temporary)
            try:
                yield con
            finally:
                con.close()
            os.replace(temporary, path)
        finally:
            if guard is not None:
                guard.close()
            temporary.unlink(missing_ok=True)
            fcntl.flock(lock, fcntl.LOCK_UN)
