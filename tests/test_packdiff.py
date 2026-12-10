"""Offline tests for packdiff (Godot .pck GDPC v2, reproducible ZIP, PKDF delta)."""

from __future__ import annotations

import hashlib
import io
import os
import unittest
import zipfile

from packdiff.delta import apply_delta, diff_binary, diff_pck_archives, repack_deterministic_zip
from packdiff.gdpc import PckEntry, build_pck, parse_and_verify_pck, repack_pck


class TestPackDiff(unittest.TestCase):
    def test_godot_pck_reproducibility_and_entry_diff(self):
        e1 = [PckEntry("res://z.txt", b"Z" * 16384), PckEntry("res://a.bin", b"A" * 32768)]
        e2 = [PckEntry("res://a.bin", b"A" * 32768), PckEntry("res://z.txt", b"Z" * 16384)]
        p1 = build_pck(e1, format_version=2, engine_version=(4, 3, 0))
        p2 = build_pck(e2, format_version=2, engine_version=(4, 3, 0))
        # Regardless of input order, output PCK must be byte-identical
        self.assertEqual(p1, p2)

        info = parse_and_verify_pck(p1)
        self.assertEqual(info["files"]["res://a.bin"], b"A" * 32768)
        self.assertEqual(repack_pck(p1), p1)

        # Updating a single tiny asset creates a tiny binary delta & tiny entry diff
        p_upd = build_pck([
            PckEntry("res://a.bin", b"A" * 32768),
            PckEntry("res://z.txt", b"Z" * 16384),
            PckEntry("res://patch.txt", b"hotfix 1.0.1"),
        ])
        delta = diff_binary(p1, p_upd, block_size=2048)
        self.assertLess(len(delta), len(p_upd) // 2)
        self.assertEqual(apply_delta(p1, delta), p_upd)

        pck_diff = diff_pck_archives(p1, p_upd)
        with zipfile.ZipFile(io.BytesIO(pck_diff), "r") as zf:
            self.assertEqual(len([n for n in zf.namelist() if n.startswith("files/")]), 1)

    def test_deterministic_zip_repack_and_corrupt_patch(self):
        b1, b2 = io.BytesIO(), io.BytesIO()
        with zipfile.ZipFile(b1, "w") as z:
            z.writestr(zipfile.ZipInfo("b.txt", (2020, 5, 1, 1, 0, 0)), b"two")
            z.writestr(zipfile.ZipInfo("a.txt", (2020, 5, 1, 2, 0, 0)), b"one")
        with zipfile.ZipFile(b2, "w") as z:
            z.writestr(zipfile.ZipInfo("a.txt", (2025, 1, 1, 9, 0, 0)), b"one")
            z.writestr(zipfile.ZipInfo("b.txt", (2025, 1, 1, 8, 0, 0)), b"two")
        self.assertEqual(repack_deterministic_zip(b1.getvalue()), repack_deterministic_zip(b2.getvalue()))

        patch = diff_binary(b"OLD" * 3000, b"NEW" * 3000, block_size=1024)
        with self.assertRaises(ValueError):
            apply_delta(b"WRONG" * 1800, patch)


if __name__ == "__main__":
    unittest.main()
