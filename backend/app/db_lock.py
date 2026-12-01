"""Hold a process-wide ownership lock for the SQLite application's lifespan."""

import errno
import os
from contextlib import contextmanager
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl


@contextmanager
def lock_db(db_path: Path):
    resolved = db_path.resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    lock_path = resolved.with_name(f"{resolved.name}.fishcompass-lock")
    # Keep the sidecar after shutdown so every process locks the same file.
    with lock_path.open("a+b") as handle:
        try:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in {errno.EACCES, errno.EAGAIN}:
                raise
            raise RuntimeError(f"FishCompass database is already in use: {resolved}") from exc
        # Closing the handle releases the OS lock, including during startup failures.
        yield
