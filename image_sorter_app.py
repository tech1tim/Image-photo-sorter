#!/usr/bin/env python3
"""
Image Sorter — GUI Application
==============================
A desktop GUI for the Image Sorter tool, with a classic white
"virtual machine software" aesthetic. No login required. Just open
and sort.

Wraps the core logic from image_sorter.py (scanning, security layers,
atomic writes, audit log) in a Tkinter interface:

  - Source / Output folder selectors
  - All CLI options as checkboxes and inputs
  - Dry Run / Sort / Cancel buttons
  - Live log area with timestamps
  - Progress bar
  - Status bar

Cross-platform: Windows and macOS (tkinter is built in). On Linux,
install python3-tk if it is not already present.
"""

from __future__ import annotations

import os
import sys
import threading
import queue
import datetime
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path
from typing import Optional

# --- Import core logic from the CLI module ---------------------------------

# Make sure we can import image_sorter.py from the same directory.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from image_sorter import (
        check_platform,
        validate_paths,
        scan_images,
        process_file,
        AuditLog,
        write_manifest,
        parse_size,
        DEFAULT_MAX_SIZE_BYTES,
        AUDIT_LOG_NAME,
        MANIFEST_NAME,
        IMAGE_EXTENSIONS,
    )
except ImportError:
    print(
        "ERROR: could not import image_sorter.py.\n"
        "Make sure image_sorter.py is in the same folder as this file.\n",
        file=sys.stderr,
    )
    sys.exit(1)

try:
    from PIL import Image  # noqa: F401 — verify Pillow is available
except ImportError:
    print(
        "ERROR: Pillow is not installed. Run:\n"
        "    pip install -r requirements.txt\n",
        file=sys.stderr,
    )
    sys.exit(1)


# === Classic white VM colour palette =======================================

COLORS = {
    "bg":          "#f0f0f0",   # classic light grey window background
    "panel":       "#ffffff",   # white content panels
    "panel_alt":   "#fafafa",   # very light grey for alternating areas
    "border":      "#c0c0c0",   # grey borders (classic 3D bevel)
    "border_dark": "#808080",   # darker border for sunken relief
    "button":      "#f0f0f0",   # button background
    "button_hover": "#e0e0e0",  # button hover
    "text":        "#000000",   # black text
    "text_muted":  "#606060",   # grey text for secondary info
    "accent":      "#0078d4",   # Windows blue
    "accent_dark": "#005a9e",   # darker blue for pressed state
    "log_bg":      "#ffffff",   # log area background (white)
    "log_text":    "#000000",   # log text
    "status_bg":   "#e0e0e0",   # status bar background
    "success":     "#107c10",   # green
    "warning":     "#ca5010",   # orange
    "error":       "#d13438",   # red
    "title_bar":   "#ffffff",   # title area background
}

# Font choices — classic desktop look
FONT_FAMILY = "Segoe UI" if sys.platform == "win32" else "Helvetica"
FONT_MONO = "Consolas" if sys.platform == "win32" else "Courier"


# === Sort worker thread ====================================================

class SortWorker(threading.Thread):
    """Runs the sort in a background thread, sending updates to a queue."""

    def __init__(self, app, source, output, options):
        super().__init__(daemon=True)
        self.app = app
        self.source = source
        self.output = output
        self.options = options
        self.cancel_event = threading.Event()
        self.msg_queue = queue.Queue()
        self.counts = {
            "moved": 0, "copied": 0,
            "skipped": 0, "no-date": 0, "no-exif": 0,
            "not-image": 0, "too-big": 0, "bomb": 0, "error": 0,
        }
        self.total = 0

    def log(self, message: str, tag: str = "") -> None:
        """Put a log message on the queue (thread-safe)."""
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.msg_queue.put(("log", f"[{ts}] {message}", tag))

    def update_progress(self, current: int, total: int) -> None:
        self.msg_queue.put(("progress", current, total))

    def update_status(self, text: str) -> None:
        self.msg_queue.put(("status", text, None))

    def finished(self, success: bool) -> None:
        self.msg_queue.put(("finished", success, None))

    def run(self):
        """Main worker loop."""
        opts = self.options
        move = not opts["copy"]
        dry_run = opts["dry_run"]
        recursive = opts["recursive"]
        include_hidden = opts["include_hidden"]
        strict = opts["strict"]
        no_fallback = opts["no_fallback"]
        no_audit = opts["no_audit"]
        allow_output_in_source = opts["allow_output_in_source"]

        # Parse max-size
        try:
            max_size = parse_size(opts["max_size"]) if opts["max_size"] else DEFAULT_MAX_SIZE_BYTES
        except Exception:
            max_size = DEFAULT_MAX_SIZE_BYTES

        # --- Path safety ---
        try:
            validate_paths(
                self.source, self.output,
                allow_output_in_source=allow_output_in_source,
            )
        except SystemExit as e:
            self.log(str(e), "error")
            self.update_status("Error: path validation failed")
            self.finished(False)
            return

        # --- Prepare output + audit ---
        if not dry_run:
            self.output.mkdir(parents=True, exist_ok=True)

        audit = None
        if not no_audit and not dry_run:
            audit = AuditLog(self.output / AUDIT_LOG_NAME)

        action_word = "Moving" if move else "Copying"
        if dry_run:
            self.log("DRY RUN — no files will be modified.", "warning")
        else:
            self.log(f"{action_word} images from {self.source} into {self.output}")
            self.log(f"Mode: {'recursive' if recursive else 'top-level only'}, "
                     f"fallback: {'off' if no_fallback else 'on'}, "
                     f"strict: {'on' if strict else 'off'}, "
                     f"max-size: {'unlimited' if max_size is None else max_size}")
            if audit:
                self.log(f"Audit log: {audit.path}")

        # --- First pass: scan and count ---
        self.update_status("Scanning for images...")
        try:
            images = list(scan_images(
                self.source,
                recursive=recursive,
                include_hidden=include_hidden,
                strict=strict,
            ))
        except Exception as e:
            self.log(f"ERROR during scan: {e}", "error")
            self.update_status("Error during scan")
            self.finished(False)
            return

        self.total = len(images)
        self.log(f"Found {self.total} image file(s).", "info")

        if self.total == 0:
            self.log("No images found. Nothing to do.", "warning")
            self.update_status("Ready")
            self.finished(True)
            return

        # --- Second pass: process ---
        started_at = datetime.datetime.now(datetime.timezone.utc)

        for i, src in enumerate(images):
            if self.cancel_event.is_set():
                self.log("Cancelled by user.", "warning")
                break

            self.update_progress(i, self.total)
            self.update_status(f"Processing {i+1} / {self.total}: {src.name}")

            status = process_file(
                src, self.output,
                move=move,
                dry_run=dry_run,
                no_fallback=no_fallback,
                strict=strict,
                verbose=False,  # we generate our own log messages
                max_size_bytes=max_size,
                audit=audit,
            )
            self.counts[status] = self.counts.get(status, 0) + 1

            # Log the result
            action = "mv" if move else "cp"
            if status in ("moved", "copied"):
                # Compute the destination for display
                date, _ = _get_date_for_log(src)
                if date:
                    dest = self.output / f"{date.year:04d}" / f"{date.month:02d}" / src.name
                    self.log(f"[{action}] {src.name}  ->  {dest.relative_to(self.output)}", "success")
                else:
                    self.log(f"[{action}] {src.name}", "success")
            elif status == "skipped":
                self.log(f"[skip] {src.name}  (duplicate)", "muted")
            elif status == "no-date":
                self.log(f"[no-date] {src.name}", "muted")
            elif status == "no-exif":
                self.log(f"[no-exif] {src.name}", "muted")
            elif status == "not-image":
                self.log(f"[not-img] {src.name}  (magic bytes mismatch)", "warning")
            elif status == "too-big":
                self.log(f"[too-big] {src.name}", "warning")
            elif status == "bomb":
                self.log(f"[bomb] {src.name}  (decompression bomb)", "warning")
            elif status == "error":
                self.log(f"[error] {src.name}", "error")

            if strict and status == "error":
                self.log("Strict mode: aborting after first error.", "error")
                break

        finished_at = datetime.datetime.now(datetime.timezone.utc)
        self.update_progress(self.total, self.total)

        # --- Manifest ---
        if not dry_run and not no_audit:
            try:
                write_manifest(
                    self.output / MANIFEST_NAME,
                    source=self.source,
                    output_root=self.output,
                    move=move,
                    recursive=recursive,
                    include_hidden=include_hidden,
                    strict=strict,
                    no_fallback=no_fallback,
                    max_size_bytes=max_size,
                    started_at=started_at,
                    finished_at=finished_at,
                    counts=self.counts,
                    total=self.total,
                )
                self.log(f"Manifest: {self.output / MANIFEST_NAME}", "info")
            except Exception as e:
                self.log(f"WARNING: could not write manifest: {e}", "warning")

        # --- Summary ---
        self.log("", "")
        self.log("Summary", "info")
        self.log(f"  scanned        : {self.total}", "")
        if move:
            self.log(f"  moved          : {self.counts['moved']}", "success")
        else:
            self.log(f"  copied         : {self.counts['copied']}", "success")
        self.log(f"  duplicates     : {self.counts['skipped']}", "")
        self.log(f"  no date        : {self.counts['no-date']}", "")
        if no_fallback or strict:
            self.log(f"  no exif date   : {self.counts['no-exif']}", "")
        self.log(f"  not an image   : {self.counts['not-image']}", "")
        self.log(f"  too large      : {self.counts['too-big']}", "")
        self.log(f"  decompress bomb: {self.counts['bomb']}", "")
        self.log(f"  errors         : {self.counts['error']}", "error" if self.counts["error"] else "")

        if self.cancel_event.is_set():
            self.update_status("Cancelled")
        elif self.counts["error"] > 0:
            self.update_status(f"Done with {self.counts['error']} error(s)")
        else:
            self.update_status("Done")

        self.finished(self.counts["error"] == 0)


def _get_date_for_log(path: Path):
    """Get the date for a file, for log display purposes."""
    try:
        from image_sorter import get_image_date
        return get_image_date(path)
    except Exception:
        return None, "none"


# === Main GUI application ==================================================

class ImageSorterApp:
    """The main GUI window."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.worker: Optional[SortWorker] = None

        self.root.title("Image Sorter")
        self.root.geometry("900x700")
        self.root.minsize(700, 500)
        self.root.configure(bg=COLORS["bg"])

        # Platform check
        try:
            check_platform()
        except SystemExit:
            # check_platform exits with code 3 on mobile — show a dialog
            messagebox.showerror(
                "PCs and laptops only",
                "Image Sorter is designed for PCs and laptops only.\n"
                "It cannot be run on mobile devices (phones, tablets).\n"
                "Please run on a Windows, macOS, or desktop Linux computer.",
            )
            self.root.destroy()
            return

        # --- Variables ---
        self.source_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.copy_var = tk.BooleanVar(value=False)
        self.strict_var = tk.BooleanVar(value=False)
        self.no_fallback_var = tk.BooleanVar(value=False)
        self.include_hidden_var = tk.BooleanVar(value=False)
        self.recursive_var = tk.BooleanVar(value=True)
        self.no_audit_var = tk.BooleanVar(value=False)
        self.allow_output_in_source_var = tk.BooleanVar(value=False)
        self.dry_run_var = tk.BooleanVar(value=False)
        self.max_size_var = tk.StringVar(value="250MB")

        # --- Build UI ---
        self._build_menu()
        self._build_header()
        self._build_folder_selectors()
        self._build_options_panel()
        self._build_action_buttons()
        self._build_log_area()
        self._build_status_bar()

        # Initial status
        self.update_status("Ready")
        self.append_log("Image Sorter ready. Select a source folder to begin.", "info")
        self.append_log(
            f"Supported formats: {', '.join(sorted(e.lstrip('.') for e in IMAGE_EXTENSIONS))}",
            "muted",
        )
        self.append_log("", "")

    # --- UI construction ---------------------------------------------------

    def _build_menu(self):
        menubar = tk.Menu(self.root, bg=COLORS["panel"], fg=COLORS["text"],
                          activebackground=COLORS["accent"],
                          activeforeground="#ffffff", relief=tk.FLAT)

        file_menu = tk.Menu(menubar, tearoff=0, bg=COLORS["panel"],
                            fg=COLORS["text"],
                            activebackground=COLORS["accent"],
                            activeforeground="#ffffff")
        file_menu.add_command(label="Open Source Folder...", command=self.browse_source)
        file_menu.add_command(label="Set Output Folder...", command=self.browse_output)
        file_menu.add_separator()
        file_menu.add_command(label="Clear Log", command=self.clear_log)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.on_close)
        menubar.add_cascade(label="File", menu=file_menu)

        help_menu = tk.Menu(menubar, tearoff=0, bg=COLORS["panel"],
                            fg=COLORS["text"],
                            activebackground=COLORS["accent"],
                            activeforeground="#ffffff")
        help_menu.add_command(label="About Image Sorter", command=self.show_about)
        help_menu.add_command(label="User Guide", command=self.open_user_guide)
        menubar.add_cascade(label="Help", menu=help_menu)

        self.root.config(menu=menubar)

    def _build_header(self):
        """Classic white title bar area."""
        header = tk.Frame(self.root, bg=COLORS["title_bar"], height=50)
        header.pack(fill=tk.X, padx=0, pady=0)
        header.pack_propagate(False)

        title = tk.Label(
            header, text="Image Sorter",
            font=(FONT_FAMILY, 16, "bold"),
            bg=COLORS["title_bar"], fg=COLORS["text"],
        )
        title.pack(side=tk.LEFT, padx=16, pady=8)

        subtitle = tk.Label(
            header,
            text="Security-hardened photo organiser  —  PCs and laptops only",
            font=(FONT_FAMILY, 9),
            bg=COLORS["title_bar"], fg=COLORS["text_muted"],
        )
        subtitle.pack(side=tk.LEFT, padx=4, pady=8, anchor=tk.S)

        # Separator line
        sep = tk.Frame(self.root, bg=COLORS["border_dark"], height=1)
        sep.pack(fill=tk.X)

    def _build_folder_selectors(self):
        frame = tk.Frame(self.root, bg=COLORS["bg"])
        frame.pack(fill=tk.X, padx=16, pady=(12, 4))

        # Source folder
        src_frame = tk.Frame(frame, bg=COLORS["bg"])
        src_frame.pack(fill=tk.X, pady=2)
        tk.Label(
            src_frame, text="Source Folder:", width=15, anchor=tk.W,
            font=(FONT_FAMILY, 10), bg=COLORS["bg"], fg=COLORS["text"],
        ).pack(side=tk.LEFT)
        src_entry = tk.Entry(
            src_frame, textvariable=self.source_var,
            font=(FONT_FAMILY, 10), bg=COLORS["panel"], fg=COLORS["text"],
            relief=tk.SUNKEN, bd=2,
        )
        src_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 4))
        tk.Button(
            src_frame, text="Browse...", command=self.browse_source,
            font=(FONT_FAMILY, 10), bg=COLORS["button"], fg=COLORS["text"],
            relief=tk.RAISED, bd=2, padx=12, pady=2,
            activebackground=COLORS["button_hover"],
        ).pack(side=tk.LEFT)

        # Output folder
        out_frame = tk.Frame(frame, bg=COLORS["bg"])
        out_frame.pack(fill=tk.X, pady=2)
        tk.Label(
            out_frame, text="Output Folder:", width=15, anchor=tk.W,
            font=(FONT_FAMILY, 10), bg=COLORS["bg"], fg=COLORS["text"],
        ).pack(side=tk.LEFT)
        tk.Entry(
            out_frame, textvariable=self.output_var,
            font=(FONT_FAMILY, 10), bg=COLORS["panel"], fg=COLORS["text"],
            relief=tk.SUNKEN, bd=2,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 4))
        tk.Button(
            out_frame, text="Browse...", command=self.browse_output,
            font=(FONT_FAMILY, 10), bg=COLORS["button"], fg=COLORS["text"],
            relief=tk.RAISED, bd=2, padx=12, pady=2,
            activebackground=COLORS["button_hover"],
        ).pack(side=tk.LEFT)

    def _build_options_panel(self):
        """Classic white panel with a sunken border containing checkboxes."""
        outer = tk.Frame(self.root, bg=COLORS["bg"])
        outer.pack(fill=tk.X, padx=16, pady=(4, 4))

        # Panel with sunken relief (classic 3D look)
        panel = tk.LabelFrame(
            outer, text="Options",
            font=(FONT_FAMILY, 10, "bold"),
            bg=COLORS["panel"], fg=COLORS["text"],
            relief=tk.GROOVE, bd=2,
            padx=12, pady=8,
        )
        panel.pack(fill=tk.X)

        # Two-column checkbox layout
        left_col = tk.Frame(panel, bg=COLORS["panel"])
        left_col.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))

        right_col = tk.Frame(panel, bg=COLORS["panel"])
        right_col.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # "no_audit" is inverted: the checkbox says "Write audit log",
        # which is True by default (audit on). no_audit = not write_audit.
        self.write_audit_var = tk.BooleanVar(value=True)

        checkboxes = [
            (left_col, "Copy files (keep originals)", self.copy_var),
            (left_col, "Recursive scan", self.recursive_var),
            (left_col, "Include hidden directories", self.include_hidden_var),
            (left_col, "Write audit log + manifest", self.write_audit_var),
            (right_col, "Strict mode (refuse symlinks, require EXIF)", self.strict_var),
            (right_col, "Skip files without EXIF date (no mtime fallback)", self.no_fallback_var),
            (right_col, "Allow output inside source folder", self.allow_output_in_source_var),
            (right_col, "Dry run (preview only)", self.dry_run_var),
        ]

        for parent, label, var in checkboxes:
            cb = tk.Checkbutton(
                parent, text=label, variable=var,
                font=(FONT_FAMILY, 9), bg=COLORS["panel"], fg=COLORS["text"],
                activebackground=COLORS["panel"], activeforeground=COLORS["text"],
                selectcolor=COLORS["panel"],
            )
            cb.pack(anchor=tk.W, pady=1)

        # Max file size row
        size_frame = tk.Frame(panel, bg=COLORS["panel"])
        size_frame.pack(fill=tk.X, pady=(8, 0))
        tk.Label(
            size_frame, text="Max file size:",
            font=(FONT_FAMILY, 9), bg=COLORS["panel"], fg=COLORS["text"],
        ).pack(side=tk.LEFT)
        tk.Entry(
            size_frame, textvariable=self.max_size_var, width=10,
            font=(FONT_FAMILY, 9), bg=COLORS["panel"], fg=COLORS["text"],
            relief=tk.SUNKEN, bd=2,
        ).pack(side=tk.LEFT, padx=(4, 8))
        tk.Label(
            size_frame, text="(e.g. 100MB, 1GB, or 0 for no limit)",
            font=(FONT_FAMILY, 8), bg=COLORS["panel"], fg=COLORS["text_muted"],
        ).pack(side=tk.LEFT)

    def _build_action_buttons(self):
        frame = tk.Frame(self.root, bg=COLORS["bg"])
        frame.pack(fill=tk.X, padx=16, pady=(8, 4))

        self.btn_dry_run = tk.Button(
            frame, text="Dry Run", command=self.do_dry_run,
            font=(FONT_FAMILY, 10, "bold"), bg=COLORS["button"], fg=COLORS["text"],
            relief=tk.RAISED, bd=2, padx=20, pady=4,
            activebackground=COLORS["button_hover"],
        )
        self.btn_dry_run.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_sort = tk.Button(
            frame, text="Sort Now", command=self.do_sort,
            font=(FONT_FAMILY, 10, "bold"),
            bg=COLORS["accent"], fg="#ffffff",
            relief=tk.RAISED, bd=2, padx=20, pady=4,
            activebackground=COLORS["accent_dark"],
        )
        self.btn_sort.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_cancel = tk.Button(
            frame, text="Cancel", command=self.do_cancel, state=tk.DISABLED,
            font=(FONT_FAMILY, 10), bg=COLORS["button"], fg=COLORS["text"],
            relief=tk.RAISED, bd=2, padx=20, pady=4,
            activebackground=COLORS["button_hover"],
        )
        self.btn_cancel.pack(side=tk.LEFT)

    def _build_log_area(self):
        """Large white text area with a scrollbar — the main content."""
        outer = tk.Frame(self.root, bg=COLORS["bg"])
        outer.pack(fill=tk.BOTH, expand=True, padx=16, pady=(4, 4))

        # Label
        tk.Label(
            outer, text="Log:",
            font=(FONT_FAMILY, 10, "bold"),
            bg=COLORS["bg"], fg=COLORS["text"],
        ).pack(anchor=tk.W, pady=(0, 2))

        # Log frame with sunken relief (classic look)
        log_frame = tk.Frame(outer, bg=COLORS["border_dark"], relief=tk.SUNKEN, bd=2)
        log_frame.pack(fill=tk.BOTH, expand=True)

        # Text widget
        self.log_text = tk.Text(
            log_frame, wrap=tk.WORD, state=tk.DISABLED,
            font=(FONT_MONO, 9), bg=COLORS["log_bg"], fg=COLORS["log_text"],
            relief=tk.FLAT, bd=0, padx=8, pady=6,
            insertbackground=COLORS["text"],
        )

        # Scrollbar
        scrollbar = tk.Scrollbar(log_frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scrollbar.set)

        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Text tags for coloured output
        self.log_text.tag_configure("info", foreground=COLORS["accent"])
        self.log_text.tag_configure("success", foreground=COLORS["success"])
        self.log_text.tag_configure("warning", foreground=COLORS["warning"])
        self.log_text.tag_configure("error", foreground=COLORS["error"])
        self.log_text.tag_configure("muted", foreground=COLORS["text_muted"])

    def _build_status_bar(self):
        """Classic sunken status bar at the bottom with progress."""
        bar = tk.Frame(self.root, bg=COLORS["status_bg"], relief=tk.SUNKEN, bd=1)
        bar.pack(fill=tk.X, side=tk.BOTTOM)

        self.status_label = tk.Label(
            bar, text="Ready",
            font=(FONT_FAMILY, 9), bg=COLORS["status_bg"], fg=COLORS["text"],
            anchor=tk.W, padx=8,
        )
        self.status_label.pack(side=tk.LEFT)

        # Progress bar
        self.progress = ttk.Progressbar(
            bar, length=200, mode="determinate",
        )
        self.progress.pack(side=tk.RIGHT, padx=(8, 8), pady=3)

        self.progress_label = tk.Label(
            bar, text="0 / 0",
            font=(FONT_FAMILY, 9), bg=COLORS["status_bg"], fg=COLORS["text_muted"],
        )
        self.progress_label.pack(side=tk.RIGHT)

    # --- Actions -----------------------------------------------------------

    def browse_source(self):
        path = filedialog.askdirectory(title="Select Source Folder")
        if path:
            self.source_var.set(path)
            # Auto-fill output if empty
            if not self.output_var.get():
                self.output_var.set(os.path.join(path, "sorted"))

    def browse_output(self):
        path = filedialog.askdirectory(title="Select Output Folder")
        if path:
            self.output_var.set(path)

    def _collect_options(self, dry_run: bool = False) -> dict:
        return {
            "copy": self.copy_var.get(),
            "dry_run": dry_run,
            "recursive": self.recursive_var.get(),
            "include_hidden": self.include_hidden_var.get(),
            "strict": self.strict_var.get(),
            "no_fallback": self.no_fallback_var.get(),
            "no_audit": not self.write_audit_var.get(),  # inverted
            "allow_output_in_source": self.allow_output_in_source_var.get(),
            "max_size": self.max_size_var.get(),
        }

    def _validate_inputs(self) -> bool:
        source = self.source_var.get().strip()
        if not source:
            messagebox.showwarning("No source folder", "Please select a source folder.")
            return False
        if not os.path.isdir(source):
            messagebox.showerror("Invalid source", f"Not a directory:\n{source}")
            return False

        output = self.output_var.get().strip()
        if not output:
            messagebox.showwarning("No output folder", "Please select an output folder.")
            return False

        return True

    def do_dry_run(self):
        self._start_sort(dry_run=True)

    def do_sort(self):
        self._start_sort(dry_run=False)

    def _start_sort(self, dry_run: bool):
        if self.worker is not None and self.worker.is_alive():
            messagebox.showinfo("Busy", "A sort is already running. Click Cancel to stop it.")
            return

        if not self._validate_inputs():
            return

        source = Path(self.source_var.get().strip()).expanduser().resolve()
        output = Path(self.output_var.get().strip()).expanduser().resolve()
        options = self._collect_options(dry_run=dry_run)

        # Confirm before a real (non-dry-run) sort
        if not dry_run:
            action = "move" if not options["copy"] else "copy"
            msg = (
                f"You are about to {action} images from:\n\n"
                f"  {source}\n\n"
                f"into:\n\n"
                f"  {output}\n\n"
            )
            if action == "move":
                msg += (
                    "Move mode DELETES the source files after verifying the\n"
                    "destination. Make sure you have a backup if this is your\n"
                    "first run.\n\n"
                )
            msg += "Continue?"
            if not messagebox.askyesno("Confirm", msg):
                return

        # Clear log and prepare
        self.clear_log()
        self.progress["value"] = 0
        self.progress["maximum"] = 1

        # Disable buttons during sort
        self.btn_sort.config(state=tk.DISABLED)
        self.btn_dry_run.config(state=tk.DISABLED)
        self.btn_cancel.config(state=tk.NORMAL)

        # Start worker
        self.worker = SortWorker(self, source, output, options)
        self.worker.start()

        # Start polling the worker's message queue
        self._poll_worker_queue()

    def do_cancel(self):
        if self.worker is not None and self.worker.is_alive():
            self.worker.cancel_event.set()
            self.update_status("Cancelling...")

    def _poll_worker_queue(self):
        """Poll the worker's message queue and apply updates to the GUI.
        Runs on the main thread via root.after."""
        if self.worker is None:
            return
        try:
            while True:
                msg = self.worker.msg_queue.get_nowait()
                kind, arg1, arg2 = msg
                if kind == "log":
                    self.append_log(arg1, arg2 or "")
                elif kind == "progress":
                    self.update_progress(arg1, arg2)
                elif kind == "status":
                    self.update_status(arg1)
                elif kind == "finished":
                    self.sort_finished(arg1)
        except queue.Empty:
            pass

        # Keep polling if the worker is still alive
        if self.worker is not None and self.worker.is_alive():
            self.root.after(100, self._poll_worker_queue)

    def sort_finished(self, success: bool):
        """Called (on the main thread) when the worker finishes."""
        self.btn_sort.config(state=tk.NORMAL)
        self.btn_dry_run.config(state=tk.NORMAL)
        self.btn_cancel.config(state=tk.DISABLED)

    # --- Log and status updates (called from worker via root.after) --------

    def append_log(self, message: str, tag: str = "") -> None:
        self.log_text.config(state=tk.NORMAL)
        if tag:
            self.log_text.insert(tk.END, message + "\n", tag)
        else:
            self.log_text.insert(tk.END, message + "\n")
        self.log_text.see(tk.END)
        self.log_text.config(state=tk.DISABLED)

    def clear_log(self):
        self.log_text.config(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.config(state=tk.DISABLED)

    def update_progress(self, current: int, total: int):
        if total > 0:
            self.progress["maximum"] = total
            self.progress["value"] = current
            self.progress_label.config(text=f"{current} / {total}")
        else:
            self.progress["value"] = 0
            self.progress_label.config(text="0 / 0")

    def update_status(self, text: str):
        self.status_label.config(text=text)

    # --- Menu actions ------------------------------------------------------

    def show_about(self):
        messagebox.showinfo(
            "About Image Sorter",
            "Image Sorter v1.0.0\n\n"
            "A security-hardened, cross-platform tool that scans a folder\n"
            "for photos and images, then sorts them into YYYY/MM folders\n"
            "by the date they were taken.\n\n"
            "PCs and laptops only (Windows, macOS, desktop Linux).\n"
            "MIT License.\n\n"
            "https://github.com/tech1tim/Image-image-sorter",
        )

    def open_user_guide(self):
        guide_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "user_guide.pdf")
        if os.path.exists(guide_path):
            try:
                if sys.platform == "win32":
                    os.startfile(guide_path)
                elif sys.platform == "darwin":
                    import subprocess
                    subprocess.Popen(["open", guide_path])
                else:
                    import subprocess
                    subprocess.Popen(["xdg-open", guide_path])
            except Exception as e:
                messagebox.showinfo("User Guide", f"Open manually:\n{guide_path}\n\n({e})")
        else:
            messagebox.showinfo("User Guide", f"User guide not found at:\n{guide_path}")

    def on_close(self):
        if self.worker is not None and self.worker.is_alive():
            if not messagebox.askyesno("Confirm Exit", "A sort is still running. Exit anyway?"):
                return
            self.worker.cancel_event.set()
        self.root.destroy()


# === Entry point ===========================================================

def main():
    root = tk.Tk()
    app = ImageSorterApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
