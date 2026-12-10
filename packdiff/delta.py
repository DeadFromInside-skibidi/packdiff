"""
packdiff.delta — Reproducible ZIP Rebuilder, Content-Chunk Binary Delta & Pack Diff
====================================================================================
"""

from __future__ import annotations

import hashlib
import io
import json
import struct
import zipfile
from typing import Dict, List, Tuple

from .gdpc import PckEntry, build_pck, parse_and_verify_pck

PKDF_MAGIC = b"PKDF"
OP_COPY = 1
OP_ADD = 2


def repack_deterministic_zip(zip_bytes: bytes) -> bytes:
    """Normalize entry ordering and DOS timestamps inside a game ``.zip``/``.pak``."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zin:
        items = sorted((zi.filename, zin.read(zi.filename), zi.compress_type) for zi in zin.infolist() if not zi.is_dir())
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zout:
        for fn, data, ct in items:
            zi = zipfile.ZipInfo(fn, date_time=(2024, 1, 1, 0, 0, 0))
            zi.compress_type = ct
            zi.external_attr = 0o644 << 16
            zout.writestr(zi, data)
    return out.getvalue()


def diff_binary(old_bytes: bytes, new_bytes: bytes, block_size: int = 4096) -> bytes:
    """Create a ``PKDF`` binary delta patch reusing unchanged *old_bytes* blocks."""
    index: Dict[bytes, int] = {}
    for off in range(0, len(old_bytes), block_size):
        chunk = old_bytes[off: off + block_size]
        if len(chunk) == block_size:
            h = hashlib.sha1(chunk).digest()
            if h not in index:
                index[h] = off

    ops: List[Tuple[int, int, int, bytes]] = []  # (op, off, length, data)
    lit = bytearray()
    pos = 0

    def flush_lit() -> None:
        if lit:
            ops.append((OP_ADD, 0, len(lit), bytes(lit)))
            lit.clear()

    while pos < len(new_bytes):
        if pos + block_size <= len(new_bytes):
            h = hashlib.sha1(new_bytes[pos: pos + block_size]).digest()
            if h in index:
                src_off = index[h]
                if old_bytes[src_off: src_off + block_size] == new_bytes[pos: pos + block_size]:
                    flush_lit()
                    if ops and ops[-1][0] == OP_COPY and ops[-1][1] + ops[-1][2] == src_off:
                        _op, o0, l0, _ = ops[-1]
                        ops[-1] = (OP_COPY, o0, l0 + block_size, b"")
                    else:
                        ops.append((OP_COPY, src_off, block_size, b""))
                    pos += block_size
                    continue
        lit.append(new_bytes[pos])
        pos += 1
    flush_lit()

    old_sha = hashlib.sha256(old_bytes).digest()
    new_sha = hashlib.sha256(new_bytes).digest()
    body = bytearray()
    for op, off, ln, payload in ops:
        if op == OP_COPY:
            body.extend(struct.pack("<BQQ", OP_COPY, off, ln))
        else:
            body.extend(struct.pack("<BQ", OP_ADD, ln))
            body.extend(payload)
    hdr = struct.pack("<4sH32s32sQQI", PKDF_MAGIC, 1, old_sha, new_sha, len(old_bytes), len(new_bytes), len(ops))
    return hdr + bytes(body)


def apply_delta(old_bytes: bytes, patch_bytes: bytes) -> bytes:
    """Apply a ``PKDF`` delta patch and verify exact pre/post SHA-256 checksums."""
    if len(patch_bytes) < 90 or patch_bytes[:4] != PKDF_MAGIC:
        raise ValueError("Invalid PKDF patch magic")
    _m, ver, old_sha, new_sha, old_len, new_len, n_ops = struct.unpack_from("<4sH32s32sQQI", patch_bytes, 0)
    if ver != 1:
        raise ValueError(f"Unsupported PKDF version {ver}")
    if len(old_bytes) != old_len or hashlib.sha256(old_bytes).digest() != old_sha:
        raise ValueError("Source binary SHA-256 or size does not match PKDF patch base")
    pos = 90
    out = bytearray()
    for _ in range(n_ops):
        op = patch_bytes[pos]
        pos += 1
        if op == OP_COPY:
            off, ln = struct.unpack_from("<QQ", patch_bytes, pos)
            pos += 16
            out.extend(old_bytes[off: off + ln])
        elif op == OP_ADD:
            ln = struct.unpack_from("<Q", patch_bytes, pos)[0]
            pos += 8
            out.extend(patch_bytes[pos: pos + ln])
            pos += ln
        else:
            raise ValueError(f"Unknown PKDF opcode {op}")
    res = bytes(out)
    if len(res) != new_len or hashlib.sha256(res).digest() != new_sha:
        raise ValueError("Patched output SHA-256 verification failed")
    return res


def diff_pck_archives(old_pck: bytes, new_pck: bytes) -> bytes:
    """Create a minimal entry-level archive delta between two Godot ``.pck`` files."""
    o_info = parse_and_verify_pck(old_pck)
    n_info = parse_and_verify_pck(new_pck)
    o_files: Dict[str, bytes] = o_info["files"]  # type: ignore[assignment]
    n_files: Dict[str, bytes] = n_info["files"]  # type: ignore[assignment]

    deleted = sorted(set(o_files) - set(n_files))
    updated: Dict[str, bytes] = {k: v for k, v in n_files.items() if o_files.get(k) != v}
    manifest = json.dumps({
        "format_version": n_info["format_version"],
        "engine": n_info["engine"],
        "deleted": deleted,
        "updated": sorted(updated),
        "new_sha256": hashlib.sha256(new_pck).hexdigest(),
    }).encode("utf-8")

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("delta.json", manifest)
        for p, d in updated.items():
            zf.writestr("files/" + p.replace("://", "_scheme_/"), d)
    return zbuf.getvalue()
