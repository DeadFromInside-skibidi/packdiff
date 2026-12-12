"""
packdiff.inspector — Auto-Detecting Inspector, Verifier & Extractor
===================================================================
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import zipfile
from typing import Any, Dict, List, Optional

from .delta import PKDF_MAGIC, parse_pkdf_header
from .gdpc import GDPC_MAGIC, extract_pck_to_dir, parse_and_verify_pck


def detect_kind(path: str, data: Optional[bytes] = None) -> str:
    if data is None:
        with open(path, "rb") as fh:
            data = fh.read()
    if len(data) >= 4 and data[:4] == GDPC_MAGIC:
        return "gdpc"
    if len(data) >= 4 and data[:4] == PKDF_MAGIC:
        return "pkdf"
    if len(data) >= 4 and data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
                if "delta.json" in zf.namelist():
                    return "pck_delta"
            return "zip"
        except zipfile.BadZipFile:
            return "zip"
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pck":
        return "gdpc"
    if ext == ".pkdf":
        return "pkdf"
    if ext in (".zip", ".pak"):
        return "zip"
    return "unknown"


def inspect_target(path: str) -> Dict[str, Any]:
    abs_path = os.path.abspath(path)
    if not os.path.isfile(abs_path):
        raise FileNotFoundError(f"File not found: {path}")
    with open(abs_path, "rb") as fh:
        raw = fh.read()
    kind = detect_kind(abs_path, raw)

    if kind == "gdpc":
        info = parse_and_verify_pck(raw)
        files: Dict[str, bytes] = info["files"]  # type: ignore[assignment]
        return {
            "kind": "gdpc",
            "path": abs_path,
            "file_size": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "format_version": info["format_version"],
            "engine": info["engine"],
            "header_flags": info["header_flags"],
            "entry_count": len(files),
            "entries": {k: len(v) for k, v in sorted(files.items())},
        }

    if kind == "pkdf":
        meta = parse_pkdf_header(raw)
        return {"kind": "pkdf", "path": abs_path, "file_size": len(raw), **meta}

    if kind == "pck_delta":
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            manifest = json.loads(zf.read("delta.json").decode("utf-8"))
        return {"kind": "pck_delta", "path": abs_path, "file_size": len(raw), **manifest}

    if kind == "zip":
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                raise ValueError(f"ZIP CRC error on member {bad!r}")
            entries = {
                zi.filename: {"size": zi.file_size, "compressed": zi.compress_size, "method": zi.compress_type}
                for zi in sorted(zf.infolist(), key=lambda x: x.filename)
                if not zi.is_dir()
            }
        return {
            "kind": "zip",
            "path": abs_path,
            "file_size": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "entry_count": len(entries),
            "entries": entries,
        }

    raise ValueError(f"Unrecognized archive or patch format: {path}")


def verify_target(path: str) -> Dict[str, Any]:
    abs_path = os.path.abspath(path)
    problems: List[str] = []
    kind = "unknown"
    details: Dict[str, Any] = {}
    try:
        details = inspect_target(abs_path)
        kind = str(details.get("kind", "unknown"))
        if kind == "pck_delta":
            with open(abs_path, "rb") as fh:
                raw = fh.read()
            with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
                bad = zf.testzip()
                if bad is not None:
                    problems.append(f"ZIP CRC error on {bad!r}")
                for item in details.get("entries", []):
                    data = zf.read(item["archive_path"])
                    if hashlib.sha256(data).hexdigest() != item["sha256"]:
                        problems.append(f"SHA-256 mismatch on delta entry {item['path']!r}")
    except (OSError, ValueError, zipfile.BadZipFile, json.JSONDecodeError, KeyError) as exc:
        problems.append(str(exc))
    return {"ok": len(problems) == 0, "kind": kind, "path": abs_path, "problems": problems, "details": details}


def extract_target(path: str, out_dir: str) -> Dict[str, Any]:
    abs_path = os.path.abspath(path)
    with open(abs_path, "rb") as fh:
        raw = fh.read()
    kind = detect_kind(abs_path, raw)
    if kind == "gdpc":
        written = extract_pck_to_dir(raw, out_dir)
        return {"kind": "gdpc", "output_dir": os.path.abspath(out_dir), "files": written}
    if kind == "zip":
        root_abs = os.path.abspath(out_dir)
        os.makedirs(root_abs, exist_ok=True)
        written = []
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            for zi in zf.infolist():
                if zi.is_dir():
                    continue
                parts = [p for p in zi.filename.replace("\\", "/").split("/") if p and p != "."]
                if not parts or any(p == ".." for p in parts):
                    raise ValueError(f"Blocked ZIP path traversal: {zi.filename!r}")
                dest = os.path.abspath(os.path.join(root_abs, *parts))
                if not (dest == root_abs or dest.startswith(root_abs + os.sep)):
                    raise ValueError(f"Blocked ZIP path traversal: {zi.filename!r}")
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as fh:
                    fh.write(zf.read(zi.filename))
                written.append(dest)
        return {"kind": "zip", "output_dir": root_abs, "files": written}
    raise ValueError(f"Cannot extract files from {kind!r}")
