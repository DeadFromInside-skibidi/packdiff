"""
packdiff.gdpc — Godot .pck (GDPC v1/v2) Parser, Deterministic Rebuilder & Verifier
==================================================================================
"""

from __future__ import annotations

import hashlib
import os
import struct
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

GDPC_MAGIC = b"GDPC"
PACK_DIR_ENCRYPTED = 1 << 0
PACK_FILE_ENCRYPTED = 1 << 0


@dataclass
class PckEntry:
    path: str
    data: bytes
    flags: int = 0


def _norm_res_path(path: str) -> str:
    s = path.replace("\\", "/").strip()
    if s.startswith("res://"):
        body = s[6:].lstrip("/")
        prefix = "res://"
    else:
        body = s.lstrip("/")
        prefix = ""
    parts = [p for p in body.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise ValueError(f"Path traversal '..' is not allowed in PCK path: {path!r}")
    if not parts:
        raise ValueError(f"Empty PCK entry path: {path!r}")
    return prefix + "/".join(parts)


def build_pck(
    entries: List[PckEntry],
    *,
    format_version: int = 2,
    engine_version: Tuple[int, int, int] = (4, 3, 0),
    header_flags: int = 0,
) -> bytes:
    """Serialize *entries* deterministically (sorted by path) into a Godot ``GDPC`` archive."""
    if format_version not in (1, 2):
        raise ValueError(f"Unsupported GDPC format_version {format_version} (expected 1 or 2)")
    if header_flags & PACK_DIR_ENCRYPTED:
        raise ValueError("Encrypted PCK directories are unsupported")

    seen_paths: set[str] = set()
    norm_entries: List[PckEntry] = []
    for e in entries:
        if e.path in seen_paths:
            raise ValueError(f"Duplicate PCK entry path: {e.path!r}")
        seen_paths.add(e.path)
        norm_entries.append(e)

    sorted_entries = sorted(norm_entries, key=lambda e: e.path)
    maj, minv, pat = engine_version

    hdr_prefix = struct.pack("<4sIIII", GDPC_MAGIC, format_version, maj, minv, pat)
    hdr_extra = struct.pack("<IQ", header_flags, 0) if format_version >= 2 else b""

    index_specs: List[Tuple[bytes, int, bytes, int]] = []
    idx_size = 0
    for e in sorted_entries:
        pb = e.path.encode("utf-8")
        padded_len = ((len(pb) + 3) // 4) * 4 or 4
        if len(pb) == padded_len:
            padded_len += 4
        padded_path = pb.ljust(padded_len, b"\x00")
        md5 = hashlib.md5(e.data).digest()
        idx_size += 4 + len(padded_path) + 8 + 8 + 16 + (4 if format_version >= 2 else 0)
        index_specs.append((padded_path, len(e.data), md5, e.flags))

    hdr_total = len(hdr_prefix) + len(hdr_extra) + 64 + 4 + idx_size
    file_base = (hdr_total + 15) & ~15

    data_buf = bytearray()
    idx_buf = bytearray()
    for e, (padded_path, sz, md5, fl) in zip(sorted_entries, index_specs):
        while len(data_buf) % 8:
            data_buf.append(0)
        rel_off = len(data_buf)
        abs_off = rel_off if format_version >= 2 else (file_base + rel_off)
        idx_buf.extend(struct.pack("<I", len(padded_path)))
        idx_buf.extend(padded_path)
        idx_buf.extend(struct.pack("<QQ16s", abs_off, sz, md5))
        if format_version >= 2:
            idx_buf.extend(struct.pack("<I", fl))
        data_buf.extend(e.data)

    out = bytearray(hdr_prefix)
    if format_version >= 2:
        out.extend(struct.pack("<IQ", header_flags, file_base))
    out.extend(b"\x00" * 64)
    out.extend(struct.pack("<I", len(sorted_entries)))
    out.extend(idx_buf)
    while len(out) < file_base:
        out.append(0)
    out.extend(data_buf)
    return bytes(out)


def parse_and_verify_pck(data: bytes) -> Dict[str, object]:
    if len(data) < 88 or data[:4] != GDPC_MAGIC:
        raise ValueError("Invalid Godot .pck magic (expected GDPC)")
    _mag, fmt_ver, emaj, emin, epat = struct.unpack_from("<4sIIII", data, 0)
    if fmt_ver not in (1, 2):
        raise ValueError(f"Unsupported Godot .pck format version {fmt_ver}")
    pos = 20
    header_flags = 0
    if fmt_ver >= 2:
        if pos + 12 > len(data):
            raise ValueError("Truncated GDPC v2 header")
        header_flags, file_base = struct.unpack_from("<IQ", data, pos)
        pos += 12
        if header_flags & PACK_DIR_ENCRYPTED:
            raise ValueError("Encrypted Godot .pck directories are unsupported")
    else:
        file_base = 0
    pos += 64  # reserved
    if pos + 4 > len(data):
        raise ValueError("Truncated GDPC file_count header")
    file_count = struct.unpack_from("<I", data, pos)[0]
    pos += 4

    if file_count > len(data) // 36:
        raise ValueError(f"Implausible GDPC file_count {file_count} for {len(data)}-byte archive")

    files: Dict[str, bytes] = {}
    entries: List[PckEntry] = []
    entry_flags: Dict[str, int] = {}
    for idx in range(file_count):
        if pos + 4 > len(data):
            raise ValueError(f"Truncated GDPC directory entry #{idx}")
        plen = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        need_tail = 32 + (4 if fmt_ver >= 2 else 0)
        if plen == 0 or pos + plen + need_tail > len(data):
            raise ValueError(f"Invalid or truncated GDPC path length ({plen}) at entry #{idx}")
        path = data[pos: pos + plen].rstrip(b"\x00").decode("utf-8", "replace")
        pos += plen
        off, sz, md5 = struct.unpack_from("<QQ16s", data, pos)
        pos += 32
        fl = 0
        if fmt_ver >= 2:
            fl = struct.unpack_from("<I", data, pos)[0]
            pos += 4
        if fl & PACK_FILE_ENCRYPTED:
            raise ValueError(f"Encrypted PCK entry {path!r} is unsupported")
        real_off = (file_base + off) if fmt_ver >= 2 else off
        if real_off < 0 or real_off + sz > len(data):
            raise ValueError(f"Truncated PCK payload for {path!r} (offset=0x{real_off:X}, size={sz})")
        payload = data[real_off: real_off + sz]
        if hashlib.md5(payload).digest() != md5:
            raise ValueError(f"MD5 checksum mismatch in PCK for {path!r}")
        files[path] = payload
        entry_flags[path] = fl
        entries.append(PckEntry(path=path, data=payload, flags=fl))

    return {
        "format_version": fmt_ver,
        "engine": f"{emaj}.{emin}.{epat}",
        "header_flags": header_flags,
        "entry_flags": entry_flags,
        "entries": entries,
        "files": files,
    }


def repack_pck(pck_bytes: bytes) -> bytes:
    """Re-pack any ``GDPC`` archive into a byte-deterministic sorted layout preserving flags."""
    info = parse_and_verify_pck(pck_bytes)
    entries: List[PckEntry] = info["entries"]  # type: ignore[assignment]
    maj, minv, pat = (int(x) for x in str(info["engine"]).split("."))
    return build_pck(
        entries,
        format_version=int(info["format_version"]),
        engine_version=(maj, minv, pat),
        header_flags=int(info["header_flags"]),
    )


def build_pck_from_dir(
    host_dir: str,
    *,
    prefix: str = "res://",
    format_version: int = 2,
    engine_version: Tuple[int, int, int] = (4, 3, 0),
) -> bytes:
    """Pack a host directory recursively into a deterministic Godot ``GDPC`` archive."""
    base = os.path.normpath(host_dir)
    if not os.path.isdir(base):
        raise NotADirectoryError(f"Source directory not found: {host_dir}")
    entries: List[PckEntry] = []
    pref = prefix if (not prefix or prefix.endswith("/")) else prefix + "/"
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames.sort()
        for fn in sorted(filenames):
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, base).replace("\\", "/")
            with open(full, "rb") as fh:
                entries.append(PckEntry(path=f"{pref}{rel}", data=fh.read()))
    return build_pck(entries, format_version=format_version, engine_version=engine_version)


def extract_pck_to_dir(pck_bytes: bytes, out_dir: str) -> List[str]:
    """Verify and extract all entries from a ``GDPC`` archive into *out_dir* safely."""
    info = parse_and_verify_pck(pck_bytes)
    files: Dict[str, bytes] = info["files"]  # type: ignore[assignment]
    root_abs = os.path.abspath(out_dir)
    os.makedirs(root_abs, exist_ok=True)
    written: List[str] = []
    for path, data in sorted(files.items()):
        norm = _norm_res_path(path)
        rel = norm[6:] if norm.startswith("res://") else norm
        dest = os.path.abspath(os.path.join(root_abs, *rel.split("/")))
        if not (dest == root_abs or dest.startswith(root_abs + os.sep)):
            raise ValueError(f"Blocked PCK path traversal: {path!r}")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as fh:
            fh.write(data)
        written.append(dest)
    return written
