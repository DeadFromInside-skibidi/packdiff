# Changelog

## 0.1.0

Initial public release.

### Added
- Byte-reproducible Godot `.pck` (`GDPC` v1/v2) serializer, parser, and MD5 verifier (`packdiff.gdpc`).
- Timestamp-normalized `.zip` rebuilder, SHA-256 verified `PKDF` block delta codec, and entry-level `--pck-diff` packager (`packdiff.delta`).
- CLI (`packdiff`) and reproducibility/delta tests (`tests/test_packdiff.py`).
