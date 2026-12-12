"""Offline tests for packdiff (Godot .pck GDPC v1/v2, ZIP, PKDF delta, PCK delta, CLI, GUI)."""

from __future__ import annotations

import io
import json
import os
import shutil
import struct
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout

from packdiff.__main__ import main as cli_main
from packdiff.delta import (
    apply_delta,
    apply_pck_delta,
    diff_binary,
    diff_pck_archives,
    parse_pkdf_header,
    repack_deterministic_zip,
)
from packdiff.gdpc import PckEntry, build_pck, build_pck_from_dir, extract_pck_to_dir, parse_and_verify_pck, repack_pck
from packdiff.inspector import detect_kind, inspect_target, verify_target


class TestPackDiff(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="packdiff_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_godot_pck_reproducibility_flags_v1_and_entry_diff_roundtrip(self):
        e1 = [PckEntry("res://z.txt", b"Z" * 16384, flags=4), PckEntry("res://a.bin", b"A" * 32768)]
        e2 = [PckEntry("res://a.bin", b"A" * 32768), PckEntry("res://z.txt", b"Z" * 16384, flags=4)]
        p1 = build_pck(e1, format_version=2, engine_version=(4, 3, 0))
        p2 = build_pck(e2, format_version=2, engine_version=(4, 3, 0))
        self.assertEqual(p1, p2)

        info = parse_and_verify_pck(p1)
        self.assertEqual(info["files"]["res://a.bin"], b"A" * 32768)
        self.assertEqual(info["entry_flags"]["res://z.txt"], 4)
        self.assertEqual(repack_pck(p1), p1)

        # GDPC v1 round-trip
        p_v1 = build_pck(e1, format_version=1, engine_version=(3, 5, 2))
        self.assertEqual(repack_pck(p_v1), p_v1)

        # Updating + deleting an entry creates a tiny PKDF delta AND reversible PCK entry delta
        p_upd = build_pck([
            PckEntry("res://a.bin", b"A" * 32768),
            PckEntry("res://patch.txt", b"hotfix 1.0.1"),
        ])
        delta = diff_binary(p1, p_upd, block_size=2048)
        self.assertLess(len(delta), len(p_upd) // 2)
        self.assertEqual(apply_delta(p1, delta), p_upd)

        pck_diff = diff_pck_archives(p1, p_upd)
        self.assertEqual(detect_kind("d.zip", pck_diff), "pck_delta")
        self.assertEqual(apply_pck_delta(p1, pck_diff), p_upd)

    def test_pack_dir_extract_and_security_guards(self):
        src = os.path.join(self.tmp, "assets")
        os.makedirs(os.path.join(src, "scenes"))
        with open(os.path.join(src, "scenes", "main.tscn"), "wb") as fh:
            fh.write(b"[gd_scene format=3]\n")

        pck_bytes = build_pck_from_dir(src)
        ext = os.path.join(self.tmp, "ext")
        written = extract_pck_to_dir(pck_bytes, ext)
        self.assertEqual(len(written), 1)
        with open(os.path.join(ext, "scenes", "main.tscn"), "rb") as fh:
            self.assertEqual(fh.read(), b"[gd_scene format=3]\n")

        # Duplicate entry path rejected
        with self.assertRaises(ValueError):
            build_pck([PckEntry("res://dup", b"1"), PckEntry("res://dup", b"2")])

        # Traversal path blocked on extraction
        evil_pck = build_pck([PckEntry("res://../../evil.txt", b"bad")])
        with self.assertRaises(ValueError):
            extract_pck_to_dir(evil_pck, ext)

        # MD5 tampering caught
        bad_pck = bytearray(pck_bytes)
        bad_pck[-1] ^= 0xFF
        with self.assertRaises(ValueError):
            parse_and_verify_pck(bytes(bad_pck))

    def test_rolling_hash_shifted_delta_zip_modes_and_pkdf_bounds(self):
        # Insert 17 bytes at front so every 1024-byte block shifts off alignment
        old_data = os.urandom(64 * 1024)
        new_data = b"INSERTED_HEADER!!" + old_data[:-100] + b"TAIL"
        patch = diff_binary(old_data, new_data, block_size=1024)
        meta = parse_pkdf_header(patch)
        self.assertGreater(meta["copy_bytes"], 50 * 1024)
        self.assertEqual(apply_delta(old_data, patch), new_data)

        # Trailing byte in PKDF rejected
        with self.assertRaises(ValueError):
            apply_delta(old_data, patch + b"\x00")

        # ZIP deterministic repack preserves UNIX executable mode (0o755)
        b1, b2 = io.BytesIO(), io.BytesIO()
        for buf, dt in ((b1, (2020, 5, 1, 1, 0, 0)), (b2, (2025, 1, 1, 9, 0, 0))):
            with zipfile.ZipFile(buf, "w") as z:
                zi_exec = zipfile.ZipInfo("run.sh", dt)
                zi_exec.external_attr = 0o755 << 16
                z.writestr(zi_exec, b"#!/bin/sh\n")
                zi_txt = zipfile.ZipInfo("a.txt", dt)
                z.writestr(zi_txt, b"one")
        r1 = repack_deterministic_zip(b1.getvalue())
        r2 = repack_deterministic_zip(b2.getvalue())
        self.assertEqual(r1, r2)
        with zipfile.ZipFile(io.BytesIO(r1), "r") as zf:
            self.assertEqual((zf.getinfo("run.sh").external_attr >> 16) & 0o777, 0o755)

        bad_patch = diff_binary(b"OLD" * 3000, b"NEW" * 3000, block_size=1024)
        with self.assertRaises(ValueError):
            apply_delta(b"WRONG" * 1800, bad_patch)

    def test_inspector_cli_json_and_gui_import(self):
        p1 = build_pck([PckEntry("res://a.txt", b"hello" * 500)])
        p2 = build_pck([PckEntry("res://a.txt", b"world" * 500), PckEntry("res://b.txt", b"extra")])
        f1 = os.path.join(self.tmp, "v1.pck")
        f2 = os.path.join(self.tmp, "v2.pck")
        dp = os.path.join(self.tmp, "upd.pkdf")
        ep = os.path.join(self.tmp, "upd.zip")
        out_pck = os.path.join(self.tmp, "restored.pck")
        out_ep = os.path.join(self.tmp, "restored_entry.pck")
        with open(f1, "wb") as fh:
            fh.write(p1)
        with open(f2, "wb") as fh:
            fh.write(p2)

        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli_main(["diff", f1, f2, "-o", dp, "--block-size", "512", "--json"]), 0)
            self.assertEqual(cli_main(["diff", f1, f2, "-o", ep, "--pck-diff", "--json"]), 0)
            self.assertEqual(cli_main(["apply", f1, dp, "-o", out_pck, "--json"]), 0)
            self.assertEqual(cli_main(["apply", f1, ep, "-o", out_ep, "--json"]), 0)

        with open(out_pck, "rb") as fh:
            self.assertEqual(fh.read(), p2)
        with open(out_ep, "rb") as fh:
            self.assertEqual(fh.read(), p2)

        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(cli_main(["verify", f1, dp, ep, "--json"]), 0)
        v_rep = json.loads(buf.getvalue())
        self.assertTrue(v_rep["ok"])
        self.assertEqual(len(v_rep["results"]), 3)
        self.assertEqual(inspect_target(dp)["kind"], "pkdf")
        self.assertTrue(verify_target(f2)["ok"])

        import packdiff.gui as gui_mod

        self.assertTrue(callable(gui_mod.launch_gui))


if __name__ == "__main__":
    unittest.main()
