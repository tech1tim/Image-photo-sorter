# Installation Guide

> **PCs and laptops only.** Image Sorter is designed for desktop and laptop
> computers. It refuses to run on mobile devices (phones, tablets) even when
> a Python runtime is available on them (e.g. Termux on Android, Pythonista
> on iOS). If you try to run it on a mobile device, you will see:
>
> ```
> ERROR: Image Sorter is designed for PCs and laptops only.
> It cannot be run on mobile devices (phones, tablets).
> Please run on a Windows, macOS, or desktop Linux computer.
> ```

This guide walks you through installing Image Sorter on **Windows** and
**macOS** from scratch. No prior Python experience is required, but basic
terminal use is assumed. If you run into trouble, see the
[Troubleshooting](#troubleshooting) section at the bottom.

---

## Table of contents

1. [Prerequisites](#1-prerequisites)
2. [Install on Windows](#2-install-on-windows)
3. [Install on macOS](#3-install-on-macos)
4. [Verify the installation](#4-verify-the-installation)
5. [Alternative: install as a pip package](#5-alternative-install-as-a-pip-package)
6. [Uninstall](#6-uninstall)
7. [Troubleshooting](#troubleshooting)

---

## 1. Prerequisites

| Requirement | Minimum | Recommended |
| --- | --- | --- |
| Operating system | Windows 10 (64-bit) or macOS 10.15 Catalina | Windows 11 or macOS 13+ |
| Device type | PC or laptop (desktop computer) — not a phone or tablet | — |
| Python | 3.9 | 3.11 or 3.12 |
| Free disk space | ~200 MB (Python + Pillow + pillow-heif) | 1 GB if scanning a large library |
| Internet access | Required during install (downloads Pillow + pillow-heif) | — |

The only two Python libraries the tool depends on are:

- **Pillow** — image parsing, EXIF reading, format support.
- **pillow-heif** — adds HEIC / HEIF / AVIF support to Pillow (used for
  iPhone photos).

Both are free and open source (MIT / BSD-style licenses).

---

## 2. Install on Windows

### Step 2.1 — Install Python

1. Open <https://www.python.org/downloads/windows/> in your browser.
2. Download the latest **Python 3.11** or **3.12** installer (64-bit).
3. Run the installer. **Important:** in the first screen, check the box
   that says **"Add python.exe to PATH"** at the bottom before clicking
   *Install*.
4. Wait for the install to finish, then click *Close*.

### Step 2.2 — Open a terminal

Press `Win + R`, type `cmd`, and press Enter. (PowerShell also works.)
For the rest of this guide, the `$` prompt is just a placeholder — only
type what comes after it.

### Step 2.3 — Verify Python is installed

```cmd
python --version
```

You should see something like `Python 3.12.2`. If you see
`'python' is not recognized as an internal or external command`, Python is
not on your PATH. Re-install Python with the *Add to PATH* box checked, or
use the Python launcher:

```cmd
py --version
```

### Step 2.4 — Get the program

Either clone the repository with Git:

```cmd
git clone https://github.com/tech1tim/Image-image-sorter.git
cd Image-image-sorter
```

…or download the source as a ZIP from
<https://github.com/tech1tim/Image-image-sorter>, extract it, and `cd`
into the extracted folder.

### Step 2.5 — Create a virtual environment (recommended)

A virtual environment keeps the tool's dependencies isolated from your
system Python.

```cmd
python -m venv .venv
.venv\Scripts\activate
```

You should now see `(.venv)` at the start of your prompt.

### Step 2.6 — Install the dependencies

```cmd
pip install -r requirements.txt
```

This downloads Pillow and pillow-heif (roughly 20–30 MB total). On a slow
connection this can take a minute or two.

### Step 2.7 — Use the launcher script (optional)

For convenience, the repo ships a `run.bat` that activates the venv and
runs the program with whatever arguments you pass:

```cmd
run.bat "C:\Users\you\Pictures"
```

If you did not create a virtual environment, just call Python directly:

```cmd
python image_sorter.py "C:\Users\you\Pictures"
```

---

## 3. Install on macOS

### Step 3.1 — Install Python

macOS ships with an old system Python (or none on recent versions).
Install a current Python 3 via **Homebrew**:

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
brew install python@3.12
```

Verify:

```bash
python3 --version
```

You should see `Python 3.12.x` or newer.

> Alternatively, download the official installer from
> <https://www.python.org/downloads/macos/> and run it.

### Step 3.2 — Open Terminal

`Cmd + Space`, type `Terminal`, press Enter.

### Step 3.3 — Get the program

```bash
git clone https://github.com/tech1tim/Image-image-sorter.git
cd Image-image-sorter
```

Or download the ZIP from the repository page and extract it.

### Step 3.4 — Create a virtual environment (recommended)

```bash
python3 -m venv .venv
source .venv/bin/activate
```

You should see `(.venv)` at the start of your prompt.

### Step 3.5 — Install the dependencies

```bash
pip install -r requirements.txt
```

### Step 3.6 — Use the launcher script (optional)

The repo ships a `run.command` that you can double-click in Finder or run
from the terminal:

```bash
./run.command ~/Pictures
```

If you did not create a virtual environment, call Python directly:

```bash
python3 image_sorter.py ~/Pictures
```

> **Note on permissions:** macOS may prompt the first time you run a
> `.command` file downloaded from the internet. Right-click → *Open* →
> *Open* in the warning dialog to allow it.

---

## 4. Verify the installation

Run the tool with `--help`:

```bash
python image_sorter.py --help
```

You should see usage text listing every flag. If you see
`ImportError: No module named 'PIL'` or
`ImportError: No module named 'pillow_heif'`, the dependencies are not
installed — re-run `pip install -r requirements.txt` inside your
activated virtual environment.

Quick smoke test on a small folder:

```bash
python image_sorter.py ~/Downloads --dry-run -v
```

The `--dry-run` flag means nothing will actually be moved or copied; the
tool will just print what it would do.

---

## 5. Alternative: install as a pip package

If you would rather install Image Sorter system-wide (or in a venv) so you
can call `image-sorter` from anywhere, the repository ships a
`pyproject.toml`. From inside the repository folder:

```bash
pip install .
```

After this, the `image-sorter` command is available:

```bash
image-sorter ~/Pictures
```

To install in development mode (edits to the source are picked up
immediately):

```bash
pip install -e .
```

To uninstall:

```bash
pip uninstall image-sorter
```

---

## 6. Uninstall

1. Deactivate the virtual environment (if any):

   ```bash
   deactivate     # macOS / Linux
   deactivate     # Windows (same command)
   ```

2. Delete the repository folder.

3. (Optional) Uninstall Python and Homebrew if you no longer need them.

The tool never installs anything into system directories, so there is
nothing else to clean up.

---

## Troubleshooting

### `python` or `python3` is not recognized

Python is not on your PATH.

- **Windows:** re-run the Python installer, click *Modify*, and make sure
  *Add Python to environment variables* is checked.
- **macOS:** use `python3` instead of `python`, or install via Homebrew
  (`brew install python@3.12`).

### `pip` is not recognized

Usually fixed by using `python -m pip` instead of `pip`:

```bash
python -m pip install -r requirements.txt     # Windows
python3 -m pip install -r requirements.txt     # macOS
```

### `ImportError: No module named 'PIL'`

The Pillow library is not installed in the active environment. Re-run
`pip install -r requirements.txt`. Make sure your virtual environment is
activated (you should see `(.venv)` in the prompt).

### `ImportError: No module named 'pillow_heif'`

Same as above — pillow-heif is missing. Re-run the install command.

### `PermissionError: [Errno 13] Permission denied`

You are trying to write into a folder you do not own. Choose a different
output folder with `-o`, or run from an account that owns the source.

### HEIC files are silently skipped

This means pillow-heif is not installed (or the script was started before
it was installed). Install it and re-run.

### The tool refuses my source folder with "system directory"

This is the path-safety guard refusing `/etc`, `/usr`, `C:\Windows`, etc.
Copy the photos you want to sort into a normal user folder first, then
point the tool at that folder.

### `ERROR: Image Sorter is designed for PCs and laptops only.`

You are running the tool on a mobile device (Android, iOS, or iPadOS),
even through a mobile Python runtime like Termux or Pythonista. The tool
refuses to run on mobile platforms. Transfer your photos to a PC or laptop
running Windows, macOS, or desktop Linux, and run the tool there.

### `ERROR: output folder cannot be the same as source folder`

Pick a different output folder with `-o`, or use `--allow-output-in-source`
if you really want output inside source.

### Performance is slow

- The integrity-verification step does a SHA-256 of every file before and
  after copying. For very large libraries this dominates runtime.
  Unfortunately it is the most important safety check, so there is no
  `--fast` flag to disable it.
- For a 10,000-file library expect roughly 30–90 seconds on an SSD.
- HEIC decoding is slower than JPEG; expect ~0.05 s per HEIC file.

### Other issues

Open an issue at
<https://github.com/tech1tim/Image-image-sorter/issues> and include:

1. Operating system and version
2. Python version (`python --version`)
3. The exact command you ran
4. The full error output (or the relevant lines from the audit log)
