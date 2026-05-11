#!/usr/bin/env python3
"""
Small GUI to capture Android screenshots via ADB.

Command executed (without shell redirection):
  adb exec-out screencap -p  -> saved to a unique .png file
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tkinter import BooleanVar, StringVar, Tk, ttk, filedialog
from tkinter import font as tkfont


DEFAULT_DIR = Path.home() / "adb_screenshots"

# `adb exec-out screencap` can hang indefinitely (sleeping device, bad USB, stuck daemon).
ADB_SCREENCAP_TIMEOUT_SEC = 120


@dataclass
class CaptureResult:
    ok: bool
    message: str
    saved_path: Path | None = None


def _unique_filename(counter: int) -> str:
    # Example: screen_20260124_153012_123_0001.png
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]  # ms precision
    return f"screen_{ts}_{counter:04d}.png"


def _ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def _capture_to_file(save_dir: Path, counter: int) -> CaptureResult:
    adb = shutil.which("adb")
    if not adb:
        return CaptureResult(
            ok=False,
            message="`adb` not found in PATH. Install Android platform-tools and ensure `adb` is available.",
        )

    _ensure_dir(save_dir)
    out_path = save_dir / _unique_filename(counter)

    try:
        with out_path.open("wb") as f:
            proc = subprocess.run(
                [adb, "exec-out", "screencap", "-p"],
                stdout=f,
                stderr=subprocess.PIPE,
                check=False,
                timeout=ADB_SCREENCAP_TIMEOUT_SEC,
            )
    except subprocess.TimeoutExpired:
        try:
            out_path.unlink(missing_ok=True)
        except OSError:
            pass
        return CaptureResult(
            ok=False,
            message=(
                f"adb timed out after {ADB_SCREENCAP_TIMEOUT_SEC}s. "
                "Wake the device, check the USB cable, and try `adb devices` in a terminal."
            ),
        )
    except OSError as e:
        return CaptureResult(ok=False, message=f"Failed to run adb: {e}")

    if proc.returncode != 0:
        try:
            out_path.unlink(missing_ok=True)
        except OSError:
            pass
        err = proc.stderr.decode(errors="replace").strip() or "(no stderr)"
        return CaptureResult(ok=False, message=f"adb failed (exit {proc.returncode}): {err}")

    # Basic sanity check: file should not be empty
    try:
        if out_path.stat().st_size == 0:
            out_path.unlink(missing_ok=True)
            return CaptureResult(ok=False, message="Screenshot output was empty. Is a device authorized and connected?")
    except OSError:
        return CaptureResult(ok=False, message="Screenshot saved, but could not stat the output file.")

    return CaptureResult(ok=True, message="Saved screenshot", saved_path=out_path)


def _copy_png_to_clipboard(path: Path) -> str | None:
    """
    Put PNG bytes on the system clipboard for paste-as-image.
    Returns None on success, or a short error message.
    """
    # Never use stdout/stderr=PIPE here: xclip (and some clipboard helpers) may
    # block on writes while Python waits on the process → deadlock until timeout.
    _null = subprocess.DEVNULL
    wayland = os.environ.get("WAYLAND_DISPLAY")

    wl_copy = shutil.which("wl-copy")
    if wayland and wl_copy:
        try:
            data = path.read_bytes()
            proc = subprocess.run(
                [wl_copy, "--type", "image/png"],
                input=data,
                stdout=_null,
                stderr=_null,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0:
                return None
            return f"wl-copy failed (exit {proc.returncode})."
        except (OSError, subprocess.TimeoutExpired) as e:
            return str(e)

    xclip = shutil.which("xclip")
    if xclip:
        try:
            proc = subprocess.run(
                [xclip, "-selection", "clipboard", "-t", "image/png", str(path)],
                stdin=_null,
                stdout=_null,
                stderr=_null,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0:
                return None
            return f"xclip failed (exit {proc.returncode})."
        except (OSError, subprocess.TimeoutExpired) as e:
            return str(e)

    if wl_copy and not wayland:
        try:
            data = path.read_bytes()
            proc = subprocess.run(
                [wl_copy, "--type", "image/png"],
                input=data,
                stdout=_null,
                stderr=_null,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0:
                return None
        except (OSError, subprocess.TimeoutExpired):
            pass

    return "Install `xclip` (X11) or `wl-copy` (Wayland) for image clipboard support."


class App:
    def __init__(self, root: Tk):
        self.root = root
        self.root.title("ADB Screenshot Capture")
        self.root.resizable(False, False)

        self.save_dir_var = StringVar(value=str(DEFAULT_DIR))
        self.copy_clipboard_var = BooleanVar(value=False)
        self.status_var = StringVar(value="Ready.")
        self._counter = 1
        self._busy = False

        main = ttk.Frame(root, padding=12)
        main.grid(row=0, column=0, sticky="nsew")

        ttk.Label(main, text="Save directory:").grid(row=0, column=0, sticky="w")
        self.save_entry = ttk.Entry(main, textvariable=self.save_dir_var, width=52)
        self.save_entry.grid(row=1, column=0, sticky="we", padx=(0, 8))

        self.browse_btn = ttk.Button(main, text="Browse…", command=self.on_browse)
        self.browse_btn.grid(row=1, column=1, sticky="e")

        self.clipboard_chk = ttk.Checkbutton(
            main,
            text="Copy to clipboard",
            variable=self.copy_clipboard_var,
        )
        self.clipboard_chk.grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))

        self.capture_btn = ttk.Button(main, text="Capture Screenshot", command=self.on_capture, style="Big.TButton")
        self.capture_btn.grid(row=3, column=0, columnspan=2, sticky="we", pady=(12, 8), ipady=6)

        self.status_lbl = ttk.Label(main, textvariable=self.status_var, wraplength=420)
        self.status_lbl.grid(row=4, column=0, columnspan=2, sticky="w")

        main.columnconfigure(0, weight=1)

        # Spacebar triggers capture (but don't steal spaces if user is editing the path).
        self.root.bind("<space>", self.on_spacebar)

    def on_spacebar(self, _event=None) -> None:
        focused = self.root.focus_get()
        if focused is self.save_entry:
            return
        self.on_capture()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        self.capture_btn.configure(state=state)
        self.browse_btn.configure(state=state)
        self.save_entry.configure(state=state)
        self.clipboard_chk.configure(state=state)

    def on_browse(self) -> None:
        initial = self.save_dir_var.get().strip() or str(DEFAULT_DIR)
        selected = filedialog.askdirectory(initialdir=initial, title="Choose screenshot save directory")
        if selected:
            self.save_dir_var.set(selected)
            self.status_var.set(f"Save directory set to: {selected}")

    def on_capture(self) -> None:
        if self._busy:
            return

        save_dir = Path(self.save_dir_var.get().strip() or str(DEFAULT_DIR)).expanduser()
        counter = self._counter
        self._counter += 1
        copy_clipboard = bool(self.copy_clipboard_var.get())

        self.set_busy(True)
        self.status_var.set("Capturing… (running adb)")

        def worker():
            res: CaptureResult = CaptureResult(ok=False, message="Capture did not finish.")
            clip_note = ""
            try:
                res = _capture_to_file(save_dir, counter)
                if res.ok and res.saved_path and copy_clipboard:
                    try:
                        clip_err = _copy_png_to_clipboard(res.saved_path)
                        if clip_err:
                            clip_note = f" Clipboard copy failed: {clip_err}"
                        else:
                            clip_note = " Copied to clipboard (paste as image)."
                    except Exception as e:
                        clip_note = f" Clipboard copy failed: {e}"
            except Exception as e:
                res = CaptureResult(ok=False, message=f"Unexpected error: {e}")
            finally:

                def finish() -> None:
                    if res.ok and res.saved_path:
                        self.status_var.set(f"{res.message}: {res.saved_path}{clip_note}")
                    else:
                        self.status_var.set(res.message)
                    self.set_busy(False)

                try:
                    self.root.after(0, finish)
                except Exception:
                    pass

        threading.Thread(target=worker, daemon=True).start()


def main() -> None:
    root = Tk()
    try:
        root.tk.call("tk", "scaling", 1.2)
    except Exception:
        pass

    # Use ttk themed widgets
    try:
        style = ttk.Style()
        # Prefer a modern theme if available
        if "clam" in style.theme_names():
            style.theme_use("clam")

        # Make the capture button big.
        default_font = tkfont.nametofont("TkDefaultFont")
        big_font = default_font.copy()
        big_font.configure(size=max(14, int(default_font.cget("size")) + 4), weight="bold")
        style.configure("Big.TButton", font=big_font, padding=(18, 12))
    except Exception:
        pass

    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()


