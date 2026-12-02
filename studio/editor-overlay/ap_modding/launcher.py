"""AP Mod Launcher: pick model mods and the English translation, apply them (with backup)
and start the game. Run with `pythonw -m ap_modding.launcher` or "AP Mod Launcher.bat"."""

from __future__ import annotations

import json
import os
import queue
import threading
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import messagebox, ttk

REPO = Path(__file__).resolve().parents[2]


class Launcher:
    def __init__(self, root: tk.Tk):
        os.chdir(REPO)
        from ap_modding import english, installer, selection
        from ap_modding.installation import GameInstall

        self.english, self.installer, self.selection = english, installer, selection
        self.root = root
        self.install = GameInstall.discover()
        self.events: queue.Queue = queue.Queue()
        self.busy = False

        root.title("AP Mod Launcher")
        root.geometry("780x760")
        root.minsize(560, 480)
        pad = {"padx": 10, "pady": 4}

        top = ttk.Frame(root)
        top.pack(fill="x", **pad)
        ttk.Label(top, text="Azur Promilia", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(top, text=str(self.install.root), foreground="#666").pack(anchor="w")
        self.state_label = ttk.Label(top, text="", font=("Segoe UI", 10, "bold"))
        self.state_label.pack(anchor="w", pady=(4, 0))

        self.mods_box = ttk.LabelFrame(root, text="Model mods (one per outfit)")
        self.mods_box.pack(fill="both", expand=True, **pad)
        self._mod_inner = None
        self.mod_vars: dict[Path, tk.BooleanVar] = {}
        self.mod_parts: dict[Path, set] = {}
        self.fill_mods()

        opt_box = ttk.LabelFrame(root, text="For every applied mod")
        opt_box.pack(fill="x", **pad)
        self.remove_vars = {}
        for keyword, label in (
            ("skirt", "Remove skirts"),
            ("tail", "Remove tails"),
            ("fade", "No character transparency"),
        ):
            var = tk.BooleanVar(value=False)
            self.remove_vars[keyword] = var
            ttk.Checkbutton(opt_box, text=label, variable=var).pack(side="left", padx=8, pady=4)

        tr_box = ttk.LabelFrame(root, text="Translation")
        tr_box.pack(fill="x", **pad)
        self.english_var = tk.BooleanVar(value=False)
        translation = english.resolve(self.install)
        have_english = translation.enabled
        check = ttk.Checkbutton(
            tr_box,
            text="English (community patch by acedus and phist_)",
            variable=self.english_var,
        )
        check.pack(anchor="w", padx=8, pady=4)
        if not have_english:
            check.state(["disabled"])
            ttk.Label(tr_box, text=translation.reason).pack(
                anchor="w", padx=8
            )

        buttons = ttk.Frame(root)
        buttons.pack(fill="x", **pad)
        self.buttons = [
            ttk.Button(buttons, text="Apply && Launch", command=lambda: self.run(self.apply, True)),
            ttk.Button(buttons, text="Apply", command=lambda: self.run(self.apply, False)),
            ttk.Button(buttons, text="Restore originals", command=lambda: self.run(self.restore)),
            ttk.Button(buttons, text="Launch game", command=lambda: self.run(self.launch)),
        ]
        for b in self.buttons:
            b.pack(side="left", padx=(0, 6))

        log_box = ttk.LabelFrame(root, text="Log")
        log_box.pack(fill="both", expand=True, **pad)
        self.log_text = tk.Text(
            log_box, height=12, wrap="word", state="disabled", font=("Consolas", 9)
        )
        self.log_text.pack(fill="both", expand=True, padx=4, pady=4)

        self.refresh_state(preselect=True)
        root.after(100, self.pump)
        root.bind("<FocusIn>", lambda _e: self.fill_mods())  # new exports show up
        root.protocol("WM_DELETE_WINDOW", self.close)

    # ---------------------------------------------------------------- mod list
    def fill_mods(self) -> None:
        """(Re)build the mod checkboxes when the mods folder changed; keeps ticks."""
        mods = self.selection.list_mods()
        inner = self.mod_list()
        if list(self.mod_vars) == mods and inner.winfo_children():
            return
        ticked = {d.name for d, v in self.mod_vars.items() if v.get()}
        for child in inner.winfo_children():
            child.destroy()
        self.mod_vars.clear()
        self.mod_parts.clear()
        if not mods:
            ttk.Label(inner, text="No mods in workspace\\mods yet (export one from Blender).").pack(
                anchor="w", padx=8, pady=6
            )
        for mod_dir in mods:
            try:
                text = self.describe(mod_dir)
                mod = json.loads((mod_dir / "mod.json").read_text("utf-8"))
                parts = {p for p in mod["parts"] if "_cloth_" in p}  # the outfit
            except (OSError, ValueError, KeyError) as exc:
                text, parts = f"{mod_dir.name}   (unreadable mod.json: {exc})", set()
            var = tk.BooleanVar(value=mod_dir.name in ticked)
            self.mod_vars[mod_dir] = var
            self.mod_parts[mod_dir] = parts
            ttk.Checkbutton(
                inner,
                text=text,
                variable=var,
                command=lambda d=mod_dir: self.only_one_per_character(d),
            ).pack(anchor="w", padx=8, pady=2)

    def mod_list(self):
        """Scrollable list inside the mods box (created once), with select all/none."""
        if self._mod_inner is None:
            bar = ttk.Frame(self.mods_box)
            bar.pack(fill="x", padx=8, pady=(4, 0))
            ttk.Button(bar, text="Select all", command=lambda: self.tick_all(True)).pack(
                side="left"
            )
            ttk.Button(bar, text="Select none", command=lambda: self.tick_all(False)).pack(
                side="left", padx=6
            )
            holder = ttk.Frame(self.mods_box)
            holder.pack(fill="both", expand=True)
            canvas = tk.Canvas(holder, height=280, highlightthickness=0)
            scroll = ttk.Scrollbar(holder, orient="vertical", command=canvas.yview)
            inner = ttk.Frame(canvas)
            inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
            canvas.create_window((0, 0), window=inner, anchor="nw")
            canvas.configure(yscrollcommand=scroll.set)
            canvas.pack(side="left", fill="both", expand=True)
            scroll.pack(side="right", fill="y")
            canvas.bind_all(
                "<MouseWheel>", lambda e: canvas.yview_scroll(int(-e.delta / 120), "units")
            )
            self._mod_inner = inner
        return self._mod_inner

    def tick_all(self, value: bool) -> None:
        """Tick every mod (newest export wins when two change the same outfit) or none."""
        for var in self.mod_vars.values():
            var.set(False)
        if not value:
            return
        taken: set = set()
        newest = sorted(self.mod_vars, key=lambda d: (d / "mod.json").stat().st_mtime, reverse=True)
        for mod_dir in newest:
            if not self.mod_parts[mod_dir] & taken:
                self.mod_vars[mod_dir].set(True)
                taken |= self.mod_parts[mod_dir]

    def only_one_per_character(self, chosen: Path) -> None:
        """Two mods that change the same outfit cannot be applied together."""
        if not self.mod_vars[chosen].get():
            return
        for mod_dir, var in self.mod_vars.items():
            if mod_dir != chosen and var.get() and self.mod_parts[mod_dir] & self.mod_parts[chosen]:
                var.set(False)

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def describe(mod_dir: Path) -> str:
        mod = json.loads((mod_dir / "mod.json").read_text(encoding="utf-8"))
        actions = {e["action"] for e in mod.get("edits", [])}
        bits = []
        if "shape" in actions:
            bits.append("body shape")
        removed = [e["mesh"] for e in mod.get("edits", []) if e["action"] == "remove"]
        if removed:
            bits.append("removes " + ", ".join(m.replace("mesh_", "") for m in removed))
        if mod.get("jiggle"):
            bits.append(f"{len(mod['jiggle'])} jiggle bones")
        outfit = next((p.rsplit("/", 1)[-1] for p in mod.get("parts", []) if "_cloth_" in p), "")
        return (
            f"{mod_dir.name}   ({', '.join(bits) or 'no changes'}; {outfit.replace('.asset', '')})"
        )

    def log(self, text: str) -> None:
        self.events.put(("log", text))

    def pump(self) -> None:
        while True:
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self.log_text.configure(state="normal")
                self.log_text.insert("end", value + "\n")
                self.log_text.see("end")
                self.log_text.configure(state="disabled")
            elif kind == "done":
                self.busy = False
                for b in self.buttons:
                    b.state(["!disabled"])
                self.refresh_state()
            elif kind == "error":
                messagebox.showerror("AP Mod Launcher", value)
        self.root.after(100, self.pump)

    def refresh_state(self, preselect: bool = False) -> None:
        info = self.installer.status(self.install)
        if info is None:
            self.state_label.configure(text="Game files: original", foreground="#2a6")
            return
        changed = [p for p, s in info["state"] if s != "patched"]
        text = f"Installed: {info['mod']}"
        if changed:
            text += f"  (warning: {len(changed)} file(s) changed by the game since)"
        self.state_label.configure(text=text, foreground="#c60" if changed else "#26c")
        if preselect:
            chosen = set(info.get("selection", {}).get("mods", []))
            for mod_dir, var in self.mod_vars.items():
                var.set(mod_dir.name in chosen)
            self.english_var.set(bool(info.get("selection", {}).get("english")))
            removed = info.get("selection", {}).get("remove", [])
            for keyword, var in self.remove_vars.items():
                var.set(keyword in removed)

    def desired(self) -> dict:
        return {
            "mods": [d.name for d, v in self.mod_vars.items() if v.get()],
            "english": bool(self.english_var.get()),
            "remove": [k for k, v in self.remove_vars.items() if v.get()],
        }

    def run(self, fn, *args) -> None:
        if self.busy:
            return
        self.busy = True
        for b in self.buttons:
            b.state(["disabled"])

        def work():
            try:
                fn(*args)
            except Exception as exc:  # report every failure in the window
                self.log("ERROR: " + str(exc))
                self.log(traceback.format_exc(limit=3))
                self.events.put(("error", str(exc)))
            finally:
                self.events.put(("done", None))

        threading.Thread(target=work, daemon=True).start()

    # ---------------------------------------------------------------- actions
    def apply(self, launch_after: bool) -> None:
        inst = self.installer
        if inst.game_running():
            raise RuntimeError("Close the game first.")
        want = self.desired()
        info = inst.status(self.install)
        already = (
            info is not None
            and info.get("selection") == want
            and all(s == "patched" for _, s in info["state"])
        )
        if already:
            self.log(f"Already applied: {info['mod']}")
        elif want["mods"] or want["english"]:
            # built from the original files (the backup while a mod is installed), so a
            # failed build leaves the current install untouched
            mod_dirs = [d for d in self.mod_vars if d.name in want["mods"]]
            plan = self.selection.build_selection(
                self.install, mod_dirs, want["english"], log=self.log, remove=tuple(want["remove"])
            )
            if info is not None:
                self.log(f"Replacing {info['mod']} (originals are restored first) ...")
            else:
                self.log("Installing (originals are backed up) ...")
            inst.install_mod(self.install, self.selection.DEFAULT_STAGING, replace=True)
            self.log(f"Applied: {plan['mod']}")
        elif info is not None:
            restored, skipped = inst.restore_mod(self.install)
            self.log(f"Nothing selected: restored {len(restored)} original file(s).")
            for path in skipped:
                self.log(f"  left alone (changed by the game): {path}")
        else:
            self.log("Nothing selected: the game files are original.")
        if launch_after:
            self.launch()

    def restore(self) -> None:
        inst = self.installer
        if inst.status(self.install) is None:
            self.log("Nothing to restore: the game files are original.")
            return
        restored, skipped = inst.restore_mod(self.install)
        self.log(f"Restored {len(restored)} file(s).")
        for path in skipped:
            self.log(f"  left alone (changed by the game): {path}")

    def launch(self) -> None:
        inst = self.installer
        if inst.game_running():
            self.log("The game is already running.")
            return
        self.log("Starting the game ...")
        inst.launch(self.install)

    def close(self) -> None:
        if self.busy and not messagebox.askyesno(
            "AP Mod Launcher", "Work is still running. Close anyway?"
        ):
            return
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    Launcher(root)
    root.mainloop()


if __name__ == "__main__":
    main()
