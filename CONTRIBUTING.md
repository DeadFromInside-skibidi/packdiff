# Contributing to PackDiff

Thanks for helping improve **PackDiff**! Keep Godot `.pck` (`GDPC`) reproducibility, ZIP normalization, and `PKDF` delta patching purely stdlib and deterministic across Windows, Linux, and macOS.

## Setup

```powershell
git clone https://github.com/DeadFromInside-skibidi/packdiff
cd packdiff
python -m venv .venv
.venv\Scripts\activate
pip install -e .
python -m unittest discover -s tests -v
```

## Codebase Map

| Module | Role |
|---|---|
| `packdiff/gdpc.py` | Godot `.pck` (`GDPC` v1/v2) reader, sorted deterministic builder/repacker, dir packer & extractor |
| `packdiff/delta.py` | Deterministic ZIP repacker, rolling-hash `PKDF` delta encoder/applier & `--pck-diff` round-trip |
| `packdiff/inspector.py` | Auto-detecting inspector, multi-target verifier & traversal-safe extractor |
| `packdiff/gui.py` | Windows-10-style Tkinter desktop GUI (`packdiff gui` / `packdiff-gui`) |
| `packdiff/__main__.py` | `packdiff` CLI entrypoint |

## Guidelines

- **Pure stdlib runtime:** Zero third-party dependencies.
- **Thread-safe GUI:** Snapshot Tk variables on the main thread before spawning worker threads, and return updates through a `queue.Queue` polled by `root.after()`.
- **Line endings:** Keep `.py`, `.toml`, `.yml`, `.md` files with LF (`\n`) per `.gitattributes`.
