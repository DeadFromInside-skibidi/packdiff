<div align="center">

# 🎮 PackDiff

### Deterministic Game `.pck` (`GDPC`) & `.zip` Rebuilder + SHA-256 `PKDF` Binary Delta Patcher

*Make Godot `.pck` (`GDPC` v1/v2) and `.zip` builds byte-reproducible regardless of file timestamps or walk order, and generate compact SHA-256-verified `PKDF` binary deltas or per-entry `.pck` patches instead of re-shipping multi-gigabyte archives*

[![CI](https://github.com/DeadFromInside-skibidi/packdiff/actions/workflows/ci.yml/badge.svg)](https://github.com/DeadFromInside-skibidi/packdiff/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://python.org)
[![Game Dev Pipeline](https://img.shields.io/badge/Domain-Godot%20PCK%20%2F%20Delta%20Patch-478CBF?logo=godotengine&logoColor=white)](#)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Pure%20Stdlib-2ea44f)](#)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[Plain-English Guide](#-plain-english-guide) · [Why PackDiff?](#-why-packdiff) · [Architecture](#-architecture-explained) · [Core Logic](#-core-logic-explained) · [How to Use](#-how-to-use) · [CLI Reference](#-cli-reference) · [CI Recipe](#-github-actions-ci-recipe) · [FAQ](#-troubleshooting--faq)

</div>

---

## 🌍 Plain-English Guide

Indie game developers frequently fix a single 2 KB bug in a script or level, export a new Godot `.pck` or asset `.zip`, and accidentally force every player on Steam, itch.io, or their custom launcher to download a massive **1.5 GB patch**. Why? Because filesystem timestamps (`mtime`) or arbitrary directory walk order shift every file offset inside the pack file, making almost every byte in the archive look completely "different" to naive diff/CDN tools.

**PackDiff** attacks the problem at both ends in pure Python:
1. It reads `.pck` (`GDPC`) and `.zip` packs, sorts every entry deterministically, zeroes timestamp noise, aligns payloads cleanly, and verifies MD5 entry digests — guaranteeing **byte-identical archives across OSes**.
2. It builds either chunk-indexed **`PKDF` binary delta patches** (with SHA-256 pre- and post-verification!) or **entry-level `--pck-diff` patches** containing *only* changed files inside `res://`.

---

## 💡 Why PackDiff?

| Unordered Archive Exports | PackDiff |
|---|---|
| Re-exporting swaps file order or embeds current DOS timestamps | Sorts entries by POSIX path & normalizes ZIP DOS dates (`2024-01-01 00:00:00`) |
| 1-byte patch forces multi-hundred-MB downloads when offsets shift | `PKDF` block index reuses matching blocks via `COPY` ops (`4 KiB` / custom block size) |
| Blindly applying binary patches risks silent game corruption | `PKDF` header verifies both source input SHA-256 and restored output SHA-256 |

---

## 🏗️ Architecture Explained

```mermaid
flowchart LR
    OLD["game_v1.pck / .zip"] -->|repack| DET["packdiff.gdpc / delta<br/>Sorted POSIX Entries + MD5<br/>Verify + Normalized Timestamps"]
    NEW["game_v2.pck / .zip"] --> DET
    OLD -->|diff| DIFF["packdiff.delta<br/>Chunk SHA-1 Index + COPY/ADD<br/>PKDF Patch + Pre/Post SHA-256"]
    NEW --> DIFF
    OLD -->|--pck-diff| EDIFF["Entry-Aware Diff Archive<br/>Changed Entries + delta.json"]
    DIFF -->|apply| APP["Verified game_v2 Restored"]
```

| Module | Responsibility |
|---|---|
| `packdiff/gdpc.py` | Godot `.pck` (`GDPC` v1 & v2) binary reader, deterministic sorted rebuilder, 8-byte payload aligner & per-entry MD5 verifier |
| `packdiff/delta.py` | Normalized `.zip` rebuilder, chunk-indexed `PKDF` binary delta encoder/applier (SHA-256 pre/post checks) & `--pck-diff` entry diff packager |
| `packdiff/__main__.py` | CLI entrypoint (`inspect`, `repack`, `diff`, `apply`) |

---

## ⚙️ Core Logic Explained

1. **Byte-Reproducible Godot `GDPC` Layout (`packdiff.gdpc`)**: Reads every entry's path, offset (`file_base + off` in v2), size, and MD5 checksum, verifies integrity, sorts entries lexicographically by `path`, pads path strings cleanly to 4-byte multiples, aligns payloads to 8 bytes, and packs the directory table before writing payloads sequentially.
2. **Indexed Block Delta (`packdiff.delta`)**: Builds a SHA-1 block lookup table over `old_bytes` chunks (`block_size`, default `4096`), scans `new_bytes` coalescing contiguous unchanged runs into compact `OP_COPY(offset, length)` records while storing modified bytes in `OP_ADD(len, bytes)` records. The 90-byte `PKDF` header records both `old_sha256` and `new_sha256` so `apply_delta()` refuses wrong base files and detects corrupt output immediately.
3. **Entry-Level `--pck-diff`**: Compares file maps (`{path: bytes}`) between two `.pck` releases directly and zips only new/updated entries alongside a JSON deletion manifest (`delta.json`).

---

## 🚀 How to Use

```powershell
pip install git+https://github.com/DeadFromInside-skibidi/packdiff

# 1. Inspect & verify a Godot .pck archive
packdiff inspect game.pck

# 2. Repack a .pck or .zip into byte-reproducible output
packdiff repack game.pck -o game.repro.pck

# 3. Generate a compact SHA-256-verified binary patch (or entry-level --pck-diff)
packdiff diff game_v1.pck game_v2.pck -o update.pkdf
packdiff diff game_v1.pck game_v2.pck -o update_entries.zip --pck-diff

# 4. Apply & SHA-256 verify patch cleanly
packdiff apply game_v1.pck update.pkdf -o game_v2_restored.pck
```

<details>
<summary>📋 Sample Output (<code>packdiff inspect</code>, <code>diff</code> &amp; <code>apply</code>)</summary>

```text
GDPC v2 engine=4.3.0 entries=1
Generated patch -> upd.pkdf (4,309 B)
Applied & SHA-256 verified patch -> v2_restored.pck (4,210 B)
```

</details>

---

## 📖 CLI Reference

| Command | Options | Purpose |
|---|---|---|
| `packdiff inspect <pck>` | — | Verify every MD5 & inspect Godot `GDPC` version, engine, and entry count |
| `packdiff repack <pck\|zip>` | `-o <out>` *(req)* | Rebuild sorted byte-reproducible `.pck` or timestamp-normalized `.zip` |
| `packdiff diff <old> <new>` | `-o <out>` *(req)*, `--pck-diff` | Emit `PKDF` block delta (or per-entry `.pck` diff archive with `--pck-diff`) |
| `packdiff apply <old> <pkdf>` | `-o <out>` *(req)* | Apply `PKDF` patch with exact source & target SHA-256 verification |

---

## 🤖 GitHub Actions CI Recipe

```yaml
- name: Normalize Godot .pck build & generate delta update
  run: |
    pip install git+https://github.com/DeadFromInside-skibidi/packdiff
    packdiff repack build/game.pck -o dist/game.pck
    packdiff diff releases/prev_game.pck dist/game.pck -o dist/patch.pkdf
```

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
