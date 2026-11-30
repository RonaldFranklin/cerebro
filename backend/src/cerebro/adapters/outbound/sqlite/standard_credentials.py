"""Whether a state database holds agent token records, without touching it (ADR-0032).

SQLite creates journal files beside a database in WAL mode even when it is opened read only. So the database and its
write-ahead log are copied to a private temporary directory, which only reads the originals, and the copy is opened
with ``mode=ro``: never ``immutable``, which would ignore rows that are still in the log.
"""

import contextlib
import os
import sqlite3
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Final

from cerebro.adapters.outbound.sqlite._state_db import SCHEMA_VERSION

_MAX_BYTES: Final = 64 * 1024 * 1024


class UnreadableState(Exception):  # noqa: N818
    """The database cannot be judged. The message names no content."""


def _copy(source: Path, destination: Path, *, optional: bool = False) -> None:
    try:
        fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        if optional:
            return
        raise UnreadableState("it disappeared while being read") from None
    except OSError as error:
        raise UnreadableState(f"it cannot be opened ({error.strerror})") from None
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise UnreadableState("it is not a regular file")
        content = stream.read(_MAX_BYTES + 1)
    if len(content) > _MAX_BYTES:
        raise UnreadableState("it is too large to check")
    destination.write_bytes(content)


def _identity(path: Path) -> tuple[int, int, int] | None:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    return info.st_ino, info.st_size, info.st_mtime_ns


def has_token_records(database: Path) -> bool:
    """False when there is no database. Raises ``UnreadableState`` whenever the answer is in any doubt."""
    try:
        os.lstat(database)
    except FileNotFoundError:
        return False
    except OSError as error:
        raise UnreadableState(f"it cannot be inspected ({error.strerror})") from None
    log = Path(f"{database}-wal")
    try:
        workspace = TemporaryDirectory(prefix="cerebro-check-")
    except OSError as error:
        raise UnreadableState(f"no temporary directory can be used for the check ({error.strerror})") from None
    try:
        with workspace as directory:
            copy = Path(directory) / "state.sqlite"
            before = _identity(database), _identity(log)
            _copy(database, copy)
            _copy(log, Path(f"{copy}-wal"), optional=True)
            # A checkpoint between the two copies could move a row out of the log after the database was read.
            if (_identity(database), _identity(log)) != before:
                raise UnreadableState("it changed while being read: stop whatever else uses it")
            with contextlib.closing(sqlite3.connect(f"{copy.as_uri()}?mode=ro", uri=True)) as db:
                if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                    raise UnreadableState("it has an unknown schema version")
                return bool(db.execute("SELECT EXISTS (SELECT 1 FROM tokens)").fetchone()[0])
    except (sqlite3.Error, OSError) as error:
        raise UnreadableState(f"it cannot be read or copied ({type(error).__name__})") from None
