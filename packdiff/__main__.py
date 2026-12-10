"""
packdiff.__main__ — Command-Line Interface
==========================================
    packdiff inspect game.pck
    packdiff repack game.pck|.zip -o game.det.pck|.zip
    packdiff diff old.bin new.bin -o update.pkdf
    packdiff apply old.bin update.pkdf -o new.bin
"""

from __future__ import annotations

import argparse
import sys
from typing import List

from . import __version__
from .delta import apply_delta, diff_binary, diff_pck_archives, repack_deterministic_zip
from .gdpc import parse_and_verify_pck, repack_pck


def main(argv: List[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="packdiff", description="Deterministic game .pck/.zip rebuilder & binary delta patcher")
    p.add_argument("--version", action="version", version=f"packdiff {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("inspect", help="verify & inspect a Godot .pck archive")
    pi.add_argument("target")

    pr = sub.add_parser("repack", help="re-pack a .pck or .zip into byte-reproducible sorted output")
    pr.add_argument("target")
    pr.add_argument("-o", "--output", required=True)

    pd = sub.add_parser("diff", help="generate a PKDF binary delta (or .pck archive diff with --pck-diff)")
    pd.add_argument("old_file")
    pd.add_argument("new_file")
    pd.add_argument("-o", "--output", required=True)
    pd.add_argument("--pck-diff", action="store_true")

    pa = sub.add_parser("apply", help="apply and SHA-256 verify a PKDF binary delta patch")
    pa.add_argument("old_file")
    pa.add_argument("patch_file")
    pa.add_argument("-o", "--output", required=True)

    args = p.parse_args(argv)
    try:
        if args.cmd == "inspect":
            with open(args.target, "rb") as fh:
                info = parse_and_verify_pck(fh.read())
            print(f"GDPC v{info['format_version']} engine={info['engine']} entries={len(info['files'])}")
        elif args.cmd == "repack":
            with open(args.target, "rb") as fh:
                raw = fh.read()
            out = repack_pck(raw) if args.target.lower().endswith(".pck") else repack_deterministic_zip(raw)
            with open(args.output, "wb") as fh:
                fh.write(out)
            print(f"Repacked reproducibly -> {args.output} ({len(out):,} B)")
        elif args.cmd == "diff":
            with open(args.old_file, "rb") as fh:
                old_b = fh.read()
            with open(args.new_file, "rb") as fh:
                new_b = fh.read()
            patch = diff_pck_archives(old_b, new_b) if args.pck_diff else diff_binary(old_b, new_b)
            with open(args.output, "wb") as fh:
                fh.write(patch)
            print(f"Generated patch -> {args.output} ({len(patch):,} B)")
        elif args.cmd == "apply":
            with open(args.old_file, "rb") as fh:
                old_b = fh.read()
            with open(args.patch_file, "rb") as fh:
                patch_b = fh.read()
            new_b = apply_delta(old_b, patch_b)
            with open(args.output, "wb") as fh:
                fh.write(new_b)
            print(f"Applied & SHA-256 verified patch -> {args.output} ({len(new_b):,} B)")
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
