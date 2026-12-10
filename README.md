<div align="center">

# 🎮 PackDiff

### Deterministic Game `.pck`/`.zip` Rebuilder & Binary Delta Patcher

*Make Godot `.pck` (`GDPC`) and `.zip` builds byte-reproducible (`SOURCE_DATE_EPOCH`/sorted), and emit compact SHA-256-verified `PKDF` block deltas instead of re-uploading multi-gigabyte builds*

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://python.org)
[![Dependencies: Pure Stdlib](https://img.shields.io/badge/Dependencies-Pure%20Stdlib-2ea44f)](#)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

</div>

---

## ⚡ Quick Start

```powershell
pip install -e .
packdiff inspect game.pck
packdiff repack game.pck -o game.repro.pck
packdiff diff game_v1.pck game_v2.pck -o update.pkdf
packdiff apply game_v1.pck update.pkdf -o game_v2_restored.pck
```

## 🧪 Testing

```powershell
python -m unittest discover -s tests -v
```
