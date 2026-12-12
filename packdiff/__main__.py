"""
packdiff.__main__ — Command-Line Interface
==========================================
    packdiff inspect game.pck|.zip|.pkdf [--json]
    packdiff verify game.pck ... [--json]
    packdiff repack game.pck|.zip -o game.det.pck|.zip [--json]
    packdiff pack assets_dir/ -o game.pck [--engine 4.3.0] [--json]
    packdiff extract game.pck|.zip -o out_dir/ [--json]
    packdiff diff old.bin new.bin -o update.pkdf [--pck-diff] [--block-size 4096]
    packdiff apply old.bin update.pkdf|.zip -o new.bin
    packdiff gui
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List

from . import __version__
from .delta import (
    PKDF_MAGIC,
    apply_delta,
    apply_pck_delta,
    diff_binary,
    diff_pck_archives,
    repack_deterministic_zip,
)
from .gdpc import build_pck_from_dir, repack_pck
from .inspector import detect_kind, extract_target, inspect_target, verify_target


def _utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


def _format_inspect(info: Dict[str, Any]) -> str:
    kind = info["kind"]
    if kind == "gdpc":
        lines = [
            f"GDPC v{info['format_version']} engine={info['engine']} entries={info['entry_count']} ({info['file_size']:,} B)"
        ]
        for path, sz in list(info["entries"].items())[:40]:
            lines.append(f"  {path:<48} {sz:>10,} B")
        return "\n".join(lines)
    if kind == "pkdf":
        return (
            f"PKDF v{info['version']}: {info['old_size']:,} B -> {info['new_size']:,} B "
            f"({info['op_count']} ops: {info['copy_ops']} COPY={info['copy_bytes']:,} B, "
            f"{info['add_ops']} ADD={info['add_bytes']:,} B)"
        )
    if kind == "pck_delta":
        return (
            f"PCK Delta (GDPC v{info.get('format_version')}, engine={info.get('engine')}): "
            f"{len(info.get('updated', []))} updated, {len(info.get('deleted', []))} deleted"
        )
    if kind == "zip":
        return f"ZIP archive: {info['entry_count']} file(s), {info['file_size']:,} B"
    return json.dumps(info, indent=2)


def main(argv: List[str] | None = None) -> int:
    _utf8_console()
    p = argparse.ArgumentParser(prog="packdiff", description="Deterministic game .pck/.zip rebuilder & binary delta patcher")
    p.add_argument("--version", action="version", version=f"packdiff {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("inspect", help="verify & inspect a .pck, .zip, .pkdf, or --pck-diff archive")
    pi.add_argument("target")
    pi.add_argument("--json", action="store_true", help="output machine-readable JSON")

    pv = sub.add_parser("verify", help="verify checksums & format integrity of one or more targets")
    pv.add_argument("targets", nargs="+", metavar="TARGET")
    pv.add_argument("--json", action="store_true", help="output machine-readable JSON")

    pr = sub.add_parser("repack", help="re-pack a .pck or .zip into byte-reproducible sorted output")
    pr.add_argument("target")
    pr.add_argument("-o", "--output", required=True)
    pr.add_argument("--json", action="store_true", help="output machine-readable JSON")

    pp = sub.add_parser("pack", help="pack a directory into a deterministic Godot .pck archive")
    pp.add_argument("dir")
    pp.add_argument("-o", "--output", required=True)
    pp.add_argument("--prefix", default="res://", help="entry path prefix (default res://)")
    pp.add_argument("--engine", default="4.3.0", help="Godot engine version (e.g. 4.3.0)")
    pp.add_argument("--format-version", type=int, choices=[1, 2], default=2)
    pp.add_argument("--json", action="store_true", help="output machine-readable JSON")

    pe = sub.add_parser("extract", help="extract files from a .pck or .zip archive")
    pe.add_argument("target")
    pe.add_argument("-o", "--output", required=True)
    pe.add_argument("--json", action="store_true", help="output machine-readable JSON")

    pd = sub.add_parser("diff", help="generate a PKDF binary delta (or .pck archive diff with --pck-diff)")
    pd.add_argument("old_file")
    pd.add_argument("new_file")
    pd.add_argument("-o", "--output", required=True)
    pd.add_argument("--pck-diff", action="store_true")
    pd.add_argument("--block-size", type=int, default=4096, help="PKDF chunk size (default 4096)")
    pd.add_argument("--json", action="store_true", help="output machine-readable JSON")

    pa = sub.add_parser("apply", help="apply and verify a PKDF binary delta or --pck-diff archive")
    pa.add_argument("old_file")
    pa.add_argument("patch_file")
    pa.add_argument("-o", "--output", required=True)
    pa.add_argument("--json", action="store_true", help="output machine-readable JSON")

    sub.add_parser("gui", help="launch the PackDiff Tkinter desktop GUI")

    args = p.parse_args(argv)
    try:
        if args.cmd == "gui":
            from .gui import launch_gui

            launch_gui()
            return 0

        if args.cmd == "inspect":
            info = inspect_target(args.target)
            if args.json:
                print(json.dumps(info, indent=2))
            else:
                print(_format_inspect(info))
            return 0

        if args.cmd == "verify":
            results = [verify_target(t) for t in args.targets]
            all_ok = all(r["ok"] for r in results)
            if args.json:
                payload: Any = results[0] if len(results) == 1 else {"ok": all_ok, "results": results}
                print(json.dumps(payload, indent=2))
            else:
                for r in results:
                    if r["ok"]:
                        print(f"✓ valid {r['kind'].upper()} ({r['path']})")
                    else:
                        print(f"✗ invalid {r['kind']} ({r['path']})", file=sys.stderr)
                        for prob in r["problems"]:
                            print(f"  - {prob}", file=sys.stderr)
            return 0 if all_ok else 1

        if args.cmd == "repack":
            with open(args.target, "rb") as fh:
                raw = fh.read()
            kind = detect_kind(args.target, raw)
            out = repack_pck(raw) if kind == "gdpc" else repack_deterministic_zip(raw)
            os.makedirs(os.path.dirname(os.path.abspath(args.output)) or ".", exist_ok=True)
            with open(args.output, "wb") as fh:
                fh.write(out)
            if args.json:
                print(json.dumps({"kind": kind, "output": os.path.abspath(args.output), "bytes": len(out)}, indent=2))
            else:
                print(f"Repacked reproducibly -> {args.output} ({len(out):,} B)")
            return 0

        if args.cmd == "pack":
            parts = tuple(int(x) for x in args.engine.split("."))
            if len(parts) != 3:
                raise ValueError(f"Expected MAJOR.MINOR.PATCH engine version, got {args.engine!r}")
            out = build_pck_from_dir(
                args.dir, prefix=args.prefix, format_version=args.format_version, engine_version=parts
            )
            os.makedirs(os.path.dirname(os.path.abspath(args.output)) or ".", exist_ok=True)
            with open(args.output, "wb") as fh:
                fh.write(out)
            if args.json:
                print(json.dumps({"output": os.path.abspath(args.output), "bytes": len(out)}, indent=2))
            else:
                print(f"Packed directory into GDPC -> {args.output} ({len(out):,} B)")
            return 0

        if args.cmd == "extract":
            res = extract_target(args.target, args.output)
            if args.json:
                print(json.dumps(res, indent=2))
            else:
                print(f"Extracted {len(res['files'])} file(s) from {res['kind']} -> {res['output_dir']}")
            return 0

        if args.cmd == "diff":
            with open(args.old_file, "rb") as fh:
                old_b = fh.read()
            with open(args.new_file, "rb") as fh:
                new_b = fh.read()
            patch = diff_pck_archives(old_b, new_b) if args.pck_diff else diff_binary(old_b, new_b, block_size=args.block_size)
            os.makedirs(os.path.dirname(os.path.abspath(args.output)) or ".", exist_ok=True)
            with open(args.output, "wb") as fh:
                fh.write(patch)
            if args.json:
                print(json.dumps({
                    "mode": "pck_delta" if args.pck_diff else "pkdf",
                    "output": os.path.abspath(args.output),
                    "bytes": len(patch),
                }, indent=2))
            else:
                print(f"Generated patch -> {args.output} ({len(patch):,} B)")
            return 0

        if args.cmd == "apply":
            with open(args.old_file, "rb") as fh:
                old_b = fh.read()
            with open(args.patch_file, "rb") as fh:
                patch_b = fh.read()
            if patch_b[:4] == PKDF_MAGIC:
                new_b = apply_delta(old_b, patch_b)
                mode = "pkdf"
            else:
                new_b = apply_pck_delta(old_b, patch_b)
                mode = "pck_delta"
            os.makedirs(os.path.dirname(os.path.abspath(args.output)) or ".", exist_ok=True)
            with open(args.output, "wb") as fh:
                fh.write(new_b)
            if args.json:
                print(json.dumps({"mode": mode, "output": os.path.abspath(args.output), "bytes": len(new_b)}, indent=2))
            else:
                print(f"Applied & verified {mode} patch -> {args.output} ({len(new_b):,} B)")
            return 0
        return 1
    except KeyboardInterrupt:
        print("ERROR: Interrupted", file=sys.stderr)
        return 130
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
