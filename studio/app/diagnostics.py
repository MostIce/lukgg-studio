"""Privacy-conscious bug reports and diagnostic exports (alpha.4).

Nothing is uploaded: Studio writes a ZIP or a Markdown summary that the tester reviews and sends
by hand. Reports carry configuration metadata, versions, bounded log tails and verification
results. They never carry game files, backups, extracted artwork, caches, saved Blender
projects or whole settings files.

* Failure snapshots: when a user operation fails, the configuration at that moment is frozen in
  data/diagnostics/failures/<time>-<id>.json (at most KEEP_FAILURES, each at most 256 KB), so a
  later report still shows what failed even after the selection changed or Studio restarted.
* Export: data/diagnostics/exports/LUKGG-report-<time>-<id>.zip with REPORT.md, report.json
  (schema 1), the redacted log tails and optional screenshots the user picked (images only).
* Redaction: the Windows user profile, user name and computer name, e-mail addresses and
  token-like strings are replaced in everything written.

Reading or exporting never changes game files, projects, selections, prepared builds or recovery
journals; report contents are data and are never executed."""
from __future__ import annotations

import datetime
import getpass
import hashlib
import io
import json
import os
import platform
import re
import socket
import sys
import traceback
import uuid
import zipfile
from pathlib import Path

SCHEMA = 1
KEEP_FAILURES = 20
KEEP_EXPORTS = 10
FAILURE_MAX = 256 * 1024
LOG_TAIL = 256 * 1024
VERBOSE_TAIL = 1024 * 1024
SCREENSHOT_MAX = 8 * 1024 * 1024
SCREENSHOT_COUNT = 5
IMAGE_TYPES = {".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff"}
CATEGORIES = ("Prepare or Start", "Game files or recovery", "Character editing (Blender)", "Previews or artwork",
              "Play or Characters page", "Game settings or Wiki", "Installation or update", "Other")
OPERATIONS = {"prepare": "Prepare", "start": "Start", "restore": "Restore game files", "refresh": "Refresh catalog",
              "session": "Game session", "outfit-create": "Create replacement", "library-remove": "Remove",
              "edit": "Open in Blender", "edit-open": "Open in Blender", "edit-reset": "Reset edit", "edit-sync": "Save from Blender",
              "wiki-setting": "Wiki shortcut", "preview-worker": "Outfit previews", "edit-preview-worker": "Edited previews"}


# ------------------------------------------------------------------------------------------ redaction
def _secrets():
    out = []
    home = os.environ.get("USERPROFILE") or str(Path.home())
    for value, label in ((home, "%USERPROFILE%"), (os.environ.get("LOCALAPPDATA", ""), "%LOCALAPPDATA%"),
                         (os.environ.get("APPDATA", ""), "%APPDATA%")):
        if value and len(value) > 3:
            out.append((value, label))
    for value, label in ((_safe(getpass.getuser), "<user>"), (os.environ.get("USERNAME", ""), "<user>"),
                         (_safe(socket.gethostname), "<computer>"), (os.environ.get("COMPUTERNAME", ""), "<computer>")):
        if value and len(value) >= 3:
            out.append((value, label))
    # longest first, so %LOCALAPPDATA% wins over %USERPROFILE%
    return sorted(out, key=lambda item: -len(item[0]))


def _safe(fn):
    try:
        return fn()
    except Exception:
        return ""


# Credentials and e-mail addresses are redacted before identity substitution (a user name inside an
# address must not hide the address). Patterns start at a keyword or a fixed prefix; the e-mail
# local part is bounded (an unanchored run there is quadratic on long unbroken text).
SENSITIVE_KEY = r"[A-Za-z0-9_-]{0,32}(?:token|secret|password|passwd|api[_-]?key|apikey|authorization|cookie|session[_-]?id|credential)s?"
PATTERNS = [
    (re.compile(r'(?i)("' + SENSITIVE_KEY + r'"\s*:\s*)"(?:[^"\\]|\\.)*"'), r'\1"<redacted>"'),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer <redacted>"),
    (re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|xox[abp]-[A-Za-z0-9-]{10,})"), "<token>"),
    (re.compile(r"(?i)\b(" + SENSITIVE_KEY + r")(\s*[:=]\s*|\s+)(?!<redacted>|Bearer <|\"<redacted>)([^\s\"',;&]{4,})"), r"\1\2<redacted>"),
    (re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,5}\.[A-Za-z]{2,24}"), "<email>"),
]
STRING_MAX = 20000


def redact(text: str) -> str:
    text = str(text)
    for pattern, label in PATTERNS:
        text = pattern.sub(label, text)
    for value, label in _secrets():
        text = re.sub(re.escape(value), label.replace("\\", "\\\\"), text, flags=re.IGNORECASE)
        alt = value.replace("\\", "/")
        if alt != value:
            text = re.sub(re.escape(alt), label.replace("\\", "\\\\"), text, flags=re.IGNORECASE)
    for pattern, label in PATTERNS:
        text = pattern.sub(label, text)
    return text


def _redact_obj(value):
    if isinstance(value, str) and len(value) > STRING_MAX:
        value = value[:STRING_MAX] + " [truncated]"
    if isinstance(value, dict):
        return {redact(k): _redact_obj(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_obj(v) for v in value]
    if isinstance(value, str):
        return redact(value)
    return value


# ------------------------------------------------------------------------------------------ helpers
def _now():
    return datetime.datetime.now().astimezone()


def _stamp():
    return _now().strftime("%Y%m%d-%H%M%S")


def _tail(path: Path, limit: int) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - limit))
            data = f.read(limit)
    except OSError:
        return ""
    text = data.decode("utf-8", "replace")
    if size > limit:
        text = text.split("\n", 1)[-1]
    return text


def _prune(folder: Path, pattern: str, keep: int, protect: Path | None = None) -> None:
    def age(p):
        try:
            return p.stat().st_mtime_ns
        except OSError:
            return 0
    files = sorted((p for p in folder.glob(pattern) if p != protect), key=lambda p: (age(p), p.name), reverse=True)
    for old in files[max(0, keep - (1 if protect else 0)):]:
        try:
            old.unlink()
        except OSError:
            pass


def _within(path: Path, root: Path) -> bool:
    try:
        return path.resolve().is_relative_to(root.resolve())
    except OSError:
        return False


def _selection_summary(selection: dict) -> dict:
    keys = ("asset", "assetOff", "charactersOff", "donorUse", "language", "noFade", "enhancedAngles", "renderDistance", "closeOnStart")
    return {k: selection.get(k) for k in keys if k in selection}


# ------------------------------------------------------------------------------------------ context
def environment(ctx) -> dict:
    """Versions and runtime facts; no machine-identifying values beyond the Windows build."""
    out = {"studio": ctx.get("studio", {}), "python": platform.python_version(), "windows": platform.version(),
           "release": platform.release(), "machine": platform.machine(), "processors": os.cpu_count(),
           "dpiAware": None}
    try:
        import ctypes

        class MEM(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong), ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
        mem = MEM()
        mem.dwLength = ctypes.sizeof(MEM)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            out["memoryGB"] = round(mem.ullTotalPhys / 2**30, 1)
    except Exception:
        pass
    out.update({k: v for k, v in ctx.items() if k in ("game", "core", "blender", "editor", "launcher")})
    return _redact_obj(out)


def _bounded_json(snap: dict, limit: int) -> str:
    """Redacted JSON within ``limit`` UTF-8 bytes: fields are trimmed before serialization, so the
    result is always valid JSON (Codex review)."""
    value = _redact_obj(snap)
    for budget in (20000, 8000, 2000, 400):
        raw = json.dumps(value, ensure_ascii=False, indent=1, default=str)
        if len(raw.encode("utf-8")) <= limit:
            return raw
        value = _trim(value, budget)
    keep = {k: value.get(k) for k in ("schema", "kind", "time", "operation", "operationLabel", "errorType")}
    keep["error"] = str(value.get("error", ""))[:400]
    keep["trimmed"] = True
    return json.dumps(keep, ensure_ascii=False, indent=1, default=str)


def _trim(value, budget: int):
    if isinstance(value, str):
        return value if len(value) <= budget else value[:budget // 2] + " [...] " + value[-budget // 2:]
    if isinstance(value, dict):
        return {k: _trim(v, budget) for k, v in list(value.items())[:200]}
    if isinstance(value, list):
        return [_trim(v, budget) for v in value[:200]]
    return value


def _contained(root: Path, folder: Path) -> Path:
    """``folder`` resolved inside ``root`` (a junction elsewhere is refused), created if needed."""
    folder.mkdir(parents=True, exist_ok=True)
    real, base = folder.resolve(), root.resolve()
    if not real.is_relative_to(base):
        raise ValueError("The diagnostics folder leaves Studio's data folder.")
    return real


def record_failure(data_dir: Path, operation: str, error: BaseException, context: dict) -> Path | None:
    """Freeze a failed operation and its configuration; bounded size and count. Never raises."""
    try:
        folder = Path(data_dir) / "diagnostics" / "failures"
        folder.mkdir(parents=True, exist_ok=True)
        snap = {"schema": SCHEMA, "kind": "failure", "time": _now().isoformat(timespec="seconds"),
                "operation": operation, "operationLabel": OPERATIONS.get(operation, operation),
                "error": str(error), "errorType": type(error).__name__,
                "traceback": "".join(traceback.format_exception(type(error), error, error.__traceback__, limit=12)),
                **{k: v for k, v in context.items() if k != "selection"},
                "selection": _selection_summary(context.get("selection") or {})}
        raw = _bounded_json(snap, FAILURE_MAX)
        folder = _contained(Path(data_dir), folder)
        path = folder / f"{_stamp()}-{uuid.uuid4().hex[:8]}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(raw, "utf-8")
        os.replace(tmp, path)
        _prune(folder, "*.json", KEEP_FAILURES, protect=path)
        return path
    except Exception:
        return None


def failures(data_dir: Path, limit: int = KEEP_FAILURES) -> list[dict]:
    folder = Path(data_dir) / "diagnostics" / "failures"
    out = []
    for path in sorted(folder.glob("*.json"), key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)[:limit]:
        try:
            if path.stat().st_size <= FAILURE_MAX:
                out.append({"file": path.name, **json.loads(path.read_text("utf-8"))})
        except (OSError, ValueError):
            continue
    return out


# ------------------------------------------------------------------------------------------ reports
def _clean_text(value, limit=4000) -> str:
    text = str(value or "").replace("\r\n", "\n").strip()
    return redact(text[:limit])


def redact_text(text) -> str:
    """For the UI's Copy error: the same redaction as reports, bounded."""
    return redact(str(text or "")[:STRING_MAX])


def report_fields(request: dict) -> dict:
    category = str(request.get("category") or "Other")
    if category not in CATEGORIES:
        category = "Other"
    return {"category": category, "happened": _clean_text(request.get("happened")), "expected": _clean_text(request.get("expected")),
            "steps": _clean_text(request.get("steps"))}


def markdown(fields: dict, ctx: dict, recent: list[dict]) -> str:
    studio = ctx.get("studio", {})
    game = ctx.get("game", {})
    core = ctx.get("core", {})
    lines = [f"## LUK.GG Studio bug report: {fields['category']}", "",
             f"**Studio** {studio.get('version', '?')} (build {studio.get('build', '?')}, source {studio.get('source', '?')})  ",
             f"**Game** client {game.get('client', '?')}  ",
             f"**LUK.GG core** {core.get('version', '?')}" + (f", launcher integration: {core.get('integration')}" if core.get("integration") else "") + "  ",
             f"**Windows** {platform.release()} {platform.version()}", ""]
    for title, key in (("What happened", "happened"), ("Expected", "expected"), ("Steps to reproduce", "steps")):
        lines += [f"### {title}", fields[key] or "_(not given)_", ""]
    sel = ctx.get("selection") or {}
    if sel:
        lines += ["### Configuration", f"- On: {', '.join(sel.get('asset') or []) or 'nothing'}",
                  f"- Parked: {', '.join(sel.get('assetOff') or []) or 'none'}; characters off: {', '.join(sel.get('charactersOff') or []) or 'none'}",
                  "- Donor looks: " + (", ".join(f"{k} = {v}" for k, v in (sel.get('donorUse') or {}).items()) or "none"), ""]
    recovery = ctx.get("recovery") or {}
    if recovery:
        lines += ["### Game files", f"- Studio recovery journal: {'present' if recovery.get('journal') else 'none'}",
                  f"- Official core originals: {recovery.get('coreOriginals', '?')}", f"- Backup guard: {recovery.get('guard', 'none')}", ""]
    if recent:
        f = recent[0]
        lines += ["### Latest failure", f"{f.get('time')} · {f.get('operationLabel')}: {f.get('error')}", ""]
    lines += ["_Generated locally by LUK.GG Studio. Attach the diagnostic ZIP if asked; it contains no game files._"]
    return redact("\n".join(lines))


def _screenshot(path_text: str):
    """(name, bytes) for an image the user picked, or a reason it was left out."""
    path = Path(str(path_text))
    suffix = path.suffix.lower()
    if suffix not in IMAGE_TYPES:
        return None, f"{path.name}: only PNG or JPEG screenshots are included"
    try:
        if not path.is_file() or path.is_symlink():
            return None, f"{path.name}: not a file"
        with open(path, "rb") as f:  # bounded read: a file growing after stat() cannot exceed it
            data = f.read(SCREENSHOT_MAX + 1)
    except OSError as error:
        return None, f"{path.name}: {error.strerror or error}"
    if len(data) > SCREENSHOT_MAX:
        return None, f"{path.name}: larger than 8 MB"
    if not data.startswith(IMAGE_TYPES[suffix]):
        return None, f"{path.name}: not a {suffix[1:].upper()} image"
    # Decode and re-encode: drops EXIF and other metadata and anything appended to the image.
    try:
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = 50_000_000
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            clean = image.convert("RGBA" if image.mode in ("RGBA", "LA", "P") else "RGB")
            out = io.BytesIO()
            clean.save(out, "PNG", optimize=False)
    except Exception:
        return None, f"{path.name}: the image could not be read"
    if out.tell() > SCREENSHOT_MAX * 2:
        return None, f"{path.name}: too large after conversion"
    return out.getvalue(), None


def export(data_dir: Path, request: dict, ctx: dict, logs: dict[str, Path]) -> dict:
    """Write one ZIP report; returns {'path', 'markdown', 'notes'}. Bounded and redacted."""
    fields = report_fields(request)
    verbose = bool(request.get("verbose"))
    include_logs = request.get("includeLogs", True) is not False
    recent = failures(data_dir)
    summary = markdown(fields, ctx, recent)
    folder = _contained(Path(data_dir), Path(data_dir) / "diagnostics" / "exports")
    name = f"LUKGG-report-{_stamp()}-{uuid.uuid4().hex[:6]}.zip"
    target = folder / name
    tmp = folder / (name + ".writing")
    notes = []
    report = {"schema": SCHEMA, "kind": "lukgg-studio-report", "created": _now().isoformat(timespec="seconds"),
              "report": fields, "studio": ctx.get("studio"), "game": ctx.get("game"), "core": ctx.get("core"),
              "selection": _selection_summary(ctx.get("selection") or {}), "prepared": ctx.get("prepared"),
              "edits": ctx.get("edits"), "recovery": ctx.get("recovery"), "session": ctx.get("session"),
              "failures": [f.get("file") for f in recent], "verbose": verbose}
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            def put(arc, text):
                if not re.fullmatch(r"[A-Za-z0-9._/-]+", arc) or ".." in arc.split("/"):
                    raise ValueError("unsafe archive entry")
                z.writestr(arc, text)
            put("REPORT.md", summary + "\n")
            put("report.json", json.dumps(_redact_obj(report), ensure_ascii=False, indent=1, default=str))
            put("environment.json", json.dumps(environment(ctx), ensure_ascii=False, indent=1, default=str))
            for f in recent:
                put("failures/" + re.sub(r"[^A-Za-z0-9._-]", "_", f["file"]), json.dumps(_redact_obj(f), ensure_ascii=False, indent=1, default=str))
            if include_logs:
                for arc, path in logs.items():
                    text = _tail(Path(path), VERBOSE_TAIL if verbose else LOG_TAIL)
                    if text:
                        put("logs/" + arc, redact(text))
            for i, shot in enumerate((request.get("screenshots") or [])[:SCREENSHOT_COUNT]):
                data, why = _screenshot(shot)
                if why:
                    notes.append(why)
                else:
                    put(f"screenshots/screenshot-{i + 1}.png", data)
            if len(request.get("screenshots") or []) > SCREENSHOT_COUNT:
                notes.append(f"Only the first {SCREENSHOT_COUNT} screenshots were included.")
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    _prune(folder, "LUKGG-report-*.zip", KEEP_EXPORTS, protect=target)
    return {"path": str(target), "markdown": summary, "notes": notes, "sha256": digest}
