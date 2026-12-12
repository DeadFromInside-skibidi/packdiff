# Changelog

## 0.2.0

### Fixed
- **Godot `.pck` bounds, flags & `res://` prefix (`packdiff.gdpc`)**: Preserved `header_flags` and per-entry `flags` across `repack_pck()`, validated `format_version` (1/2) and bounds on `file_count`, path lengths, and payloads, rejected duplicate entry paths and encrypted PCK directories/entries, blocked `..` path traversal on extraction, and fixed `build_pck_from_dir()` stripping the second `/` off `res://`.
- **Rolling-hash `PKDF` speed & bounds safety (`packdiff.delta`)**: Replaced per-byte `SHA-1` sliding recomputation in `diff_binary()` with an `O(1)` 32-bit rolling-hash index + `SHA-1` verification, added `parse_pkdf_header()` with strict opcode/offset/trailing-byte bounds checks (preventing out-of-bounds silent `old_bytes` slices), and preserved UNIX executable modes (`0o755`) in `repack_deterministic_zip()`.
- **Deterministic `--pck-diff` timestamps & entry paths (`packdiff.delta`)**: Normalized ZIP timestamps inside `diff_pck_archives()` and stored explicit `entries` metadata with per-entry SHA-256s.

### Added
- **Reversible entry-level PCK patching (`packdiff.delta`)**: Added `apply_pck_delta()` (auto-detected by `packdiff apply`) to apply `--pck-diff` ZIP patches back into a verified `.pck`.
- **Directory packing & safe extraction (`packdiff.gdpc`, `packdiff.inspector`)**: Added `build_pck_from_dir()`, `extract_pck_to_dir()`, and magic-first `detect_kind()` / `inspect_target()` / `verify_target()` / `extract_target()` across `gdpc`, `zip`, `pkdf`, and `pck_delta`.
- **CLI & Desktop Tkinter GUI (`packdiff.__main__`, `packdiff.gui`)**: Added `verify` (multi-target), `pack`, `extract`, `--block-size` on `diff`, `--json` across commands, clean `int` exit codes from `main()`, and `packdiff gui` / `packdiff-gui`.

## 0.1.0

Initial public release.

### Added
- Byte-reproducible Godot `.pck` (`GDPC` v1/v2) serializer, parser, and MD5 verifier (`packdiff.gdpc`).
- Timestamp-normalized `.zip` rebuilder, SHA-256 verified `PKDF` block delta codec, and entry-level `--pck-diff` packager (`packdiff.delta`).
- CLI (`packdiff`) and reproducibility/delta tests (`tests/test_packdiff.py`).
