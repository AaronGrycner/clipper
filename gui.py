"""Bare-bones GUI for the clipper pipeline."""
import os
import queue
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext


PROJECT_ROOT = Path(__file__).resolve().parent


def run_in_thread(func):
    """Run a blocking function in a background thread."""
    def wrapper(*args, **kwargs):
        thread = threading.Thread(target=func, args=args, kwargs=kwargs, daemon=True)
        thread.start()
    return wrapper


def log_output(text_widget, msg, end="\n"):
    text_widget.insert(tk.END, msg + end)
    text_widget.see(tk.END)
    text_widget.update_idletasks()


def run_script(log, cmd, cwd=None, env=None, ui_root=None):
    """
    Run a subprocess and stream stdout/stderr into the log widget.

    ui_root: pass self.root when this is called from a worker thread (e.g. @run_in_thread).
    Uses a reader thread + main-thread pump (batched) so Tk is not flooded with after()
    callbacks. Blocks the caller until the child exits so callers can safely clean up temp files.
    """
    cwd = cwd or PROJECT_ROOT
    proc_env = os.environ.copy()
    if env is not None:
        proc_env.update(env)
    proc_env["PYTHONUNBUFFERED"] = "1"

    run_cmd = list(cmd)
    exe_name = Path(run_cmd[0]).name.lower() if run_cmd else ""
    if run_cmd and (run_cmd[0] == sys.executable or "python" in exe_name):
        if len(run_cmd) < 2 or run_cmd[1] != "-u":
            run_cmd = [run_cmd[0], "-u"] + run_cmd[1:]

    out_q: queue.Queue = queue.Queue()
    done = threading.Event()

    def reader():
        try:
            proc = subprocess.Popen(
                run_cmd,
                cwd=cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                env=proc_env,
            )
            for line in proc.stdout:
                out_q.put(("LINE", line.rstrip("\r\n")))
            code = proc.wait()
            out_q.put(("END", code))
        except Exception as e:
            out_q.put(("ERR", str(e)))

    threading.Thread(target=reader, daemon=True).start()

    header = f"$ {' '.join(cmd)}"

    def finish():
        done.set()

    if ui_root is None:
        log_output(log, header)
        while True:
            kind, payload = out_q.get()
            if kind == "LINE":
                log_output(log, payload)
            elif kind == "END":
                log_output(log, f"\n[Exit code: {payload}]")
                break
            elif kind == "ERR":
                log_output(log, f"\nError: {payload}")
                break
        return

    def append_header():
        log_output(log, header)

    ui_root.after(0, append_header)

    def pump():
        try:
            while True:
                kind, payload = out_q.get_nowait()
                if kind == "LINE":
                    log_output(log, payload)
                elif kind == "END":
                    log_output(log, f"\n[Exit code: {payload}]")
                    finish()
                    return
                elif kind == "ERR":
                    log_output(log, f"\nError: {payload}")
                    finish()
                    return
        except queue.Empty:
            pass
        if not done.is_set():
            ui_root.after(40, pump)

    ui_root.after(0, pump)
    done.wait()


class ClipperGUI:
    def _load_txt_presets(self, base_dir: Path) -> tuple[list[str], dict[str, Path]]:
        """
        Return (display_values, mapping) for all *.txt under base_dir (recursive).
        Display values are relative paths from PROJECT_ROOT for readability.
        """
        if not base_dir.exists():
            return [], {}
        paths = sorted(
            [p for p in base_dir.rglob("*.txt") if p.is_file()],
            key=lambda p: str(p).lower(),
        )
        mapping = {str(p.relative_to(PROJECT_ROOT)): p for p in paths}
        display = list(mapping.keys())
        return display, mapping

    def _on_api_key_preset_selected(self, event):
        sel = event.widget.get().strip()
        if sel in ("", "(manual)"):
            return
        path = getattr(self, "_api_key_preset_map", {}).get(sel)
        if not path:
            messagebox.showwarning("API key preset", f"Preset not found: {sel}")
            return
        try:
            key = path.read_text(encoding="utf-8").strip()
        except OSError as e:
            messagebox.showwarning("API key preset", f"Failed reading {path}:\n{e}")
            return
        self.text_api_key.delete(0, tk.END)
        self.text_api_key.insert(0, key)

    def _on_prompt_preset_selected(self, event):
        sel = event.widget.get().strip()
        if sel in ("", "(manual)"):
            return
        path = getattr(self, "_prompt_preset_map", {}).get(sel)
        if not path:
            messagebox.showwarning("Prompt preset", f"Preset not found: {sel}")
            return
        try:
            prompt = path.read_text(encoding="utf-8")
        except OSError as e:
            messagebox.showwarning("Prompt preset", f"Failed reading {path}:\n{e}")
            return
        self.text_prompt.delete("1.0", tk.END)
        self.text_prompt.insert(tk.END, prompt)

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Clipper")
        self.root.geometry("640x620")
        self.root.minsize(400, 300)

        # Main layout
        main = ttk.Frame(self.root, padding=10)
        main.pack(fill=tk.BOTH, expand=True)

        # PanedWindow: tabs on top, output log on bottom (always visible)
        paned = ttk.PanedWindow(main, orient=tk.VERTICAL)
        paned.pack(fill=tk.BOTH, expand=True)

        # Notebook for sections (top pane)
        nb = ttk.Notebook(paned)
        paned.add(nb, weight=1)

        # Output pane (bottom) - frame so we can add separator + label + log
        log_frame = ttk.Frame(paned)
        paned.add(log_frame, weight=1)

        # --- Download tab ---
        dl_frame = ttk.Frame(nb, padding=5)
        nb.add(dl_frame, text="Download")
        ttk.Label(dl_frame, text="Pinterest search term:").pack(anchor=tk.W)
        self.dl_search = ttk.Entry(dl_frame, width=40)
        self.dl_search.pack(fill=tk.X, pady=(0, 5))
        browser_row = ttk.Frame(dl_frame)
        browser_row.pack(fill=tk.X, pady=(0, 5))
        ttk.Label(browser_row, text="Cookies:").pack(side=tk.LEFT)
        self.dl_browser = ttk.Combobox(browser_row, width=12, values=["file", "firefox", "chrome", "chromium", "brave", "edge"])
        self.dl_browser.set("file")
        self.dl_browser.pack(side=tk.LEFT, padx=5)
        ttk.Label(browser_row, text="(use browser if Pinterest blocks)").pack(side=tk.LEFT)
        dl_opts_row = ttk.Frame(dl_frame)
        dl_opts_row.pack(fill=tk.X, pady=(5, 10))
        ttk.Label(dl_opts_row, text="Download:").pack(side=tk.LEFT)
        self.dl_media_type = ttk.Combobox(
            dl_opts_row, width=10,
            values=["pictures", "videos", "both"],
            state="readonly",
        )
        self.dl_media_type.set("videos")
        self.dl_media_type.pack(side=tk.LEFT, padx=5)
        ttk.Label(dl_opts_row, text="Max files:").pack(side=tk.LEFT, padx=(15, 0))
        self.dl_max_files = ttk.Spinbox(dl_opts_row, from_=1, to=10000, width=6)
        self.dl_max_files.delete(0, tk.END)
        self.dl_max_files.insert(0, "")
        self.dl_max_files.pack(side=tk.LEFT, padx=2)
        ttk.Label(dl_opts_row, text="(empty = no limit)").pack(side=tk.LEFT)
        ttk.Label(dl_frame, text="Save to folder (optional):").pack(anchor=tk.W, pady=(10, 0))
        dl_out_row = ttk.Frame(dl_frame)
        dl_out_row.pack(fill=tk.X, pady=(0, 10))
        self.dl_output_dir = ttk.Entry(dl_out_row, width=35)
        self.dl_output_dir.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(dl_out_row, text="Browse", command=lambda: self.browse_folder(self.dl_output_dir)).pack(side=tk.LEFT)
        ttk.Label(dl_frame, text="(empty = current directory; creates pinterest_<term> subfolder)").pack(anchor=tk.W)
        ttk.Button(dl_frame, text="Download clips", command=self.do_download).pack(anchor=tk.W)

        # --- Create video tab ---
        create_frame = ttk.Frame(nb, padding=5)
        nb.add(create_frame, text="Create video")
        ttk.Label(create_frame, text="Clip folder:").pack(anchor=tk.W)
        cf_row = ttk.Frame(create_frame)
        cf_row.pack(fill=tk.X, pady=(0, 5))
        self.create_clips = ttk.Entry(cf_row, width=35)
        self.create_clips.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(cf_row, text="Browse", command=lambda: self.browse_folder(self.create_clips)).pack(side=tk.LEFT)
        ttk.Label(create_frame, text="Sound (WAV or MP3):").pack(anchor=tk.W, pady=(10, 0))
        wav_row = ttk.Frame(create_frame)
        wav_row.pack(fill=tk.X, pady=(0, 5))
        self.create_wav = ttk.Entry(wav_row, width=35)
        self.create_wav.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(wav_row, text="Browse", command=lambda: self.browse_file(self.create_wav, [("WAV/MP3", "*.wav *.mp3"), ("WAV", "*.wav"), ("MP3", "*.mp3")])).pack(side=tk.LEFT)
        self.create_wav_random = tk.BooleanVar(value=False)
        ttk.Checkbutton(create_frame, text="Random sound per video from folder", variable=self.create_wav_random).pack(anchor=tk.W, pady=(8, 0))
        wav_folder_row = ttk.Frame(create_frame)
        wav_folder_row.pack(fill=tk.X, pady=(2, 0))
        ttk.Label(wav_folder_row, text="Sound folder:").pack(side=tk.LEFT)
        self.create_wav_folder = ttk.Entry(wav_folder_row, width=30)
        self.create_wav_folder.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)
        ttk.Button(wav_folder_row, text="Browse", command=lambda: self.browse_folder(self.create_wav_folder)).pack(side=tk.LEFT)
        opts_row = ttk.Frame(create_frame)
        opts_row.pack(fill=tk.X, pady=10)
        ttk.Label(opts_row, text="Output name:").pack(side=tk.LEFT)
        self.create_output = ttk.Entry(opts_row, width=15)
        self.create_output.insert(0, "final_vertical")
        self.create_output.pack(side=tk.LEFT, padx=5)
        ttk.Label(opts_row, text="Count:").pack(side=tk.LEFT, padx=(15, 0))
        self.create_count = ttk.Spinbox(opts_row, from_=1, to=99, width=4)
        self.create_count.delete(0, tk.END)
        self.create_count.insert(0, "1")
        self.create_count.pack(side=tk.LEFT, padx=5)
        self.create_effects = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts_row, text="Effects", variable=self.create_effects).pack(side=tk.LEFT, padx=10)
        ttk.Label(create_frame, text="Save videos to folder:").pack(anchor=tk.W, pady=(10, 0))
        create_out_dir_row = ttk.Frame(create_frame)
        create_out_dir_row.pack(fill=tk.X, pady=(0, 10))
        self.create_output_dir = ttk.Entry(create_out_dir_row, width=35)
        self.create_output_dir.insert(0, str(PROJECT_ROOT / "output"))
        self.create_output_dir.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(create_out_dir_row, text="Browse", command=lambda: self.browse_folder(self.create_output_dir)).pack(side=tk.LEFT)
        ttk.Button(create_frame, text="Create video", command=self.do_create).pack(anchor=tk.W)

        # --- Text overlay tab ---
        text_frame = ttk.Frame(nb, padding=5)
        nb.add(text_frame, text="Text overlay")

        ttk.Label(text_frame, text="Input (one video file or a folder):").pack(anchor=tk.W)
        text_in_row = ttk.Frame(text_frame)
        text_in_row.pack(fill=tk.X, pady=(0, 5))
        self.text_input = ttk.Entry(text_in_row, width=35)
        self.text_input.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(
            text_in_row,
            text="File",
            command=lambda: self.browse_file(self.text_input, [("Video", "*.mp4 *.mov *.mkv *.webm")]),
        ).pack(side=tk.LEFT, padx=(0, 2))
        ttk.Button(text_in_row, text="Folder", command=lambda: self.browse_folder(self.text_input)).pack(side=tk.LEFT)
        ttk.Label(
            text_frame,
            text="If you pick a folder, every video inside it (including subfolders) is processed.",
            wraplength=600,
        ).pack(anchor=tk.W, pady=(0, 6))

        text_opts = ttk.Frame(text_frame)
        text_opts.pack(fill=tk.X, pady=(5, 0))

        ttk.Label(text_opts, text="OpenAI API key:").pack(side=tk.LEFT)
        self.text_api_key = ttk.Entry(text_opts, width=32, show="*")
        self.text_api_key.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)

        api_key_dir = PROJECT_ROOT / "api_keys"
        api_key_display, api_key_map = self._load_txt_presets(api_key_dir)
        self._api_key_preset_map = api_key_map

        api_key_sel_row = ttk.Frame(text_frame)
        api_key_sel_row.pack(fill=tk.X, pady=(2, 0))
        ttk.Label(api_key_sel_row, text="API key preset:").pack(side=tk.LEFT)
        self.api_key_preset = ttk.Combobox(
            api_key_sel_row,
            width=48,
            values=["(manual)"] + api_key_display,
            state="readonly",
        )
        self.api_key_preset.set("(manual)")
        self.api_key_preset.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)
        self.api_key_preset.bind("<<ComboboxSelected>>", self._on_api_key_preset_selected)

        ttk.Label(
            text_frame,
            text="OpenAI prompt — this text is the only instruction sent to the model. "
            "Use {filename} if you want the current video’s file name substituted.",
            wraplength=600,
        ).pack(anchor=tk.W, pady=(10, 0))

        prompt_dir = PROJECT_ROOT / "prompts"
        prompt_display, prompt_map = self._load_txt_presets(prompt_dir)
        self._prompt_preset_map = prompt_map

        prompt_sel_row = ttk.Frame(text_frame)
        prompt_sel_row.pack(fill=tk.X, pady=(0, 4))
        ttk.Label(prompt_sel_row, text="Prompt preset:").pack(side=tk.LEFT)
        self.prompt_preset = ttk.Combobox(
            prompt_sel_row,
            width=48,
            values=["(manual)"] + prompt_display,
            state="readonly",
        )
        self.prompt_preset.set("(manual)")
        self.prompt_preset.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)
        self.prompt_preset.bind("<<ComboboxSelected>>", self._on_prompt_preset_selected)

        prompt_wrap = ttk.Frame(text_frame)
        prompt_wrap.pack(fill=tk.X, expand=False, pady=(4, 0))
        self.text_prompt = tk.Text(prompt_wrap, height=7, width=50, wrap=tk.WORD)
        self.text_prompt.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        pp_scroll = ttk.Scrollbar(prompt_wrap, command=self.text_prompt.yview)
        pp_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.text_prompt.configure(yscrollcommand=pp_scroll.set)

        row3 = ttk.Frame(text_frame)
        row3.pack(fill=tk.X, pady=(10, 0))
        ttk.Label(row3, text="Font size:").pack(side=tk.LEFT)
        self.text_font_size = ttk.Spinbox(row3, from_=12, to=200, width=5)
        self.text_font_size.delete(0, tk.END)
        self.text_font_size.insert(0, "30")
        self.text_font_size.pack(side=tk.LEFT, padx=5)

        ttk.Label(row3, text="Position:").pack(side=tk.LEFT, padx=(15, 0))
        self.text_position = ttk.Combobox(
            row3,
            width=14,
            values=["center", "top", "bottom", "top-left", "top-right", "bottom-left", "bottom-right"],
            state="readonly",
        )
        self.text_position.set("center")
        self.text_position.pack(side=tk.LEFT, padx=5)

        self.text_reveal_lines = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            row3,
            text="Reveal lines one by one",
            variable=self.text_reveal_lines,
        ).pack(side=tk.LEFT, padx=(15, 0))

        ttk.Label(text_frame, text="Output folder (optional; default: next to input):").pack(anchor=tk.W, pady=(10, 0))
        text_out_row = ttk.Frame(text_frame)
        text_out_row.pack(fill=tk.X, pady=(0, 10))
        self.text_output = ttk.Entry(text_out_row, width=35)
        self.text_output.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(text_out_row, text="Browse", command=lambda: self.browse_folder(self.text_output)).pack(side=tk.LEFT)

        ttk.Button(text_frame, text="Run OpenAI text overlay", command=self.do_text_overlay).pack(anchor=tk.W, pady=(10, 0))

        # --- Upload tab ---
        up_frame = ttk.Frame(nb, padding=5)
        nb.add(up_frame, text="Upload")
        ttk.Label(up_frame, text="Local folder to upload:").pack(anchor=tk.W)
        up_row = ttk.Frame(up_frame)
        up_row.pack(fill=tk.X, pady=(0, 5))
        self.upload_folder = ttk.Entry(up_row, width=35)
        self.upload_folder.insert(0, str(PROJECT_ROOT / "output"))
        self.upload_folder.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(up_row, text="Browse", command=lambda: self.browse_folder(self.upload_folder)).pack(side=tk.LEFT)
        ttk.Label(up_frame, text="Drive folder ID (optional):").pack(anchor=tk.W, pady=(10, 0))
        self.upload_drive_id = ttk.Entry(up_frame, width=40)
        self.upload_drive_id.pack(fill=tk.X, pady=(0, 10))
        ttk.Button(up_frame, text="Upload to Drive", command=self.do_upload).pack(anchor=tk.W)

        # --- Create CSV tab ---
        csv_frame = ttk.Frame(nb, padding=5)
        nb.add(csv_frame, text="Create CSV")
        ttk.Label(csv_frame, text="Drive folder ID (from the folder URL in Drive):").pack(anchor=tk.W)
        self.csv_folder_id = ttk.Entry(csv_frame, width=45)
        self.csv_folder_id.pack(fill=tk.X, pady=(0, 5))
        ttk.Label(csv_frame, text="Caption (used for all rows; newlines OK):").pack(anchor=tk.W, pady=(10, 0))
        self.csv_caption = tk.Text(csv_frame, height=5, width=50, wrap=tk.WORD)
        self.csv_caption.pack(fill=tk.X, pady=(0, 5))
        self.csv_caption.insert("1.0", "Link in bio\n\n#newmusic #spotifyplaylist #fyp")
        ttk.Label(csv_frame, text="Output CSV file:").pack(anchor=tk.W, pady=(10, 0))
        csv_out_row = ttk.Frame(csv_frame)
        csv_out_row.pack(fill=tk.X, pady=(0, 10))
        self.csv_output = ttk.Entry(csv_out_row, width=35)
        self.csv_output.insert(0, str(PROJECT_ROOT / "tiktok_posts.csv"))
        self.csv_output.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(csv_out_row, text="Browse", command=lambda: self.browse_save_file(self.csv_output, [("CSV", "*.csv"), ("All", "*")])).pack(side=tk.LEFT)
        ttk.Button(csv_frame, text="Create CSV", command=self.do_create_csv).pack(anchor=tk.W)

        # --- Video overlay tab ---
        vo_frame = ttk.Frame(nb, padding=5)
        nb.add(vo_frame, text="Video overlay")
        ttk.Label(vo_frame, text="Background (video or folder of videos):").pack(anchor=tk.W)
        vo_bg_row = ttk.Frame(vo_frame)
        vo_bg_row.pack(fill=tk.X, pady=(0, 5))
        self.vo_background = ttk.Entry(vo_bg_row, width=35)
        self.vo_background.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(vo_bg_row, text="File", command=lambda: self.browse_file(self.vo_background, [("Video", "*.mp4 *.mov *.mkv *.webm *.m4v")])).pack(side=tk.LEFT, padx=(0, 2))
        ttk.Button(vo_bg_row, text="Folder", command=lambda: self.browse_folder(self.vo_background)).pack(side=tk.LEFT)
        ttk.Label(vo_frame, text="Overlay video (the small sub-video):").pack(anchor=tk.W, pady=(10, 0))
        vo_ov_row = ttk.Frame(vo_frame)
        vo_ov_row.pack(fill=tk.X, pady=(0, 5))
        self.vo_overlay = ttk.Entry(vo_ov_row, width=35)
        self.vo_overlay.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(vo_ov_row, text="Browse", command=lambda: self.browse_file(self.vo_overlay, [("Video", "*.mp4 *.mov *.mkv *.webm *.m4v")])).pack(side=tk.LEFT)
        vo_opts = ttk.Frame(vo_frame)
        vo_opts.pack(fill=tk.X, pady=10)
        ttk.Label(vo_opts, text="Position:").pack(side=tk.LEFT)
        self.vo_position = ttk.Combobox(vo_opts, width=12, values=["top-left", "top-right", "bottom-left", "bottom-right", "center"], state="readonly")
        self.vo_position.set("bottom-right")
        self.vo_position.pack(side=tk.LEFT, padx=5)
        ttk.Label(vo_opts, text="Size %:").pack(side=tk.LEFT, padx=(15, 0))
        self.vo_size = ttk.Spinbox(vo_opts, from_=5, to=80, width=5)
        self.vo_size.delete(0, tk.END)
        self.vo_size.insert(0, "25")
        self.vo_size.pack(side=tk.LEFT, padx=5)
        self.vo_loop = tk.BooleanVar(value=True)
        ttk.Checkbutton(vo_opts, text="Loop overlay", variable=self.vo_loop).pack(side=tk.LEFT, padx=10)
        ttk.Label(vo_opts, text="Start% (0–100):").pack(side=tk.LEFT, padx=(10, 0))
        self.vo_start = ttk.Spinbox(vo_opts, from_=0.0, to=100.0, increment=5.0, width=5)
        self.vo_start.delete(0, tk.END)
        self.vo_start.insert(0, "0.0")
        self.vo_start.pack(side=tk.LEFT, padx=2)
        ttk.Label(vo_opts, text="End% (0–100):").pack(side=tk.LEFT)
        self.vo_end = ttk.Spinbox(vo_opts, from_=0.0, to=100.0, increment=5.0, width=5)
        self.vo_end.delete(0, tk.END)
        self.vo_end.insert(0, "1.0")
        self.vo_end.pack(side=tk.LEFT, padx=2)
        ttk.Label(vo_frame, text="Effect:").pack(anchor=tk.W, pady=(5, 0))
        self.vo_effect = ttk.Combobox(
            vo_frame,
            width=16,
            values=["none", "flicker-in", "flicker-out", "flicker-in-out"],
            state="readonly",
        )
        self.vo_effect.set("none")
        self.vo_effect.pack(anchor=tk.W, pady=(0, 5))
        ttk.Label(vo_frame, text="Output folder (optional):").pack(anchor=tk.W, pady=(5, 0))
        vo_out_row = ttk.Frame(vo_frame)
        vo_out_row.pack(fill=tk.X, pady=(0, 10))
        self.vo_output = ttk.Entry(vo_out_row, width=35)
        self.vo_output.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(vo_out_row, text="Browse", command=lambda: self.browse_folder(self.vo_output)).pack(side=tk.LEFT)
        ttk.Button(vo_frame, text="Add video overlay", command=self.do_video_overlay).pack(anchor=tk.W)

        # --- CRT effect tab ---
        crt_frame = ttk.Frame(nb, padding=5)
        nb.add(crt_frame, text="CRT effect")
        ttk.Label(crt_frame, text="Input (video file or folder):").pack(anchor=tk.W)
        crt_in_row = ttk.Frame(crt_frame)
        crt_in_row.pack(fill=tk.X, pady=(0, 5))
        self.crt_input = ttk.Entry(crt_in_row, width=35)
        self.crt_input.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(crt_in_row, text="File", command=lambda: self.browse_file(self.crt_input, [("Video", "*.mp4 *.mov *.mkv *.webm *.m4v")])).pack(side=tk.LEFT, padx=(0, 2))
        ttk.Button(crt_in_row, text="Folder", command=lambda: self.browse_folder(self.crt_input)).pack(side=tk.LEFT)
        crt_opts = ttk.Frame(crt_frame)
        crt_opts.pack(fill=tk.X, pady=10)
        ttk.Label(crt_opts, text="Strength:").pack(side=tk.LEFT)
        self.crt_strength = ttk.Spinbox(crt_opts, from_=0.5, to=3.0, increment=0.1, width=5)
        self.crt_strength.delete(0, tk.END)
        self.crt_strength.insert(0, "1.0")
        self.crt_strength.pack(side=tk.LEFT, padx=5)
        ttk.Label(crt_frame, text="Output folder (optional):").pack(anchor=tk.W, pady=(5, 0))
        crt_out_row = ttk.Frame(crt_frame)
        crt_out_row.pack(fill=tk.X, pady=(0, 10))
        self.crt_output = ttk.Entry(crt_out_row, width=35)
        self.crt_output.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(crt_out_row, text="Browse", command=lambda: self.browse_folder(self.crt_output)).pack(side=tk.LEFT)
        ttk.Label(crt_frame, text="(default: next to input with _crt suffix)").pack(anchor=tk.W)
        ttk.Button(crt_frame, text="Apply CRT effect", command=self.do_crt_effect).pack(anchor=tk.W)

        # Log area (in bottom pane)
        ttk.Separator(log_frame, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=(0, 5))
        ttk.Label(log_frame, text="Output:").pack(anchor=tk.W)
        self.log = scrolledtext.ScrolledText(log_frame, height=10, font=("Consolas", 9), state=tk.NORMAL)
        self.log.pack(fill=tk.BOTH, expand=True)

    def browse_folder(self, entry):
        path = filedialog.askdirectory(initialdir=PROJECT_ROOT)
        if path:
            entry.delete(0, tk.END)
            entry.insert(0, path)

    def browse_file(self, entry, types):
        path = filedialog.askopenfilename(initialdir=PROJECT_ROOT, filetypes=types)
        if path:
            entry.delete(0, tk.END)
            entry.insert(0, path)

    def browse_save_file(self, entry, types):
        path = filedialog.asksaveasfilename(initialdir=PROJECT_ROOT, filetypes=types, defaultextension=".csv")
        if path:
            entry.delete(0, tk.END)
            entry.insert(0, path)

    @run_in_thread
    def do_download(self):
        term = self.dl_search.get().strip()
        if not term:
            self.root.after(0, lambda: messagebox.showwarning("Download", "Enter a search term."))
            return
        cmd = [sys.executable, str(PROJECT_ROOT / "download_clips.py"), term]
        browser = self.dl_browser.get().strip().lower()
        if browser and browser != "file":
            cmd.extend(["--cookies-from-browser", browser])
        media = self.dl_media_type.get().strip().lower()
        if media and media in ("pictures", "videos", "both"):
            cmd.extend(["--media-type", media])
        max_val = self.dl_max_files.get().strip()
        if max_val:
            try:
                n = int(max_val)
                if n > 0:
                    cmd.extend(["--max-files", str(n)])
            except ValueError:
                pass
        out_dir = self.dl_output_dir.get().strip()
        if out_dir:
            cmd.extend(["--output-dir", out_dir])
        run_script(self.log, cmd, ui_root=self.root)

    @run_in_thread
    def do_purge(self):
        folder = self.purge_folder.get().strip()
        if not folder or not Path(folder).exists():
            self.root.after(0, lambda: messagebox.showwarning("Purge", "Select a valid folder."))
            return
        cmd = [sys.executable, str(PROJECT_ROOT / "purge_low_quality.py"), "--folder", folder]
        run_script(self.log, cmd, ui_root=self.root)

    @run_in_thread
    def do_process(self):
        folder = self.proc_folder.get().strip()
        if not folder or not Path(folder).exists():
            self.root.after(0, lambda: messagebox.showwarning("Process", "Select a valid folder."))
            return
        cmd = [sys.executable, str(PROJECT_ROOT / "process_videos_for_nondetection.py"), "--folder", folder]
        run_script(self.log, cmd, ui_root=self.root)

    @run_in_thread
    def do_create(self):
        clips = self.create_clips.get().strip()
        use_random = self.create_wav_random.get()
        wav = self.create_wav.get().strip()
        wav_folder = self.create_wav_folder.get().strip()
        if not clips or not Path(clips).exists():
            self.root.after(0, lambda: messagebox.showwarning("Create", "Select a valid clip folder."))
            return
        if use_random:
            if not wav_folder or not Path(wav_folder).exists() or not Path(wav_folder).is_dir():
                self.root.after(0, lambda: messagebox.showwarning("Create", "Select a valid sound folder for random sound."))
                return
            audio_files = list(Path(wav_folder).glob("*.wav")) + list(Path(wav_folder).glob("*.WAV")) + list(Path(wav_folder).glob("*.mp3")) + list(Path(wav_folder).glob("*.MP3"))
            if not audio_files:
                self.root.after(0, lambda: messagebox.showwarning("Create", "No WAV/MP3 files found in the sound folder."))
                return
        else:
            if not wav or not Path(wav).exists():
                self.root.after(0, lambda: messagebox.showwarning("Create", "Select a valid WAV or MP3 file."))
                return
        out = self.create_output.get().strip() or "final_vertical"
        out_dir = self.create_output_dir.get().strip()
        try:
            count = int(self.create_count.get())
        except ValueError:
            count = 1
        effects = "--effects" if self.create_effects.get() else ""
        cmd = [sys.executable, str(PROJECT_ROOT / "create_video.py"), "--clip-folder", clips, "--output", out, "--num", str(count)]
        if use_random:
            cmd.extend(["--sound-folder", wav_folder])
        else:
            cmd.extend(["--wav", wav])
        if out_dir:
            cmd.extend(["--output-dir", out_dir])
        if effects:
            cmd.append(effects)
        run_script(self.log, cmd, ui_root=self.root)

    def _text_overlay_prompt_path(self):
        """Write the prompt text to a temp file; caller must delete the path when done."""
        prompt = self.text_prompt.get("1.0", tk.END).strip()
        if not prompt:
            return None, "Enter an OpenAI prompt."
        tf = tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".txt",
            delete=False,
            encoding="utf-8",
        )
        try:
            tf.write(prompt)
            tf.close()
            return tf.name, None
        except OSError as e:
            try:
                os.unlink(tf.name)
            except OSError:
                pass
            return None, str(e)

    @run_in_thread
    def do_text_overlay(self):
        inp = self.text_input.get().strip()
        if not inp or not Path(inp).exists():
            self.root.after(0, lambda: messagebox.showwarning("Text overlay", "Select a valid file or folder."))
            return
        try:
            font_size = int(self.text_font_size.get())
        except ValueError:
            font_size = 72
        position = self.text_position.get().strip() or "center"
        out = self.text_output.get().strip()
        api_key = self.text_api_key.get().strip()
        if not api_key:
            self.root.after(0, lambda: messagebox.showwarning("Text overlay", "Enter an OpenAI API key."))
            return

        path, err = self._text_overlay_prompt_path()
        if err:
            self.root.after(0, lambda m=err: messagebox.showwarning("Text overlay", m))
            return

        cmd = [
            sys.executable,
            str(PROJECT_ROOT / "generate_captions.py"),
            inp,
            "--prompt-file",
            path,
            "--font-size",
            str(font_size),
            "--position",
            position,
        ]
        if out:
            cmd.extend(["--output", out])
        if self.text_reveal_lines.get():
            cmd.append("--reveal-lines")

        env = os.environ.copy()
        env["OPENAI_API_KEY"] = api_key
        try:
            run_script(self.log, cmd, env=env, ui_root=self.root)
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

    @run_in_thread
    def do_upload(self):
        folder = self.upload_folder.get().strip()
        if not folder or not Path(folder).exists():
            self.root.after(0, lambda: messagebox.showwarning("Upload", "Select a valid folder."))
            return
        cmd = [sys.executable, str(PROJECT_ROOT / "upload_to_drive.py"), folder]
        drive_id = self.upload_drive_id.get().strip()
        if drive_id:
            cmd.extend(["--folder-id", drive_id])
        run_script(self.log, cmd, ui_root=self.root)

    @run_in_thread
    def do_create_csv(self):
        folder_id = self.csv_folder_id.get().strip()
        if not folder_id:
            self.root.after(0, lambda: messagebox.showwarning("Create CSV", "Enter a Drive folder ID."))
            return
        caption = self.csv_caption.get("1.0", tk.END).strip()
        out = self.csv_output.get().strip() or str(PROJECT_ROOT / "tiktok_posts.csv")
        cmd = [
            sys.executable,
            str(PROJECT_ROOT / "create_csv.py"),
            "--folder-id", folder_id,
            "--caption", caption,
            "--output", out,
        ]
        run_script(self.log, cmd, ui_root=self.root)

    @run_in_thread
    def do_video_overlay(self):
        bg = self.vo_background.get().strip()
        ov = self.vo_overlay.get().strip()
        if not bg or not Path(bg).exists():
            self.root.after(0, lambda: messagebox.showwarning("Video overlay", "Select a valid background video or folder."))
            return
        if not ov or not Path(ov).exists() or not Path(ov).is_file():
            self.root.after(0, lambda: messagebox.showwarning("Video overlay", "Select a valid overlay video file."))
            return
        try:
            size_val = float(self.vo_size.get())
        except ValueError:
            size_val = 25.0
        position = self.vo_position.get().strip() or "bottom-right"
        try:
            start_p = float(self.vo_start.get()) / 100.0
            end_p = float(self.vo_end.get()) / 100.0
        except ValueError:
            self.root.after(0, lambda: messagebox.showwarning("Video overlay", "Start% and End% must be numbers between 0 and 100."))
            return
        if not (0.0 <= start_p < end_p <= 1.0):
            self.root.after(0, lambda: messagebox.showwarning("Video overlay", "Start% must be < End%, both between 0 and 100."))
            return
        effect = self.vo_effect.get().strip() or "none"
        cmd = [
            sys.executable,
            str(PROJECT_ROOT / "add_video_overlay.py"),
            bg,
            ov,
            "--position", position,
            "--size", str(size_val),
            "--start", str(start_p),
            "--end", str(end_p),
            "--effect", effect,
        ]
        if not self.vo_loop.get():
            cmd.append("--no-loop")
        out = self.vo_output.get().strip()
        if out:
            cmd.extend(["--output", out])
        run_script(self.log, cmd, ui_root=self.root)

    @run_in_thread
    def do_crt_effect(self):
        inp = self.crt_input.get().strip()
        if not inp or not Path(inp).exists():
            self.root.after(0, lambda: messagebox.showwarning("CRT effect", "Select a valid video file or folder."))
            return
        cmd = [sys.executable, str(PROJECT_ROOT / "add_crt_effect.py"), inp]
        strength = self.crt_strength.get().strip()
        if strength:
            try:
                val = float(strength)
                if val > 0:
                    cmd.extend(["--strength", str(val)])
            except ValueError:
                pass
        out = self.crt_output.get().strip()
        if out:
            cmd.extend(["--output", out])
        run_script(self.log, cmd, ui_root=self.root)

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    ClipperGUI().run()
