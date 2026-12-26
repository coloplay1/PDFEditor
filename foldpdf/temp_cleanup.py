"""Safe orphan temporary-directory detection and cleanup for FoldPDF.

Only touches FoldPDF-prefixed directories inside the system temp directory whose
owning process PID is confirmed dead (or unmarked legacy directories older than
the safety age threshold). Never modifies user files or recovery drafts.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Optional, Sequence

FOLDPDF_TEMP_PREFIXES: tuple[str, ...] = (
    "foldpdf_session_",
    "foldpdf_queue_",
    "foldpdf_batch_",
    "foldpdf_merge_",
    "foldpdf_exports_",
    "foldpdf_export_",
    "foldpdf_cmp_",
    "foldpdf_tool_",
    "foldpdf_update_",
    "foldpdf_dl_",
)

OWNER_MARKER = ".foldpdf_owner"
_OWNER_PID_RE = re.compile(r"_p(\d+)_")


def make_owned_temp_dir(prefix: str, *, dir: Optional[str | Path] = None) -> Path:
    """Create a FoldPDF temp directory with the owning PID encoded in its prefix."""
    return Path(tempfile.mkdtemp(prefix=f"{prefix}p{os.getpid()}_", dir=str(dir) if dir else None))


def mark_temp_dir_owner(path: str | Path, *, pid: Optional[int] = None) -> None:
    """Write a small PID ownership marker inside a FoldPDF temp directory."""
    try:
        p = Path(path)
        if not p.is_dir():
            return
        marker = p / OWNER_MARKER
        marker.write_text(
            json.dumps({"pid": int(pid if pid is not None else os.getpid()), "created_at": time.time()}),
            encoding="utf-8",
        )
    except OSError:
        pass


def is_pid_alive(pid: int) -> bool:
    """Return True if a process with the given PID appears to be running."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        # Without use_last_error the code may come from an earlier call, and the folders of ended programs would stay.
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            # Error 5 (ACCESS_DENIED) means process exists under another privilege.
            return ctypes.get_last_error() == 5
        try:
            code = ctypes.c_ulong(0)
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == STILL_ACTIVE
            return True
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def dir_size_bytes(path: Path) -> int:
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(root, name))
                except OSError:
                    pass
    except OSError:
        pass
    return total


def scan_orphan_temp_dirs(
    temp_root: Optional[str | Path] = None,
    *,
    active_paths: Sequence[str | Path] = (),
    min_unmarked_age_seconds: float = 86400.0,
) -> dict[str, Any]:
    """Scan temp_root for FoldPDF temp directories left behind by terminated processes."""
    root = Path(temp_root) if temp_root is not None else Path(tempfile.gettempdir())
    if not root.is_dir():
        return {"dirs": [], "count": 0, "bytes": 0}

    active_set: set[str] = set()
    for raw in active_paths:
        if not raw:
            continue
        try:
            active_set.add(os.path.normcase(str(Path(raw).resolve())))
        except OSError:
            active_set.add(os.path.normcase(str(raw)))

    now = time.time()
    orphans: list[Path] = []
    total_bytes = 0

    try:
        entries = list(root.iterdir())
    except OSError:
        return {"dirs": [], "count": 0, "bytes": 0}

    for entry in entries:
        if not entry.is_dir():
            continue
        matched_prefix = next((prefix for prefix in FOLDPDF_TEMP_PREFIXES if entry.name.startswith(prefix)), None)
        if not matched_prefix:
            continue
        try:
            resolved = os.path.normcase(str(entry.resolve()))
        except OSError:
            resolved = os.path.normcase(str(entry))
        if resolved in active_set:
            continue

        is_orphan = False
        pid_match = _OWNER_PID_RE.search(entry.name[len(matched_prefix) - 1 :])
        marker = entry / OWNER_MARKER
        if pid_match:
            pid = int(pid_match.group(1))
            if pid > 0 and not is_pid_alive(pid):
                is_orphan = True
        elif marker.is_file():
            try:
                info = json.loads(marker.read_text(encoding="utf-8"))
                pid = int(info.get("pid", 0))
                if pid > 0 and not is_pid_alive(pid):
                    is_orphan = True
            except (OSError, ValueError, TypeError):
                # Corrupt marker: fall back to age threshold.
                try:
                    if (now - entry.stat().st_mtime) >= min_unmarked_age_seconds:
                        is_orphan = True
                except OSError:
                    pass
        else:
            # Legacy unmarked temp dir from older FoldPDF versions: only clean when safely aged.
            try:
                if (now - entry.stat().st_mtime) >= min_unmarked_age_seconds:
                    is_orphan = True
            except OSError:
                pass

        if is_orphan:
            orphans.append(entry)
            total_bytes += dir_size_bytes(entry)

    return {"dirs": orphans, "count": len(orphans), "bytes": total_bytes}


def cleanup_orphan_temp_dirs(
    temp_root: Optional[str | Path] = None,
    *,
    active_paths: Sequence[str | Path] = (),
    min_unmarked_age_seconds: float = 86400.0,
) -> dict[str, int]:
    """Remove eligible orphan FoldPDF temp directories and return cleanup counts."""
    scanned = scan_orphan_temp_dirs(
        temp_root,
        active_paths=active_paths,
        min_unmarked_age_seconds=min_unmarked_age_seconds,
    )
    removed = 0
    freed = 0
    for d in scanned["dirs"]:
        sz = dir_size_bytes(d)
        try:
            shutil.rmtree(d, ignore_errors=False)
            removed += 1
            freed += sz
        except OSError:
            # Partial best-effort cleanup if a file is locked on Windows.
            shutil.rmtree(d, ignore_errors=True)
            if not d.exists():
                removed += 1
                freed += sz
    return {"removed_dirs": removed, "freed_bytes": freed}
