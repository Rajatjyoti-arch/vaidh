"""What Windows does differently from Linux and macOS: locking a file, and deleting one that somebody still reads."""

import os
import time
from pathlib import Path
from typing import IO

try:
    import fcntl
except ImportError:
    fcntl = None
    import msvcrt

_FAR = 2**30  # Windows locks single bytes, and nobody can read a locked one, so the lock sits far behind the text


def lock(handle: IO) -> None:
    """Wait until this process alone may use the file. Closing the file ends the lock."""
    if fcntl:
        fcntl.flock(handle, fcntl.LOCK_EX)
        return
    number = handle.fileno()
    here = os.lseek(number, 0, os.SEEK_CUR)
    os.lseek(number, _FAR, os.SEEK_SET)
    while True:
        try:
            msvcrt.locking(number, msvcrt.LK_NBLCK, 1)
            break
        except OSError:
            time.sleep(0.01)
    os.lseek(number, here, os.SEEK_SET)


def delete(path: Path, patience: float = 5.0) -> None:
    """Delete a file, if it is there. Windows refuses while another reader has it open, so wait for readers to finish."""
    end = time.monotonic() + patience
    while True:
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            if os.name != "nt" or time.monotonic() > end:
                raise
            time.sleep(0.02)
