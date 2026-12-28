"""Single-instance IPC coordinator for FoldPDF.

When Windows Explorer invokes the context menu on N selected files, it may launch
N separate FoldPDF processes almost simultaneously. This module elects a single
primary instance and forwards file paths from secondary processes to the primary
instance's local HTTP endpoint, so all selected files land in one merge list
without spawning multiple windows.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Optional, Sequence

from .packaged import data_dir, is_store_app

if sys.platform != "win32":
    import fcntl
else:
    fcntl = None  # type: ignore[assignment]

ERROR_ALREADY_EXISTS = 183
DEFAULT_MUTEX_NAME = "Local\\FoldPDF_SingleInstance_v1"
STORE_MUTEX_NAME = "Local\\FoldPDF_Store_SingleInstance_v1"  # Both editions may be installed


def get_runtime_dir() -> Path:
    """Return user-local runtime directory for instance state and logs."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        d = data_dir() or base / "FoldPDF"
    elif sys.platform == "darwin":
        d = Path.home() / "Library" / "Application Support" / "FoldPDF"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
        d = base / "foldpdf"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_instance_file(runtime_dir: Optional[Path] = None) -> Path:
    return (runtime_dir or get_runtime_dir()) / "instance.json"


def get_lock_file(runtime_dir: Optional[Path] = None) -> Path:
    return (runtime_dir or get_runtime_dir()) / "startup.lock"


def get_primary_lock_file(runtime_dir: Optional[Path] = None) -> Path:
    return (runtime_dir or get_runtime_dir()) / "primary.lock"


def write_instance_info(port: int, token: str, runtime_dir: Optional[Path] = None) -> Path:
    path = get_instance_file(runtime_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "pid": os.getpid(),
        "port": int(port),
        "token": token,
        "started_at": time.time(),
    }
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(path)
    return path


def read_instance_info(runtime_dir: Optional[Path] = None) -> Optional[dict]:
    path = get_instance_file(runtime_dir)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "port" in data and "token" in data:
            return data
    except Exception:
        return None
    return None


def clear_instance_info(expected_pid: Optional[int] = None, runtime_dir: Optional[Path] = None) -> None:
    path = get_instance_file(runtime_dir)
    if not path.is_file():
        return
    try:
        if expected_pid is not None:
            info = read_instance_info(runtime_dir)
            if info and info.get("pid") != expected_pid:
                return
        path.unlink(missing_ok=True)
    except Exception:
        pass


def _allow_set_foreground_window(target_pid: Optional[int]) -> None:
    """Grant the existing primary FoldPDF process Windows foreground rights before IPC handoff."""
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.AllowSetForegroundWindow.argtypes = [ctypes.c_uint32]
        user32.AllowSetForegroundWindow.restype = ctypes.c_bool
        asfw_any = 0xFFFFFFFF
        if target_pid and int(target_pid) > 0:
            if user32.AllowSetForegroundWindow(int(target_pid)):
                return
        user32.AllowSetForegroundWindow(asfw_any)
    except Exception:
        pass


def send_to_running_instance(
    mode: str,
    paths: Sequence[str],
    *,
    runtime_dir: Optional[Path] = None,
    timeout: float = 2.0,
    request_id: str = "",
) -> bool:
    """Try forwarding paths ('open', 'merge', or 'activate') to an already-running FoldPDF instance.

    With a request_id the same hand-over can be sent again: the instance acts on it once.
    """
    info = read_instance_info(runtime_dir)
    if not info:
        return False

    # Because this secondary process was just launched by Explorer, grant foreground rights first
    _allow_set_foreground_window(info.get("pid"))

    resolved_paths = [str(Path(p).resolve()) for p in paths if p]
    effective_mode = mode if resolved_paths else "activate"
    url = f"http://127.0.0.1:{info['port']}/api/ipc/enqueue"
    body = json.dumps({"mode": effective_mode, "paths": resolved_paths, "request_id": request_id}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-FoldPDF-Token": str(info["token"]),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def try_forward_with_retry(
    mode: str,
    paths: Sequence[str],
    *,
    runtime_dir: Optional[Path] = None,
    wait_seconds: float = 15.0,
    stop_if_no_lock: bool = False,
) -> bool:
    """Attempt forwarding to an existing or concurrently-starting primary instance.

    When called by a secondary process that already lost single-instance election,
    `stop_if_no_lock` should be False so it waits patiently through Windows cold start
    until the primary process writes `instance.json` and accepts connections.
    """
    # Several large files opened together can take longer than one wait. Without the id every retry
    # opened the file again, even after its tab was closed.
    request_id = uuid.uuid4().hex
    if send_to_running_instance(mode, paths, runtime_dir=runtime_dir, timeout=5.0, request_id=request_id):
        return True

    lock_path = get_lock_file(runtime_dir)
    deadline = time.time() + max(0.0, float(wait_seconds))
    while time.time() < deadline:
        if send_to_running_instance(mode, paths, runtime_dir=runtime_dir, timeout=5.0, request_id=request_id):
            return True
        if stop_if_no_lock and not lock_path.exists():
            break
        time.sleep(0.15)
    return False


class SingleInstanceGuard:
    """OS-kernel persistent single-instance guard held for the primary process lifetime.

    - Windows (default): Named Win32 Mutex (`CreateMutexW`), atomically created and
      automatically released by the OS kernel even on abrupt termination.
    - POSIX or isolated test `runtime_dir`: Non-blocking `flock` / file lock.
    """

    def __init__(
        self,
        *,
        runtime_dir: Optional[Path] = None,
        mutex_name: Optional[str] = None,
    ) -> None:
        self.runtime_dir = runtime_dir
        self.mutex_name = mutex_name or (STORE_MUTEX_NAME if is_store_app() else DEFAULT_MUTEX_NAME)
        self._acquired = False
        self._mutex_handle: Optional[int] = None
        self._lock_fd: Optional[int] = None

    @property
    def acquired(self) -> bool:
        return self._acquired

    def acquire(self) -> bool:
        if self._acquired:
            return True

        # Production Windows path: kernel-level named mutex (zero stale locks, atomic across processes)
        if sys.platform == "win32" and self.runtime_dir is None:
            try:
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
                kernel32.CreateMutexW.restype = ctypes.c_void_p
                handle = kernel32.CreateMutexW(None, False, self.mutex_name)
                err = ctypes.get_last_error()
                if not handle:
                    return True  # Degrade gracefully if mutex API unavailable
                if err == ERROR_ALREADY_EXISTS:
                    kernel32.CloseHandle(handle)
                    return False
                self._mutex_handle = int(handle)
                self._acquired = True
                return True
            except Exception:
                return True

        # Windows with isolated runtime_dir (tests) or POSIX: kernel file lock
        lock_path = get_primary_lock_file(self.runtime_dir)
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            import msvcrt

            fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR)
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                self._lock_fd = fd
                self._acquired = True
                return True
            except OSError:
                os.close(fd)
                return False

        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR)
        try:
            assert fcntl is not None
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.ftruncate(fd, 0)
            os.write(fd, str(os.getpid()).encode("ascii"))
            self._lock_fd = fd
            self._acquired = True
            return True
        except OSError:
            os.close(fd)
            return False

    def release(self) -> None:
        if not self._acquired:
            return
        if self._mutex_handle is not None and sys.platform == "win32":
            try:
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.ReleaseMutex(self._mutex_handle)
                kernel32.CloseHandle(self._mutex_handle)
            except Exception:
                pass
            self._mutex_handle = None
        if self._lock_fd is not None:
            try:
                if sys.platform == "win32":
                    import msvcrt

                    os.lseek(self._lock_fd, 0, os.SEEK_SET)
                    msvcrt.locking(self._lock_fd, msvcrt.LK_UNLCK, 1)
                elif fcntl is not None:
                    fcntl.flock(self._lock_fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(self._lock_fd)
            except OSError:
                pass
            self._lock_fd = None
        self._acquired = False


class StartupElectionLock:
    """Lightweight cross-platform lock kept for backwards compatibility with earlier tests."""

    def __init__(self, runtime_dir: Optional[Path] = None) -> None:
        self.lock_path = get_lock_file(runtime_dir)
        self._acquired = False

    def acquire(self) -> bool:
        try:
            if self.lock_path.exists():
                age = time.time() - self.lock_path.stat().st_mtime
                if age > 15.0:
                    self.lock_path.unlink(missing_ok=True)
        except OSError:
            pass

        try:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(str(os.getpid()))
            self._acquired = True
            return True
        except FileExistsError:
            return False
        except OSError:
            return True

    def release(self) -> None:
        if self._acquired:
            try:
                self.lock_path.unlink(missing_ok=True)
            except OSError:
                pass
            self._acquired = False
