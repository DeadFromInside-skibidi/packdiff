"""
packdiff.gui — Windows-10-Style Tkinter Game Pack Rebuilder & Delta Patcher UI
================================================================================
"""

from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Any, Callable, Tuple

from . import __version__
from .__main__ import _format_inspect
from .delta import PKDF_MAGIC, apply_delta, apply_pck_delta, diff_binary, diff_pck_archives, repack_deterministic_zip
from .gdpc import build_pck_from_dir, repack_pck
from .inspector import detect_kind, extract_target, inspect_target, verify_target


def _apply_win10_style(root: tk.Tk) -> None:
    style = ttk.Style(root)
    for theme in ("vista", "winnative", "clam"):
        if theme in style.theme_names():
            style.theme_use(theme)
            break
    root.configure(bg="#F0F0F0")
    style.configure("TFrame", background="#F0F0F0")
    style.configure("TLabel", background="#F0F0F0", font=("Segoe UI", 9))
    style.configure("Header.TLabel", background="#F0F0F0", font=("Segoe UI", 10, "bold"))
    style.configure("TButton", font=("Segoe UI", 9), padding=(10, 4))


class PackDiffApp:
    """Tkinter desktop window for PackDiff."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"PackDiff {__version__} — Godot .pck & Binary Delta Patcher")
        self.root.geometry("840x580")
        self.root.minsize(720, 480)
        _apply_win10_style(self.root)

        self._queue: queue.Queue[Tuple[str, bool, Any]] = queue.Queue()
        self._busy = False
        self.status_var = tk.StringVar(value="Ready.")
        self._build_ui()
        self.root.after(60, self._poll_queue)

    def _build_ui(self) -> None:
        nb = ttk.Notebook(self.root)
        nb.pack(fill=tk.BOTH, expand=True, padx=10, pady=(10, 4))

        self._build_tab_archive(nb)
        self._build_tab_diff(nb)

        bar = ttk.Frame(self.root)
        bar.pack(fill=tk.X, padx=10, pady=(0, 8))
        ttk.Label(bar, textvariable=self.status_var).pack(side=tk.LEFT)

    def _build_tab_archive(self, nb: ttk.Notebook) -> None:
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="Inspect, Verify & Repack")

        row = ttk.Frame(tab)
        row.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(row, text="Archive / Patch:").pack(side=tk.LEFT)
        self.arch_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.arch_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)
        ttk.Button(row, text="Browse…", command=self._pick_arch).pack(side=tk.LEFT)

        btns = ttk.Frame(tab)
        btns.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(btns, text="Inspect", command=self._run_inspect).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btns, text="Verify", command=self._run_verify).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btns, text="Repack Deterministically…", command=self._run_repack).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btns, text="Extract To…", command=self._run_extract).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btns, text="Pack Folder → .pck…", command=self._run_pack_dir).pack(side=tk.LEFT)

        self.arch_log = scrolledtext.ScrolledText(tab, height=20, font=("Consolas", 9), wrap=tk.NONE)
        self.arch_log.pack(fill=tk.BOTH, expand=True)

    def _build_tab_diff(self, nb: ttk.Notebook) -> None:
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="Diff & Apply Patch")

        grid = ttk.Frame(tab)
        grid.pack(fill=tk.X, pady=(0, 8))
        grid.columnconfigure(1, weight=1)

        self.old_var = tk.StringVar()
        self.new_var = tk.StringVar()
        self.patch_var = tk.StringVar()

        ttk.Label(grid, text="Old File (.pck/.bin):").grid(row=0, column=0, sticky=tk.W, pady=3)
        ttk.Entry(grid, textvariable=self.old_var).grid(row=0, column=1, sticky=tk.EW, padx=6, pady=3)
        ttk.Button(grid, text="Browse…", command=lambda: self._pick_into(self.old_var)).grid(row=0, column=2, pady=3)

        ttk.Label(grid, text="New File (for Diff):").grid(row=1, column=0, sticky=tk.W, pady=3)
        ttk.Entry(grid, textvariable=self.new_var).grid(row=1, column=1, sticky=tk.EW, padx=6, pady=3)
        ttk.Button(grid, text="Browse…", command=lambda: self._pick_into(self.new_var)).grid(row=1, column=2, pady=3)

        ttk.Label(grid, text="Patch (.pkdf / .zip):").grid(row=2, column=0, sticky=tk.W, pady=3)
        ttk.Entry(grid, textvariable=self.patch_var).grid(row=2, column=1, sticky=tk.EW, padx=6, pady=3)
        ttk.Button(grid, text="Browse…", command=lambda: self._pick_into(self.patch_var)).grid(row=2, column=2, pady=3)

        opts = ttk.Frame(tab)
        opts.pack(fill=tk.X, pady=(0, 8))
        self.pck_diff_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts, text="Entry-level .pck diff (--pck-diff)", variable=self.pck_diff_var).pack(
            side=tk.LEFT, padx=(0, 12)
        )
        ttk.Label(opts, text="Block Size:").pack(side=tk.LEFT)
        self.bs_var = tk.StringVar(value="4096")
        ttk.Entry(opts, textvariable=self.bs_var, width=8).pack(side=tk.LEFT, padx=(4, 12))
        ttk.Button(opts, text="Create Patch…", command=self._run_diff).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(opts, text="Apply Patch…", command=self._run_apply).pack(side=tk.LEFT)

        self.diff_log = scrolledtext.ScrolledText(tab, height=16, font=("Consolas", 9), wrap=tk.NONE)
        self.diff_log.pack(fill=tk.BOTH, expand=True)

    # ------------------------------------------------------------------
    # Dialogs & Thread Plumbing
    # ------------------------------------------------------------------
    def _pick_arch(self) -> None:
        p = filedialog.askopenfilename(
            title="Select archive or patch",
            filetypes=[("Game packs & patches", "*.pck *.zip *.pak *.pkdf"), ("All", "*.*")],
        )
        if p:
            self.arch_var.set(p)

    def _pick_into(self, var: tk.StringVar) -> None:
        p = filedialog.askopenfilename()
        if p:
            var.set(p)

    def _start_worker(self, tag: str, fn: Callable[[], Any]) -> None:
        if self._busy:
            messagebox.showinfo("Busy", "An operation is already running.")
            return
        self._busy = True
        self.status_var.set("Working…")

        def worker() -> None:
            try:
                out = fn()
                self._queue.put((tag, True, out))
            except Exception as exc:  # noqa: BLE001
                self._queue.put((tag, False, str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _poll_queue(self) -> None:
        try:
            while True:
                tag, ok, payload = self._queue.get_nowait()
                self._busy = False
                widget = self.arch_log if tag == "arch" else self.diff_log
                if ok and isinstance(payload, dict):
                    if "patch_path" in payload:
                        self.patch_var.set(payload["patch_path"])
                    text = payload["text"]
                else:
                    text = payload if ok else f"ERROR: {payload}"
                widget.delete("1.0", tk.END)
                widget.insert("1.0", text)
                self.status_var.set("Done." if ok else f"Error: {payload}")
        except queue.Empty:
            pass
        self.root.after(60, self._poll_queue)

    def _run_inspect(self) -> None:
        p = self.arch_var.get().strip()
        if not p:
            messagebox.showwarning("Missing file", "Select an archive or patch file.")
            return

        def task() -> str:
            return _format_inspect(inspect_target(p))

        self._start_worker("arch", task)

    def _run_verify(self) -> None:
        p = self.arch_var.get().strip()
        if not p:
            messagebox.showwarning("Missing file", "Select an archive or patch file.")
            return

        def task() -> str:
            rep = verify_target(p)
            lines = [f"{'✓ VALID' if rep['ok'] else '✗ INVALID'} [{rep['kind']}] {rep['path']}"]
            for prob in rep["problems"]:
                lines.append(f"  - {prob}")
            if rep["ok"] and rep["details"]:
                lines.append("")
                lines.append(_format_inspect(rep["details"]))
            return "\n".join(lines)

        self._start_worker("arch", task)

    def _run_repack(self) -> None:
        p = self.arch_var.get().strip()
        if not p:
            messagebox.showwarning("Missing file", "Select a .pck or .zip file.")
            return
        ext = os.path.splitext(p)[1] or ".pck"
        out = filedialog.asksaveasfilename(title="Save reproducible archive", defaultextension=ext)
        if not out:
            return

        def task() -> str:
            with open(p, "rb") as fh:
                raw = fh.read()
            kind = detect_kind(p, raw)
            rebuilt = repack_pck(raw) if kind == "gdpc" else repack_deterministic_zip(raw)
            with open(out, "wb") as fh:
                fh.write(rebuilt)
            return f"✓ Repacked {kind.upper()} reproducibly -> {out} ({len(rebuilt):,} B)"

        self._start_worker("arch", task)

    def _run_extract(self) -> None:
        p = self.arch_var.get().strip()
        if not p:
            messagebox.showwarning("Missing file", "Select a .pck or .zip file.")
            return
        out_dir = filedialog.askdirectory(title="Extract files into folder")
        if not out_dir:
            return

        def task() -> str:
            res = extract_target(p, out_dir)
            lines = [f"✓ Extracted {len(res['files'])} file(s) ({res['kind']}) into {res['output_dir']}:"]
            lines.extend(f"  → {f}" for f in res["files"][:60])
            return "\n".join(lines)

        self._start_worker("arch", task)

    def _run_pack_dir(self) -> None:
        src_dir = filedialog.askdirectory(title="Select asset folder to pack into .pck")
        if not src_dir:
            return
        out = filedialog.asksaveasfilename(title="Save Godot .pck", defaultextension=".pck", filetypes=[("Godot PCK", "*.pck")])
        if not out:
            return

        def task() -> str:
            data = build_pck_from_dir(src_dir)
            with open(out, "wb") as fh:
                fh.write(data)
            return f"✓ Packed {src_dir} -> {out} ({len(data):,} B)"

        self._start_worker("arch", task)

    def _run_diff(self) -> None:
        old_p = self.old_var.get().strip()
        new_p = self.new_var.get().strip()
        if not old_p or not new_p:
            messagebox.showwarning("Missing inputs", "Select both Old and New files.")
            return
        pck_mode = bool(self.pck_diff_var.get())
        bs_str = self.bs_var.get().strip() or "4096"
        ext = ".zip" if pck_mode else ".pkdf"
        out = filedialog.asksaveasfilename(title="Save delta patch", defaultextension=ext)
        if not out:
            return

        def task() -> dict[str, str]:
            with open(old_p, "rb") as fh:
                old_b = fh.read()
            with open(new_p, "rb") as fh:
                new_b = fh.read()
            patch = diff_pck_archives(old_b, new_b) if pck_mode else diff_binary(old_b, new_b, block_size=int(bs_str))
            with open(out, "wb") as fh:
                fh.write(patch)
            ratio = (len(patch) / len(new_b) * 100.0) if new_b else 0.0
            return {
                "patch_path": out,
                "text": (
                    f"✓ Generated {'PCK delta' if pck_mode else 'PKDF'} patch -> {out}\n"
                    f"  Patch size: {len(patch):,} B ({ratio:.1f}% of new file)"
                ),
            }

        self._start_worker("diff", task)

    def _run_apply(self) -> None:
        old_p = self.old_var.get().strip()
        patch_p = self.patch_var.get().strip()
        if not old_p or not patch_p:
            messagebox.showwarning("Missing inputs", "Select both Old file and Patch file.")
            return
        ext = os.path.splitext(old_p)[1] or ".bin"
        out = filedialog.asksaveasfilename(title="Save patched output", defaultextension=ext)
        if not out:
            return

        def task() -> str:
            with open(old_p, "rb") as fh:
                old_b = fh.read()
            with open(patch_p, "rb") as fh:
                patch_b = fh.read()
            if patch_b[:4] == PKDF_MAGIC:
                new_b = apply_delta(old_b, patch_b)
                mode = "PKDF"
            else:
                new_b = apply_pck_delta(old_b, patch_b)
                mode = "PCK Delta"
            with open(out, "wb") as fh:
                fh.write(new_b)
            return f"✓ Applied & verified {mode} patch -> {out} ({len(new_b):,} B)"

        self._start_worker("diff", task)


def launch_gui() -> None:
    root = tk.Tk()
    PackDiffApp(root)
    root.mainloop()
