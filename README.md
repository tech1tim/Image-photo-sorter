# Image Sorter

> **PCs and laptops only.** This tool is designed for desktop and laptop
> computers running Windows, macOS, or desktop Linux. It is **not** for
> mobile devices (phones, tablets). The program refuses to run on Android,
> iOS, and iPadOS even when a Python runtime is available on them.

A free, security-hardened, cross-platform (**Windows** and **macOS**)
command-line tool that scans a folder for photos and images, then sorts
them into `YYYY/MM` folders based on the date they were taken.

**Two interfaces are included:**

- **GUI app** — `image_sorter_app.py` (or `run_app.bat` / `run_app.command`).
  A desktop application with a classic white interface. No login required —
  just open and sort. Folder pickers, checkboxes for every option, live log,
  progress bar, status bar.
- **CLI tool** — `image_sorter.py`. The original command-line interface,
  for scripting and automation.

## Quick start with the GUI

```bash
pip install -r requirements.txt

# Windows
run_app.bat

# macOS
./run_app.command

# Or directly
python image_sorter_app.py
```

No login. No account. No network. Just pick a source folder, pick an output
folder, click **Dry Run** to preview, then click **Sort Now** to sort.

- Free and open source (MIT)
- Python 3.9+
- Works on Windows and macOS (Linux too)
- Reads EXIF date (`DateTimeOriginal` / `DateTimeDigitized` / `DateTime`)
- Falls back to file modification time when no EXIF date is available
- Supports JPG, PNG, TIFF, BMP, GIF, WEBP, **HEIC / HEIF (iPhone)**, AVIF,
  and common RAW formats (CR2, NEF, ARW, DNG)
- Default action: **move** (use `--copy` for a non-destructive run)
- **Twelve security layers** (see [SECURITY.md](SECURITY.md)):
  path safety, symlink protection, decompression bomb protection, magic
  byte verification, atomic writes, SHA-256 integrity verification, audit
  log, JSON manifest, strict mode, hidden directory skipping, size
  ceiling, per-file error isolation
- Handles filename collisions and skips duplicate files
- Per-file error handling — one bad file never stops the whole run

## Documentation

| Document | What it covers |
| --- | --- |
| **[user_guide.pdf](user_guide.pdf)** | 37-page user guide: quick start, install, CLI reference, worked examples, full security model chapter, troubleshooting, FAQ, appendices |
| **[user_guide.html](user_guide.html)** | HTML source for the user guide, editable |
| **[INSTALL.md](INSTALL.md)** | Full step-by-step installation guide for Windows and macOS, with troubleshooting |
| **[SECURITY.md](SECURITY.md)** | Security model, threat model, all twelve security layers, vulnerability reporting |

## Files

| File | Purpose |
| --- | --- |
| `image_sorter_app.py` | **GUI app** — desktop application, no login required |
| `image_sorter.py` | **CLI tool** — command-line interface for scripting |
| `run_app.bat` | Windows launcher for the GUI app |
| `run_app.command` | macOS/Linux launcher for the GUI app |
| `run.bat` | Windows launcher for the CLI tool |
| `run.command` | macOS/Linux launcher for the CLI tool |
| `requirements.txt` | Python dependencies (Pillow + pillow-heif) |
| `pyproject.toml` | Enables `pip install .` and the `image-sorter` console script |

## Quick install

```bash
pip install -r requirements.txt
```

Requires two free libraries: [Pillow](https://python-pillow.org/) and
[pillow-heif](https://github.com/carsales/pillow-heif) (both MIT / BSD-style
licensed). See [INSTALL.md](INSTALL.md) for the full procedure.

## Quick start

```bash
# Preview what would happen — no files are modified
python image_sorter.py ~/Pictures --dry-run -v

# Copy (non-destructive) into a new sorted folder
python image_sorter.py ~/Pictures --copy -o ~/Pictures/sorted

# Move (default; frees disk space) once you are happy
python image_sorter.py ~/Pictures -o ~/Pictures/sorted
```

On Windows the commands are identical except for `python` instead of
`python3` and Windows-style paths.

## Usage

```bash
python image_sorter.py <source_dir> [options]
```

### Options

| Option            | Description                                                              |
| ----------------- | ------------------------------------------------------------------------ |
| `source`          | Source folder to scan (recursive by default).                            |
| `-o, --output DIR`| Destination folder. Default: `<source>/sorted`.                          |
| `--copy`          | Copy files instead of moving them (keeps originals in place).            |
| `--no-recursive`  | Only scan the top level of the source folder.                            |
| `--no-fallback`   | Skip files that have no EXIF date instead of using the file mtime.       |
| `--include-hidden`| Descend into hidden directories (`.dotfile` dirs).                       |
| `--strict`        | Strict mode: refuse symlinks, require EXIF, refuse overwrites, fail on first error. |
| `--max-size SIZE` | Refuse files larger than this. Examples: `100MB`, `1GB`, `0` for no limit. Default: `250MB`. |
| `--no-audit`      | Do not write the audit log or JSON manifest.                             |
| `--allow-output-in-source` | Allow output folder inside source folder (otherwise refused).   |
| `--dry-run`       | Preview only; no files are moved or copied.                              |
| `-v, --verbose`   | Print every file as it is processed.                                     |
| `-h, --help`      | Show the help message and exit.                                          |

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Success: every file was processed without errors (some may have been skipped for legitimate reasons). |
| 1 | One or more files errored. The rest completed. Check the audit log. |
| 2 | Invalid arguments or a path-safety refusal. No files were processed. |
| 3 | Mobile platform refusal: the tool detected Android, iOS, or iPadOS and refused to start. |

## How dates are chosen

For each image the tool reads EXIF metadata and uses, in order:

1. `DateTimeOriginal`   — the moment the photo was taken
2. `DateTimeDigitized`  — when the photo was digitized
3. `DateTime`           — last modified in the camera

If none of these are present (e.g. for a PNG screenshot or a downloaded
image with its EXIF stripped), it falls back to the file's modification
time on disk. Use `--no-fallback` (or `--strict`) to skip such files
instead.

## Output structure

```
<output>/
  2024/
    01/
      IMG_1234.jpg
      ...
    02/
      ...
  2025/
    03/
      ...
  .image_sorter_audit.log      # append-only CSV of every operation
  .image_sorter_manifest.json  # JSON summary of the most recent run
```

## Duplicate handling

- If a file with the same name already exists in the destination **and the
  contents match (SHA-256)**, the source file is skipped (counted as
  `duplicates`).
- If a file with the same name already exists but the **contents differ**,
  a `_1`, `_2`, ... suffix is added to the incoming file's name.

## Audit log and manifest

Every operation is appended to `<output>/.image_sorter_audit.log` (CSV:
timestamp, action, source, destination, SHA-256, size, status). At the end
of each run, a JSON manifest is written to
`<output>/.image_sorter_manifest.json` summarising the run. On POSIX the
audit log is created with mode `0600`. See [Appendix B & C of the user
guide](user_guide.pdf) for the full format.

## Security

The tool refuses system directories, skips symlinks that escape the source
tree, verifies image magic bytes (don't trust the extension), uses atomic
writes with SHA-256 integrity verification, and writes an audit log and
manifest of every operation. Use `--strict` for the paranoid preset.

See [SECURITY.md](SECURITY.md) for the full security model.

## Notes

- The default action is **MOVE**. If you want to keep originals in place,
  use `--copy`.
- For the first run on a large library, the user guide recommends
  `--dry-run` first, then `--copy`, and only switch to the default move
  once you are happy with the result.
- HEIC / HEIF support requires `pillow-heif`. The script auto-registers
  the plugin on import; nothing else needs to be configured.
- The script never deletes files that it cannot parse — it logs an error
  and continues with the next file.
- For very large libraries (10,000+ files), expect roughly 30–90 seconds
  on an SSD. The SHA-256 integrity verification dominates runtime.

## License

MIT. See [LICENSE](LICENSE).
