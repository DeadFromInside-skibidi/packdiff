"""packdiff — Deterministic Godot .pck & ZIP rebuilder + binary delta patcher."""

from __future__ import annotations

__version__ = "0.2.0"

from .delta import (
    PKDF_MAGIC,
    apply_delta,
    apply_pck_delta,
    diff_binary,
    diff_pck_archives,
    parse_pkdf_header,
    repack_deterministic_zip,
)
from .gdpc import GDPC_MAGIC, PckEntry, build_pck, build_pck_from_dir, extract_pck_to_dir, parse_and_verify_pck, repack_pck
from .inspector import detect_kind, extract_target, inspect_target, verify_target

__all__ = [
    "__version__",
    "GDPC_MAGIC",
    "PKDF_MAGIC",
    "PckEntry",
    "build_pck",
    "build_pck_from_dir",
    "extract_pck_to_dir",
    "parse_and_verify_pck",
    "repack_pck",
    "repack_deterministic_zip",
    "diff_binary",
    "parse_pkdf_header",
    "apply_delta",
    "diff_pck_archives",
    "apply_pck_delta",
    "detect_kind",
    "inspect_target",
    "verify_target",
    "extract_target",
]
