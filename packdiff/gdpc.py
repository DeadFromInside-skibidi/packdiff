"""
packdiff.gdpc — Godot .pck (GDPC v1/v2) Parser, Deterministic Rebuilder & Verifier
==================================================================================
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from typing import Dict, List, Tuple

GDPC_MAGIC = b"GDPC"


@dataclass
class PckEntry:
    path: str
    data: bytes
    flags: int = 0


def build_pck(
    entries: List[PckEntry],
    *,
    format_version: int = 2,
    engine_version: Tuple[int, int, int] = (4, 3, 0),
) -> bytes:
    """Serialize *entries* deterministically (sorted by path) into a Godot ``GDPC`` archive."""
    sorted_entries = sorted(entries, key=lambda e: e.path)
    maj, minv, pat = engine_version

    # Header sizes:
    # magic(4) + fmt_ver(4) + eng(12) + [flags(4) + file_base(8) if v2] + reserved(64) + file_count(4)
    hdr_prefix = struct.pack("<4sIIII", GDPC_MAGIC, format_version, maj, minv, pat)
    if format_version >= 2:
        hdr_extra = struct.pack("<IQ", 0, 0)  # placeholder file_base at offset 24
        file_base_pos = len(hdr_prefix) + 4
    else:
        hdr_extra = b""
        file_base_pos = -1

    # Compute exact index table length first so v2 relative offsets are exact
    index_specs: List[Tuple[bytes, int, bytes, int]] = []
    idx_size = 0
    for e in sorted_entries:
        pb = e.path.encode("utf-8")
        # Godot pads path string bytes cleanly up to 4-byte boundary (adding trailing NUL pad)
        padded_len = ((len(pb) + 3) // 4) * 4 or 4
        if len(pb) == padded_len:
            padded_len += 4
        padded_path = pb.ljust(padded_len, b"\x00")
        md5 = hashlib.md5(e.data).digest()
        idx_size += 4 + len(padded_path) + 8 + 8 + 16 + (4 if format_version >= 2 else 0)
        index_specs.append((padded_path, len(e.data), md5, e.flags))

    hdr_total = len(hdr_prefix) + len(hdr_extra) + 64 + 4 + idx_size
    file_base = (hdr_total + 15) & ~15

    # Fill payload bytes sequentially in exact sorted order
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
        out.extend(struct.pack("<IQ", 0, file_base))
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
    pos = 20
    if fmt_ver >= 2:
        _fl, file_base = struct.unpack_from("<IQ", data, pos)
        pos += 12
    else:
        file_base = 0
    pos += 64  # reserved
    file_count = struct.unpack_from("<I", data, pos)[0]
    pos += 4

    files: Dict[str, bytes] = {}
    for _ in range(file_count):
        plen = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        path = data[pos: pos + plen].rstrip(b"\x00").decode("utf-8", "replace")
        pos += plen
        off, sz, md5 = struct.unpack_from("<QQ16s", data, pos)
        pos += 32
        if fmt_ver >= 2:
            pos += 4
        real_off = (file_base + off) if fmt_ver >= 2 else off
        payload = data[real_off: real_off + sz]
        if len(payload) != sz:
            raise ValueError(f"Truncated PCK payload for {path!r}")
        if hashlib.md5(payload).digest() != md5:
            raise ValueError(f"MD5 checksum mismatch in PCK for {path!r}")
        files[path] = payload
    return {"format_version": fmt_ver, "engine": f"{emaj}.{emin}.{epat}", "files": files}


def repack_pck(pck_bytes: bytes) -> bytes:
    """Re-pack any ``GDPC`` archive into a byte-deterministic sorted layout."""
    info = parse_and_verify_pck(pck_bytes)
    files: Dict[str, bytes] = info["files"]  # type: ignore[assignment]
    maj, minv, pat = (int(x) for x in str(info["engine"]).split("."))
    return build_pck(
        [PckEntry(p, d) for p, d in files.items()],
        format_version=int(info["format_version"]),
        engine_version=(maj, minv, pat),
    )
