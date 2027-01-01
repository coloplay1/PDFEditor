"""Per-user desktop settings and recoverable, editable document checkpoints."""
from __future__ import annotations

import base64
from datetime import date
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path

from .pdf_engine import PDFEngineError


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fp:
        tmp = Path(fp.name)
    try:
        tmp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


_PICTURE = re.compile(r"p_[a-z0-9]{8,24}")


def _preferences(data):
    clean = {}
    for key in (
        "compact", "rightOpen", "compareWords", "skipClose", "motion", "recovery", "remember",
        "ocrEnabled", "lowMemoryPreview", "disableThumbnails", "readerTextLayer", "selectionBar", "skipSplash", "snapObjects", "printMore",
    ):
        if type(data.get(key)) is bool:
            clean[key] = data[key]
    if type(data.get("historyLimit")) is int and data["historyLimit"] in (1, 10, 40):
        clean["historyLimit"] = data["historyLimit"]
    scan = data.get("scanChoice")
    if (isinstance(scan, dict) and scan.get("level") in ("light", "normal", "strong")
            and all(type(scan.get(key)) is bool for key in ("straighten", "clean", "edges", "white"))):
        clean["scanChoice"] = {key: scan[key] for key in ("straighten", "clean", "edges", "white", "level")}
    if type(data.get("speechRate")) in (int, float) and 0.5 <= data["speechRate"] <= 2.5:
        clean["speechRate"] = round(data["speechRate"], 1)
    if isinstance(data.get("printer"), str) and len(data["printer"]) <= 260:
        clean["printer"] = data["printer"]
    if isinstance(data.get("speechVoice"), str) and len(data["speechVoice"]) <= 200:
        clean["speechVoice"] = data["speechVoice"]
    note = data.get("noteLook")  # How the last sticky note looked. An empty font follows the document.
    if (isinstance(note, dict) and all(re.fullmatch("#[0-9a-fA-F]{6}", str(note.get(key))) for key in ("color", "text_color"))
            and isinstance(note.get("font_id"), str) and len(note["font_id"]) <= 200
            and all(type(note.get(key)) in (int, float) and low <= note[key] <= high
                    for key, low, high in (("bg_opacity", 0, 1), ("font_size", 6, 72)))):
        clean["noteLook"] = {key: note[key] for key in ("color", "text_color", "font_id", "bg_opacity", "font_size")}
    place = data.get("selectionBarPlace")  # Shares of the window, or empty to stay beside the words
    if isinstance(place, list) and (not place or len(place) == 2 and all(
            type(v) in (int, float) and 0 <= v <= 1 for v in place)):
        clean["selectionBarPlace"] = [round(v, 4) for v in place]
    if data.get("editRailPosition") in ("left", "right", "top", "bottom"):
        clean["editRailPosition"] = data["editRailPosition"]
    for key, low, high in (("railWidth", 230, 480), ("drawerWidth", 260, 560)):
        if type(data.get(key)) is int:
            clean[key] = max(low, min(high, data[key]))
    for key in ("order", "hidden", "favorites", "hubOrder"):
        if isinstance(data.get(key), list):
            clean[key] = list(dict.fromkeys(x for x in data[key][:40]
                                            if isinstance(x, str) and re.fullmatch("[a-z-]{1,32}", x)))
    return clean


def _reading_view(view):
    if not isinstance(view, dict) or view.get("mode") not in ("custom", "fit-page", "fit-width"):
        return None
    clean = {"mode": view["mode"]}
    for key, low, high in (("zoom", .02, 2.2), ("x", 0, 1), ("y", -1, 1)):
        value = view.get(key)
        if type(value) not in (int, float) or not low <= value <= high:
            return None
        clean[key] = round(value, 6)
    return clean


def _stamp(data):
    if not isinstance(data, dict):
        return None
    text = data.get("text")
    mode = data.get("mode")
    if (not isinstance(text, str) or not 1 <= len(text.strip()) <= 32
            or not re.fullmatch(r"#[0-9a-fA-F]{6}", str(data.get("color")))
            or data.get("shape") not in ("rect", "round")
            or mode not in ("none", "today", "custom")
            or data.get("format") not in ("slash", "dash", "chinese", "roc")):
        return None
    fixed = ""
    if mode == "custom":
        try:
            fixed = date.fromisoformat(data.get("date")).isoformat()
        except (ValueError, TypeError):
            return None
    return dict(text=text.strip(), color=data["color"].lower(), shape=data["shape"],
                mode=mode, format=data["format"], date=fixed)


class Workspace:
    def __init__(self, root: Path):
        self.root = root
        self.lock = threading.RLock()
        self.backups = root / "recovery"
        self.settings = root / "workspace.json"
        data = _read(self.settings, {})
        self.prefs = _preferences(data if isinstance(data, dict) else {})
        self.recent = _read(root / "recent.json", [])
        if not isinstance(self.recent, list):
            self.recent = []
        self.signatures = _read(root / "signatures.json", [])
        if not isinstance(self.signatures, list):
            self.signatures = []
        self.active = set()

    def preferences(self, change):
        with self.lock:
            prefs = {**self.prefs, **_preferences(change)}
            _write(self.settings, prefs)
            self.prefs = prefs
            if not prefs.get("remember", True):
                self.update_recent("clear")
            if change.get("recovery") is False:
                for ident in list(self.active):
                    self.delete(ident)
            return prefs

    def recovery_stats(self) -> dict[str, int]:
        with self.lock:
            files = 0
            total_bytes = 0
            if self.backups.is_dir():
                for entry in self.backups.iterdir():
                    if entry.is_file():
                        files += 1
                        try:
                            total_bytes += entry.stat().st_size
                        except OSError:
                            pass
            return {"files": files, "bytes": total_bytes}

    def remember(self, path):
        # A history write failure must never prevent a document from opening.
        with self.lock:
            if not self.prefs.get("remember", True):
                return
            try:
                key = os.path.abspath(path)
                now = int(time.time())
                matches = [r for r in self.recent if os.path.normcase(r["path"]) == os.path.normcase(key)]
                if matches:
                    item = dict(matches[0], opened_at=now)
                else:
                    item = {"id": uuid.uuid4().hex, "path": key, "pinned": False, "opened_at": now}
                rows = [item] + [r for r in self.recent if r not in matches]
                pinned = [r for r in rows if r["pinned"]]
                self._recent(pinned + [r for r in rows if not r["pinned"]][:12])
            except (OSError, ValueError, KeyError, TypeError):
                logging.warning("Could not record recent document")

    def recent_entries(self):
        with self.lock:
            enriched = []
            for row in self.recent:
                item = dict(row)
                p = Path(item.get("path", ""))
                try:
                    st = p.stat()
                    item["size_bytes"] = int(st.st_size)
                    if not item.get("opened_at"):
                        item["opened_at"] = int(st.st_mtime)
                except OSError:
                    item["size_bytes"] = None
                enriched.append(item)
            return enriched

    def reading_view(self, path):
        with self.lock:
            if path and self.prefs.get("remember", True):
                key = os.path.normcase(os.path.abspath(path))
                for item in self.recent:
                    if os.path.normcase(item["path"]) == key:
                        return _reading_view(item.get("view"))
            return None

    def reading_page(self, path, page=None, view=None):
        """A position is part of a recent entry. Never resurrect a removed entry."""
        with self.lock:
            if not path or not self.prefs.get("remember", True):
                return 1
            key = os.path.normcase(os.path.abspath(path))
            for i, item in enumerate(self.recent):
                if os.path.normcase(item["path"]) != key:
                    continue
                previous = item.get("page", 1)
                clean = _reading_view(view)
                if page is not None and (page != previous or (clean and clean != item.get("view"))):
                    rows = self.recent.copy()
                    rows[i] = dict(item, page=page, view=clean)
                    self._recent(rows)
                return previous if type(previous) is int and previous > 0 else 1
            return 1

    def _recent(self, rows):
        _write(self.root / "recent.json", rows)
        self.recent = rows
        return rows

    def is_pinned(self, path) -> bool:
        with self.lock:
            if not path:
                return False
            key = os.path.normcase(os.path.abspath(str(path)))
            return any(r.get("pinned") and os.path.normcase(r.get("path", "")) == key for r in self.recent)

    def update_recent(self, action, ident=None, path=None):
        with self.lock:
            if action == "clear":
                return self._recent([])
            rows = [dict(r) for r in self.recent]
            if action == "remove":
                return self._recent([r for r in rows if r["id"] != ident])
            if action == "pin":
                for r in rows:
                    if r["id"] == ident:
                        r["pinned"] = not r["pinned"]
                return self._recent(sorted(rows, key=lambda row: not row["pinned"]))
            if action == "pin_path":
                if not path:
                    raise PDFEngineError("請先儲存本機檔案後再加入星號。")
                key = os.path.abspath(str(path))
                norm = os.path.normcase(key)
                now = int(time.time())
                matched = False
                for r in rows:
                    if os.path.normcase(r.get("path", "")) == norm:
                        r["pinned"] = not r.get("pinned", False)
                        r["opened_at"] = now
                        matched = True
                        break
                if not matched:
                    rows.insert(0, {"id": uuid.uuid4().hex, "path": key, "pinned": True, "opened_at": now})
                pinned = [r for r in rows if r.get("pinned")]
                unpinned = [r for r in rows if not r.get("pinned")][:12]
                return self._recent(pinned + unpinned)
            raise PDFEngineError("未知的清單操作。")

    def stamps(self, data):
        with self.lock:
            path = self.root / "stamps.json"
            rows = _read(path, [])
            items = []
            for row in rows[:24] if isinstance(rows, list) else []:
                stamp = _stamp(row)
                if stamp and re.fullmatch("[0-9a-f]{32}", str(row.get("id"))):
                    items.append(dict(stamp, id=row["id"]))
            if not data:
                return items
            if data.get("action") == "add":
                stamp = _stamp(data)
                if not stamp:
                    raise PDFEngineError("請檢查印章文字、顏色與日期。")
                items = [s for s in items if any(s[k] != v for k, v in stamp.items())]
                if len(items) >= 24:
                    raise PDFEngineError("最多可儲存 24 個常用章，請先移除不需要的印章。")
                items.insert(0, dict(stamp, id=uuid.uuid4().hex))
            elif data.get("action") == "delete":
                items = [s for s in items if s["id"] != data.get("id")]
            else:
                raise PDFEngineError("未知的常用章操作。")
            _write(path, items)
            return items

    def batch_presets(self, data=None):
        """Persist up to 20 reusable batch processing presets without ever saving passwords."""
        valid_ops = {"unlock", "scan", "resize", "watermark", "header_footer", "mono", "compress", "protect", "to_images"}
        secret_keys = {"password", "user_password", "owner_password"}

        def _sanitize_preset(raw):
            if not isinstance(raw, dict):
                return None
            name = str(raw.get("name") or "").strip()[:48]
            steps_in = raw.get("steps")
            if not name or not isinstance(steps_in, list) or not steps_in:
                return None
            clean_steps = []
            seen = set()
            for entry in steps_in[:9]:
                if not isinstance(entry, dict):
                    continue
                op = str(entry.get("operation") or "").strip()
                if op not in valid_ops or op in seen:
                    continue
                raw_opts = entry.get("options") if isinstance(entry.get("options"), dict) else {}
                opts = {}
                for k, v in raw_opts.items():
                    if k in secret_keys:
                        continue
                    if k == "image_base64" and isinstance(v, str) and len(v) > 2_800_000:
                        continue
                    if isinstance(v, (str, int, float, bool)) or v is None:
                        opts[k] = v
                seen.add(op)
                clean_steps.append({"operation": op, "options": opts})
            if not clean_steps:
                return None
            suffix = str(raw.get("suffix") or "")[:40]
            wm_image_name = str(raw.get("wm_image_name") or "")[:80]
            return {
                "name": name,
                "steps": clean_steps,
                "suffix": suffix,
                "wm_image_name": wm_image_name,
            }

        with self.lock:
            path = self.root / "batch_presets.json"
            rows = _read(path, [])
            items = []
            for row in rows[:20] if isinstance(rows, list) else []:
                cleaned = _sanitize_preset(row)
                if cleaned and re.fullmatch("[0-9a-f]{32}", str(row.get("id"))):
                    items.append(dict(cleaned, id=row["id"]))
            if not data:
                return items
            action = data.get("action")
            if action == "save":
                cleaned = _sanitize_preset(data)
                if not cleaned:
                    raise PDFEngineError("請輸入範本名稱，並先勾選至少一項批次處理項目。")
                # Replace same-name preset if it exists; otherwise prepend up to 20.
                existing_id = next((it["id"] for it in items if it["name"] == cleaned["name"]), None)
                items = [it for it in items if it["name"] != cleaned["name"]]
                if len(items) >= 20:
                    raise PDFEngineError("最多可儲存 20 組批次範本，請先刪除不再使用的範本。")
                items.insert(0, dict(cleaned, id=existing_id or uuid.uuid4().hex))
            elif action == "delete":
                target_id = str(data.get("id") or "")
                items = [it for it in items if it["id"] != target_id]
            else:
                raise PDFEngineError("未知的批次範本操作。")
            _write(path, items)
            return items

    def signature(self, data):
        with self.lock:
            items = list(self.signatures)
            action = data.get("action")
            name = str(data.get("name") or "").strip()[:40] or "手寫簽名"
            if action == "add":
                url = str(data.get("dataUrl", ""))
                if len(items) >= 12:
                    raise PDFEngineError("最多可保留 12 個簽名，請先移除不再使用的簽名。")
                if not url.startswith("data:image/png;base64,") or len(url) > 2_000_000:
                    raise PDFEngineError("請使用有效的簽名圖片。")
                try:
                    if not base64.b64decode(url.split(",", 1)[1], validate=True).startswith(b"\x89PNG\r\n\x1a\n"):
                        raise ValueError
                except ValueError:
                    raise PDFEngineError("簽名格式錯誤。")
                items.insert(0, {"id": uuid.uuid4().hex, "dataUrl": url, "name": name,
                                 "aspect": min(80, max(0.05, float(data.get("aspect", 2.4))))})
            elif action == "rename":
                items = [{**s, "name": name} if s["id"] == data.get("id") else s for s in items]
            elif action == "delete":
                items = [s for s in items if s["id"] != data.get("id")]
            else:
                raise PDFEngineError("未知的簽名操作。")
            _write(self.root / "signatures.json", items)
            self.signatures = items
            return items

    def _folder(self, ident):
        if not isinstance(ident, str) or not re.fullmatch("[0-9a-f]{32}", ident):
            raise PDFEngineError("復原項目無效。")
        return self.backups / ident

    def delete(self, ident):
        with self.lock:
            folder = self._folder(ident)
            if folder.exists():
                shutil.rmtree(folder)
            self.active.discard(ident)

    def available(self):
        with self.lock:
            rows = []
            for file in self.backups.glob("*/state.json"):
                ident = file.parent.name
                if ident in self.active or not re.fullmatch("[0-9a-f]{32}", ident):
                    continue
                data = _read(file, None)
                if isinstance(data, dict):
                    rows.append({"id": ident, "name": data.get("name"), "time": file.stat().st_mtime})
            return sorted(rows, key=lambda r: -r["time"])

    def checkpoint(self, session, body):
        # Keep only immutable sources in use and a small page plan. Reordering a
        # long PDF should not reassemble or recopy it on every edit.
        with self.lock, session._lock:
            if body.get("revision") != session.revision:
                return "stale"
            ident = session.recovery_id
            drafts = body.get("drafts") or []
            marks = body.get("redactions") or []
            if not self.prefs.get("recovery", True) or not session.pages or not (
                    session.dirty or drafts or marks):
                self.delete(ident)
                return "clean"
            if session.private_source or session.source_passwords:
                self.delete(ident)
                return "private"
            folder = self._folder(ident)
            # Pictures come once and are kept beside the plan. Later copies only name them.
            named = {str(item["picture"]) for item in drafts if item.get("picture")}
            new = body.get("pictures") or {}
            if not all(_PICTURE.fullmatch(name) and (name in new or (folder / f"{name}.txt").is_file()) for name in named):
                return "missing"
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            for name in named & set(new):
                tmp = folder / f"{name}.tmp"
                tmp.write_text(str(new[name]), encoding="ascii")
                tmp.replace(folder / f"{name}.txt")
            used = {p["source_id"] for p in session.pages if not p["is_blank"]}
            for sid in used:
                target = folder / (sid + ".pdf")
                if not target.exists():
                    source = session.sources[sid]
                    try:
                        os.link(source, target)
                    except OSError:
                        tmp = target.with_suffix(".tmp")
                        shutil.copyfile(source, tmp)
                        tmp.replace(target)
            _write(folder / "state.json", {
                "name": session.doc_name, "pages": session.pages, "bookmarks": session.bookmarks,
                "drafts": drafts, "redactions": marks, "current": body.get("current"),
            })
            self.active.add(ident)
            for file in folder.glob("*.pdf"):
                if file.stem not in used:
                    file.unlink()
            for file in folder.glob("p_*.txt"):
                if file.stem not in named and file.stem not in (body.get("keep") or []):  # An undone step can come back.
                    file.unlink()
            return "saved"

    def restore(self, ident, session):
        with self.lock, session._lock:
            folder = self._folder(ident)
            data = _read(folder / "state.json", None)
            if ident in self.active or not data or not data.get("pages"):
                raise PDFEngineError("此草稿無法復原或已開啟。")
            for page in data["pages"]:
                sid = page["source_id"]
                if page["is_blank"] or sid in session.sources:
                    continue
                if not re.fullmatch("[a-f0-9]{10}", sid):
                    raise PDFEngineError("復原來源無效。")
                source = folder / (sid + ".pdf")
                if not source.is_file() or source.is_symlink():
                    raise PDFEngineError("找不到草稿的 PDF 來源。")
                target = session.work_dir / ("src_" + sid + ".pdf")
                shutil.copyfile(source, target)
                session.sources[sid] = target
            session.pages = data["pages"]
            session.doc_name = data["name"]
            session.bookmarks = data["bookmarks"]
            session._init_history("復原的草稿")
            session.dirty = True
            session.recovery_id = ident
            self.active.add(ident)
            drafts = data.get("drafts") or []
            for item in drafts:
                name = str(item.pop("picture", ""))
                if name and _PICTURE.fullmatch(name):
                    item["image_base64"] = (folder / f"{name}.txt").read_text(encoding="ascii")
            return {"drafts": drafts, "redactions": data.get("redactions"), "current": data.get("current")}
