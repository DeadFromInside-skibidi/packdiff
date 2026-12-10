# Contributing to PackDiff

Thanks for helping improve **PackDiff**! Keep Godot `.pck` (`GDPC`) reproducibility, ZIP normalization, and `PKDF` delta patching purely stdlib and deterministic across Windows, Linux, and macOS.

## Setup

```powershell
git clone https://github.com/DeadFromInside-skibidi/packdiff
cd packdiff
pip install -e .
python -m unittest discover -s tests -v
```

## Codebase Map

| Module | Role |
|---|---|
| `packdiff/gdpc.py` | Godot `.pck` (`GDPC` v1/v2) reader, sorted deterministic builder & MD5 verifier |
| `packdiff/delta.py` | Deterministic ZIP repacker, `PKDF` block delta encoder/applier & `--pck-diff` generator |
| `packdiff/__main__.py` | `packdiff` CLI entrypoint |
