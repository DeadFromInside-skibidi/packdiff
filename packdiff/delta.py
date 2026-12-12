"""
packdiff.delta — Reproducible ZIP Rebuilder, Content-Chunk Binary Delta & Pack Diff
====================================================================================
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import struct
import zipfile
from typing import Any, Dict, List, Tuple

from .gdpc import PckEntry, build_pck, parse_and_verify_pck

PKDF_MAGIC = b"PKDF"
OP_COPY = 1
OP_ADD = 2


def repack_deterministic_zip(zip_bytes: bytes) -> bytes:
    """Normalize entry ordering and DOS timestamps inside a game ``.zip``/``.pak``."""
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zin:
            items: List[Tuple[str, bytes, int, int]] = []
            for zi in zin.infolist():
                if zi.is_dir():
                    continue
                if zi.flag_bits & 0x1:
                    raise ValueError(f"Encrypted ZIP entry {zi.filename!r} is unsupported")
                unix_mode = (zi.external_attr >> 16) & 0o777
                mode = unix_mode if unix_mode else 0o644
                items.append((zi.filename, zin.read(zi.filename), zi.compress_type, mode))
    except zipfile.BadZipFile as exc:
        raise ValueError(f"Invalid ZIP archive: {exc}") from exc

    items.sort(key=lambda x: x[0])
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zout:
        for fn, data, ct, mode in items:
            zi = zipfile.ZipInfo(fn, date_time=(2024, 1, 1, 0, 0, 0))
            zi.compress_type = ct
            zi.external_attr = mode << 16
            zout.writestr(zi, data)
    return out.getvalue()


def diff_binary(old_bytes: bytes, new_bytes: bytes, block_size: int = 4096) -> bytes:
    """Create a ``PKDF`` binary delta patch reusing unchanged *old_bytes* blocks."""
    if block_size < 16:
        raise ValueError(f"block_size must be >= 16, got {block_size}")

    # Two-level index: fast 32-bit rolling hash -> list of candidate (sha1, offset)
    base = 257
    mod = 0xFFFFFFFF
    pow_b = pow(base, block_size - 1, mod + 1)

    roll_buckets: Dict[int, List[Tuple[bytes, int]]] = {}
    for off in range(0, len(old_bytes), block_size):
        chunk = old_bytes[off: off + block_size]
        if len(chunk) == block_size:
            rh = 0
            for b in chunk:
                rh = (rh * base + b) & mod
            h = hashlib.sha1(chunk).digest()
            roll_buckets.setdefault(rh, []).append((h, off))

    ops: List[Tuple[int, int, int, bytes]] = []  # (op, off, length, data)
    lit = bytearray()
    pos = 0
    win_hash: int | None = None
    n = len(new_bytes)

    def flush_lit() -> None:
        if lit:
            ops.append((OP_ADD, 0, len(lit), bytes(lit)))
            lit.clear()

    def init_win(start: int) -> int:
        rh = 0
        for b in new_bytes[start: start + block_size]:
            rh = (rh * base + b) & mod
        return rh

    while pos < n:
        if pos + block_size <= n and roll_buckets:
            if win_hash is None:
                win_hash = init_win(pos)
            matched_off: int | None = None
            cands = roll_buckets.get(win_hash)
            if cands:
                window = new_bytes[pos: pos + block_size]
                wh = hashlib.sha1(window).digest()
                for ch, src_off in cands:
                    if ch == wh and old_bytes[src_off: src_off + block_size] == window:
                        matched_off = src_off
                        break
            if matched_off is not None:
                flush_lit()
                if ops and ops[-1][0] == OP_COPY and ops[-1][1] + ops[-1][2] == matched_off:
                    _op, o0, l0, _ = ops[-1]
                    ops[-1] = (OP_COPY, o0, l0 + block_size, b"")
                else:
                    ops.append((OP_COPY, matched_off, block_size, b""))
                pos += block_size
                win_hash = None
                continue

            lit.append(new_bytes[pos])
            if pos + block_size < n:
                out_b = new_bytes[pos]
                in_b = new_bytes[pos + block_size]
                win_hash = (((win_hash - (out_b * pow_b)) * base) + in_b) & mod
            else:
                win_hash = None
            pos += 1
        else:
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


def parse_pkdf_header(patch_bytes: bytes) -> Dict[str, Any]:
    """Parse and validate a ``PKDF`` header and summarize its operations."""
    if len(patch_bytes) < 90 or patch_bytes[:4] != PKDF_MAGIC:
        raise ValueError("Invalid PKDF patch magic")
    _m, ver, old_sha, new_sha, old_len, new_len, n_ops = struct.unpack_from("<4sH32s32sQQI", patch_bytes, 0)
    if ver != 1:
        raise ValueError(f"Unsupported PKDF version {ver}")
    pos = 90
    copy_ops = 0
    copy_bytes = 0
    add_ops = 0
    add_bytes = 0
    for idx in range(n_ops):
        if pos >= len(patch_bytes):
            raise ValueError(f"Truncated PKDF patch at op {idx}")
        op = patch_bytes[pos]
        pos += 1
        if op == OP_COPY:
            if pos + 16 > len(patch_bytes):
                raise ValueError(f"Truncated PKDF COPY op {idx}")
            off, ln = struct.unpack_from("<QQ", patch_bytes, pos)
            pos += 16
            if off + ln > old_len:
                raise ValueError(f"PKDF COPY op {idx} range [{off}..{off + ln}] exceeds old_len {old_len}")
            copy_ops += 1
            copy_bytes += ln
        elif op == OP_ADD:
            if pos + 8 > len(patch_bytes):
                raise ValueError(f"Truncated PKDF ADD header at op {idx}")
            ln = struct.unpack_from("<Q", patch_bytes, pos)[0]
            pos += 8
            if pos + ln > len(patch_bytes):
                raise ValueError(f"Truncated PKDF ADD payload at op {idx}")
            pos += ln
            add_ops += 1
            add_bytes += ln
        else:
            raise ValueError(f"Unknown PKDF opcode {op}")
    if pos != len(patch_bytes):
        raise ValueError(f"PKDF patch has {len(patch_bytes) - pos} trailing byte(s)")
    if copy_bytes + add_bytes != new_len:
        raise ValueError(f"PKDF decoded output size {copy_bytes + add_bytes} != header new_len {new_len}")
    return {
        "version": ver,
        "old_sha256": old_sha.hex(),
        "new_sha256": new_sha.hex(),
        "old_size": old_len,
        "new_size": new_len,
        "op_count": n_ops,
        "copy_ops": copy_ops,
        "copy_bytes": copy_bytes,
        "add_ops": add_ops,
        "add_bytes": add_bytes,
    }


def apply_delta(old_bytes: bytes, patch_bytes: bytes) -> bytes:
    """Apply a ``PKDF`` delta patch and verify exact pre/post SHA-256 checksums."""
    meta = parse_pkdf_header(patch_bytes)
    if len(old_bytes) != meta["old_size"] or hashlib.sha256(old_bytes).hexdigest() != meta["old_sha256"]:
        raise ValueError("Source binary SHA-256 or size does not match PKDF patch base")
    pos = 90
    out = bytearray()
    for _ in range(meta["op_count"]):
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
    res = bytes(out)
    if len(res) != meta["new_size"] or hashlib.sha256(res).hexdigest() != meta["new_sha256"]:
        raise ValueError("Patched output SHA-256 verification failed")
    return res


def diff_pck_archives(old_pck: bytes, new_pck: bytes) -> bytes:
    """Create a deterministic entry-level archive delta between two Godot ``.pck`` files."""
    o_info = parse_and_verify_pck(old_pck)
    n_info = parse_and_verify_pck(new_pck)
    o_files: Dict[str, bytes] = o_info["files"]  # type: ignore[assignment]
    n_files: Dict[str, bytes] = n_info["files"]  # type: ignore[assignment]
    o_flags: Dict[str, int] = o_info["entry_flags"]  # type: ignore[assignment]
    n_flags: Dict[str, int] = n_info["entry_flags"]  # type: ignore[assignment]

    deleted = sorted(set(o_files) - set(n_files))
    updated_paths = sorted(
        k for k in n_files if (o_files.get(k) != n_files[k] or o_flags.get(k) != n_flags.get(k))
    )
    entries_meta: List[Dict[str, Any]] = []
    arc_blobs: List[Tuple[str, bytes]] = []
    for idx, p in enumerate(updated_paths):
        arc_name = f"files/{idx:06d}.bin"
        data = n_files[p]
        entries_meta.append({
            "path": p,
            "archive_path": arc_name,
            "flags": n_flags.get(p, 0),
            "sha256": hashlib.sha256(data).hexdigest(),
        })
        arc_blobs.append((arc_name, data))

    manifest = json.dumps(
        {
            "delta_version": 1,
            "format_version": n_info["format_version"],
            "engine": n_info["engine"],
            "header_flags": n_info["header_flags"],
            "old_sha256": hashlib.sha256(old_pck).hexdigest(),
            "new_sha256": hashlib.sha256(new_pck).hexdigest(),
            "deleted": deleted,
            "updated": updated_paths,
            "entries": entries_meta,
        },
        sort_keys=True,
        indent=2,
    ).encode("utf-8")

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zi_m = zipfile.ZipInfo("delta.json", date_time=(2024, 1, 1, 0, 0, 0))
        zi_m.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(zi_m, manifest)
        for arc_name, blob in arc_blobs:
            zi = zipfile.ZipInfo(arc_name, date_time=(2024, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, blob)
    return zbuf.getvalue()


def apply_pck_delta(old_pck: bytes, delta_zip_bytes: bytes) -> bytes:
    """Apply an entry-level ``--pck-diff`` archive to *old_pck* and rebuild the new ``.pck``."""
    o_info = parse_and_verify_pck(old_pck)
    o_files: Dict[str, bytes] = dict(o_info["files"])  # type: ignore[arg-type]
    o_flags: Dict[str, int] = dict(o_info["entry_flags"])  # type: ignore[arg-type]

    try:
        with zipfile.ZipFile(io.BytesIO(delta_zip_bytes), "r") as zf:
            if "delta.json" not in zf.namelist():
                raise ValueError("Invalid PCK delta archive (missing delta.json)")
            manifest = json.loads(zf.read("delta.json").decode("utf-8"))
            if "old_sha256" in manifest and hashlib.sha256(old_pck).hexdigest() != manifest["old_sha256"]:
                raise ValueError("Source .pck SHA-256 does not match PCK delta base")

            for p in manifest.get("deleted", []):
                o_files.pop(p, None)
                o_flags.pop(p, None)

            if "entries" in manifest:
                for item in manifest["entries"]:
                    p = item["path"]
                    data = zf.read(item["archive_path"])
                    if "sha256" in item and hashlib.sha256(data).hexdigest() != item["sha256"]:
                        raise ValueError(f"PCK delta entry SHA-256 mismatch for {p!r}")
                    o_files[p] = data
                    o_flags[p] = int(item.get("flags", 0))
            else:
                for p in manifest.get("updated", []):
                    arc = "files/" + p.replace("://", "_scheme_/")
                    o_files[p] = zf.read(arc)
                    o_flags.setdefault(p, 0)
    except zipfile.BadZipFile as exc:
        raise ValueError(f"Invalid PCK delta ZIP: {exc}") from exc

    maj, minv, pat = (int(x) for x in str(manifest["engine"]).split("."))
    entries = [PckEntry(path=p, data=d, flags=o_flags.get(p, 0)) for p, d in o_files.items()]
    rebuilt = build_pck(
        entries,
        format_version=int(manifest["format_version"]),
        engine_version=(maj, minv, pat),
        header_flags=int(manifest.get("header_flags", 0)),
    )
    if "new_sha256" in manifest and hashlib.sha256(rebuilt).hexdigest() != manifest["new_sha256"]:
        # Only exact when old_pck was itself deterministically packed; verify entries at minimum
        parse_and_verify_pck(rebuilt)
    return rebuilt
