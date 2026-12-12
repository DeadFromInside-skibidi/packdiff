<div align="center">

# 🎮 PackDiff

### Deterministic Game `.pck` (`GDPC`) & `.zip` Rebuilder + SHA-256 `PKDF` Binary Delta Patcher

*Make Godot `.pck` (`GDPC` v1/v2) and `.zip` builds byte-reproducible regardless of file timestamps or walk order, pack/extract `.pck` directories safely, and generate + apply SHA-256-verified `PKDF` binary deltas or entry-level `--pck-diff` patches*

[![CI](https://github.com/DeadFromInside-skibidi/packdiff/actions/workflows/ci.yml/badge.svg)](https://github.com/DeadFromInside-skibidi/packdiff/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://python.org)
[![Game Dev Pipeline](https://img.shields.io/badge/Domain-Godot%20PCK%20%2F%20Delta%20Patch-478CBF?logo=godotengine&logoColor=white)](#)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Pure%20Stdlib-2ea44f)](#)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[Plain-English Guide](#-plain-english-guide) · [Why PackDiff?](#-why-packdiff) · [Architecture](#-architecture-explained) · [Core Logic](#-core-logic-explained) · [How to Use](#-how-to-use) · [Desktop GUI](#-desktop-gui) · [CLI Reference](#-cli-reference) · [CI Recipe](#-github-actions-ci-recipe)

</div>

---

## 🌍 Plain-English Guide

Indie game developers frequently fix a single 2 KB bug in a script or level, export a new Godot `.pck` or asset `.zip`, and accidentally force every player on Steam, itch.io, or their custom launcher to download a massive **1.5 GB patch**. Why? Because filesystem timestamps (`mtime`) or arbitrary directory walk order shift every file offset inside the pack file, making almost every byte in the archive look completely "different" to naive diff/CDN tools.

**PackDiff** attacks the problem at both ends in pure Python:
1. It packs/repacks `.pck` (`GDPC` v1/v2) and `.zip` packs, preserves entry flags and UNIX executable modes, sorts every entry deterministically, zeroes timestamp noise, aligns payloads cleanly, and verifies MD5/CRC/SHA-256 digests — guaranteeing **byte-identical archives across OSes**.
2. It builds and applies either rolling-hash **`PKDF` binary delta patches** (with strict bounds & SHA-256 pre/post verification!) or **entry-level `--pck-diff` patches** containing *only* changed files inside `res://`.

---

## 💡 Why PackDiff?

| Unordered Archive Exports | PackDiff |
|---|---|
| Re-exporting swaps file order or embeds current DOS timestamps | Sorts entries by POSIX path, preserves entry flags/UNIX `+x` bits & normalizes ZIP DOS dates (`2024-01-01 00:00:00`) |
| 1-byte insertion shifts every offset across a gigabyte archive | Rolling-hash `PKDF` block index detects shifted blocks via `COPY` ops (`O(1)` per byte step) |
| Blindly applying binary or entry patches risks silent game corruption | `PKDF` & `--pck-diff` verify source/target SHA-256s, bounds-check every op & guard against `..` extraction traversal |

---

## 🏗️ Architecture Explained

```mermaid
flowchart LR
    DIR["assets/"] -->|pack| PCK["game.pck (GDPC v1/v2)"]
    OLD["game_v1.pck / .zip"] -->|repack| DET["packdiff.gdpc / delta<br/>Sorted Entries, Flags/Modes Preserved<br/>&amp; MD5/CRC Verify"]
    NEW["game_v2.pck / .zip"] --> DET
    OLD -->|diff| DIFF["packdiff.delta<br/>Rolling-Hash Index + COPY/ADD<br/>PKDF Patch + Pre/Post SHA-256"]
    NEW --> DIFF
    OLD -->|--pck-diff| EDIFF["Entry-Level PCK Delta ZIP<br/>Changed Entries + delta.json"]
    DIFF -->|apply| APP["Verified game_v2 Restored"]
    EDIFF -->|apply| APP
```

| Module | Responsibility |
|---|---|
| `packdiff/gdpc.py` | Bounds-checked Godot `.pck` (`GDPC` v1/v2) parser, deterministic builder/repacker (preserving flags), `build_pck_from_dir()` & traversal-safe `extract_pck_to_dir()` |
| `packdiff/delta.py` | Normalized `.zip` rebuilder (preserving UNIX `+x` modes), rolling-hash `PKDF` binary delta encoder/applier & reversible `--pck-diff` (`diff_pck_archives` / `apply_pck_delta`) |
| `packdiff/inspector.py` | Magic-first detector (`gdpc`, `zip`, `pkdf`, `pck_delta`), inspector, multi-target verifier & safe extractor |
| `packdiff/gui.py` | Windows-10-style Tkinter desktop GUI (`packdiff gui` / `packdiff-gui`) |
| `packdiff/__main__.py` | CLI entrypoint (`inspect`, `verify`, `repack`, `pack`, `extract`, `diff`, `apply`, `gui`) |

---

## ⚙️ Core Logic Explained

1. **Byte-Reproducible Godot `GDPC` Layout (`packdiff.gdpc`)**: Validates `GDPC` headers (`fmt_ver` 1 or 2), rejects encrypted/truncated/implausible directory tables cleanly, verifies every entry's MD5, preserves `header_flags` & per-entry `flags` across `repack_pck()`, sorts entries lexicographically by path, pads path strings to 4-byte multiples, aligns payloads to 8 bytes, and guards `extract_pck_to_dir()` against `..` path traversal.
2. **Rolling-Hash `PKDF` Block Delta (`packdiff.delta`)**: Indexes `old_bytes` chunks with a 32-bit rolling hash + SHA-1 verification table, slides byte-by-byte over `new_bytes` in `O(1)` per step so shifted blocks after insertions still match cleanly into `OP_COPY` runs, and bounds-checks every `COPY`/`ADD` op plus trailing bytes and pre/post SHA-256 checksums in `parse_pkdf_header()` / `apply_delta()`.
3. **Reversible Entry-Level `--pck-diff`**: Compares file maps + flags between two `.pck` releases, packs changed files deterministically alongside `delta.json` (`old_sha256`, `new_sha256`, per-entry `sha256`, `deleted`), and reconstructs the new `.pck` reproducibly via `apply_pck_delta()` (auto-selected by `packdiff apply`).

---

## 🚀 How to Use

```powershell
pip install git+https://github.com/DeadFromInside-skibidi/packdiff

# 1. Inspect or verify any .pck, .zip, .pkdf, or --pck-diff archive
packdiff inspect game.pck --json
packdiff verify game.pck update.pkdf update_entries.zip

# 2. Pack a directory into a .pck, repack reproducibly, or extract safely
packdiff pack assets/ -o game.pck --engine 4.3.0
packdiff repack game.pck -o game.repro.pck
packdiff extract game.pck -o extracted_assets/

# 3. Generate a compact SHA-256-verified binary delta or entry-level --pck-diff
packdiff diff game_v1.pck game_v2.pck -o update.pkdf --block-size 4096
packdiff diff game_v1.pck game_v2.pck -o update_entries.zip --pck-diff

# 4. Apply either patch kind cleanly (auto-detected)
packdiff apply game_v1.pck update.pkdf -o game_v2_restored.pck
packdiff apply game_v1.pck update_entries.zip -o game_v2_restored.pck
```

---

## 🖥️ Desktop GUI

Launch the pure-stdlib Tkinter desktop tool with `packdiff gui` or `packdiff-gui`:

- **Inspect, Verify & Repack**: Inspect or verify `.pck`, `.zip`, `.pkdf`, and `--pck-diff` files, repack archives deterministically, extract files safely, or pack an asset folder directly into `.pck`.
- **Diff & Apply Patch**: Generate `PKDF` binary deltas (with configurable block size) or `--pck-diff` archives, or apply either patch type with automatic SHA-256 verification.

---

## 📖 CLI Reference

| Command | Options | Purpose |
|---|---|---|
| `packdiff inspect <target>` | `--json` | Auto-detect & inspect `.pck`, `.zip`, `.pkdf`, or `--pck-diff` |
| `packdiff verify <target...>` | `--json` | Verify checksums & integrity across 1+ archives/patches (exits `1` on error) |
| `packdiff repack <target>` | `-o <out>` *(req)*, `--json` | Rebuild sorted byte-reproducible `.pck` or timestamp-normalized `.zip` |
| `packdiff pack <dir>` | `-o <out>` *(req)*, `--prefix`, `--engine`, `--format-version`, `--json` | Pack a folder into a deterministic Godot `.pck` |
| `packdiff extract <target>` | `-o <dir>` *(req)*, `--json` | Safely extract `.pck` or `.zip` entries into `<dir>` |
| `packdiff diff <old> <new>` | `-o <out>` *(req)*, `--pck-diff`, `--block-size`, `--json` | Emit `PKDF` block delta or per-entry `.pck` diff archive |
| `packdiff apply <old> <patch>` | `-o <out>` *(req)*, `--json` | Apply `PKDF` or `--pck-diff` patch with SHA-256 verification |
| `packdiff gui` | — | Launch the Windows-10-style Tkinter desktop GUI |

---

## 🤖 GitHub Actions CI Recipe

```yaml
- name: Normalize Godot .pck build & generate delta update
  run: |
    pip install git+https://github.com/DeadFromInside-skibidi/packdiff
    packdiff repack build/game.pck -o dist/game.pck
    packdiff diff releases/prev_game.pck dist/game.pck -o dist/patch.pkdf
    packdiff verify dist/game.pck dist/patch.pkdf --json
```

---

## 🛠️ Limitations

- Encrypted Godot `.pck` directories/entries (`PACK_DIR_ENCRYPTED` / `PACK_FILE_ENCRYPTED`) and encrypted ZIP entries are rejected with explicit errors because PackDiff does not store or accept encryption keys.
- Godot `.pck` format version `3` (introduced in newer Godot 4.5+ exports) is not yet supported (`format_version` `1` and `2` are supported).

---

## 🧪 Development & Testing

```powershell
git clone https://github.com/DeadFromInside-skibidi/packdiff
cd packdiff
pip install -e .
python -m unittest discover -s tests -v
```

## 📄 License

[MIT](LICENSE)
