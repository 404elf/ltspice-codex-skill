"""Fail-fast, process-shared write leases for one delivery's support folder."""
from __future__ import annotations

from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import uuid

LOCK_ENV = "LTSPICE_OUTPUT_LEASE"


class OutputBusyError(OSError):
    pass


@contextmanager
def output_lock(directory: Path, *, inherited: bool = False):
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / ".ltspice-output.lock"
    parent = None
    if inherited:
        try:
            token = json.loads(os.environ.get(LOCK_ENV, "{}"))
            # Windows venv launchers can insert an intermediate parent process.
            if (isinstance(token, dict) and token.get("directory") == str(directory)
                    and Path(token["owner"]).name == token["owner"]):
                parent = lock / token["owner"]
        except (ValueError, KeyError, TypeError):
            pass
    owner = lock / f"{os.getpid()}-{uuid.uuid4().hex}"
    try:
        if parent is None:
            lock.mkdir()
        elif not parent.is_file():
            raise FileExistsError("parent lease ended")
        owner.write_text(str(os.getpid()), encoding="ascii")
        if parent is not None and not parent.is_file():
            raise FileExistsError("parent lease ended")
    except (FileExistsError, FileNotFoundError) as exc:
        owner.unlink(missing_ok=True)
        raise OutputBusyError(
            f"OUTPUT_BUSY: {directory}; another writer owns {lock}. "
            "Retry after it exits. If a process was killed, verify all writers "
            "have stopped before removing the stale lock directory."
        ) from exc
    try:
        yield json.dumps({"directory": str(directory), "owner": owner.name, "pid": os.getpid()})
    finally:
        owner.unlink(missing_ok=True)
        # A child lease keeps the directory reserved if its parent is interrupted.
        try:
            lock.rmdir()
        except OSError as exc:
            if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST, errno.ENOENT):
                raise
