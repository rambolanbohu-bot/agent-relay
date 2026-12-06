"""Atomic JSON files that survive Windows file locking.

The pattern is the one pip and other mature tools use for state files on Windows: write a
UNIQUE temporary file next to the target (never a shared "<name>.tmp"), flush + fsync,
close it, then os.replace(); retry the replace for a bounded time when Windows reports the
target or the temporary file as in use (WinError 5 / 32: antivirus, indexer, backup tools
or another reader holding a handle). A final failure removes the temporary file and raises
StorageError; the previous file stays intact. Retrying here only retries a local file
rename, never a message send."""
import json
import os
import tempfile
import time

RETRY_S = (0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 0.5, 0.75, 1.0, 1.0, 1.5)   # about 6 s in total


class StorageError(OSError):
    pass


def _transient(error):
    return isinstance(error, PermissionError) or getattr(error, "winerror", None) in (5, 32, 33)


def replace(src, dst, sleep=time.sleep):
    for i, pause in enumerate(RETRY_S + (None,)):
        try:
            os.replace(src, dst)
            return i
        except OSError as error:
            if pause is None or not _transient(error):
                raise
            sleep(pause)


def write_json(path, obj, indent=1):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=indent)
            f.flush()
            os.fsync(f.fileno())
        replace(tmp, path)
    except BaseException as error:
        try:
            os.remove(tmp)
        except OSError:
            pass
        if isinstance(error, OSError) and not isinstance(error, StorageError):
            raise StorageError("could not save %s: %s" % (os.path.basename(path), error)) from error
        raise


def read_json(path):
    """Read with the same bounded retry (a reader can also meet a file being replaced)."""
    for pause in RETRY_S + (None,):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except OSError as error:
            if pause is None or not _transient(error):
                raise
            time.sleep(pause)
