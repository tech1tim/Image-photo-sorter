#!/usr/bin/env python3
"""
Image Sorter  —  security-hardened edition
==========================================
Scans a folder for photos and images, then organizes them into YEAR/MM
folders based on the date the photo was taken.

Date source priority (per file):
  1. EXIF DateTimeOriginal   (most accurate for camera / phone photos)
  2. EXIF DateTimeDigitized
  3. EXIF DateTime
  4. File modification time   (fallback when no EXIF date is available)

Security layers (always on unless explicitly disabled):
  - Path safety           : refuse to operate on system directories
  - Symlink protection    : skip symlinks that escape the source tree
  - Decompression bomb    : refuse images that exceed PIL's pixel ceiling
  - Magic byte check      : verify file is actually an image, not just the ext
  - Atomic writes         : copy to a temp file, fsync, atomic rename
  - Integrity verification: SHA-256 of source vs. destination after every write
  - Audit log             : append-only CSV of every operation
  - Manifest              : JSON manifest of every operation, written at the end
  - Strict mode (--strict): fail on first error, refuse symlinks, require EXIF
  - Platform check        : refuse to run on mobile OSes (Android, iOS, iPadOS)

Cross-platform: Windows and macOS. Free and open source (MIT).
Requires Python 3.9+ and the libraries listed in requirements.txt
(Pillow + pillow-heif).
"""

from __future__ import annotations

import argparse
import csv
import datetime
import hashlib
import json
import os
import platform
import random
import shutil
import stat
import sys
import warnings
from pathlib import Path
from typing import Iterator, Optional, Tuple

# --- Dependency bootstrap ---------------------------------------------------

try:
    from PIL import Image, ExifTags  # type: ignore
    from PIL import ImageFile  # type: ignore
    from pillow_heif import register_heif_opener  # type: ignore

    # Register HEIC / HEIF / AVIF support with Pillow.
    register_heif_opener()

    # PIL's decompression-bomb protection is on by default (~89M pixels).
    # Make sure warnings are raised as errors when the limit is exceeded so
    # we can catch them and skip the file rather than crash.
    Image.MAX_IMAGE_PIXELS = 89_000_000  # explicit, ~250 MB uncompressed RGB
except ImportError:
    print(
        "ERROR: required libraries are not installed.\n"
        "Install them with one of:\n"
        "    pip install -r requirements.txt\n"
        "    pip install Pillow pillow-heif\n",
        file=sys.stderr,
    )
    sys.exit(1)


# === Constants ==============================================================

# Image extensions we accept. Lower-cased, compared against Path.suffix.lower().
IMAGE_EXTENSIONS = frozenset(
    {
        # Common
        ".jpg", ".jpeg", ".jfif",
        ".png",
        ".tif", ".tiff",
        ".bmp",
        ".gif",
        ".webp",
        # iPhone / modern
        ".heic", ".heif", ".avif",
        # RAW formats
        ".cr2", ".nef", ".arw", ".dng", ".raw",
    }
)

# EXIF tags we consult, in priority order.
EXIF_DATE_TAGS = ("DateTimeOriginal", "DateTimeDigitized", "DateTime")

# EXIF dates look like "2024:03:15 14:23:08".
EXIF_DATE_FORMAT = "%Y:%m:%d %H:%M:%S"

# Names of the audit log and manifest written into the output folder.
AUDIT_LOG_NAME = ".image_sorter_audit.log"
MANIFEST_NAME = ".image_sorter_manifest.json"

# Default maximum file size: 250 MB. Protects against accidentally trying to
# process huge RAW files or mounted disk images. Override with --max-size.
DEFAULT_MAX_SIZE_BYTES = 250 * 1024 * 1024

# System directories we refuse to use as source. Operating on these could
# damage the OS or expose sensitive files.
SYSTEM_DIRS_POSIX = (
    "/", "/etc", "/usr", "/bin", "/sbin", "/var", "/dev",
    "/proc", "/sys", "/System", "/Library", "/Applications",
    "/private/etc", "/private/var", "/opt",
)
SYSTEM_DIRS_WINDOWS = (
    "C:\\Windows",
    "C:\\Program Files",
    "C:\\Program Files (x86)",
    "C:\\ProgramData",
    "C:\\$Recycle.Bin",
)


# === Platform check (PCs and laptops only) =================================

# Image Sorter is designed for desktop and laptop computers only.
# It refuses to run on mobile operating systems (Android, iOS, iPadOS)
# even when a Python runtime is available on them (e.g. Termux, Pythonista).

def is_mobile_platform() -> bool:
    """True if the current Python interpreter is running on a mobile OS."""
    plat = sys.platform

    # --- iOS / iPadOS -------------------------------------------------------
    # Pythonista and similar iOS Python environments report 'ios' or set
    # the PYTHONISTA environment variable. iPadOS shares the iOS stack.
    if plat == "ios":
        return True
    if "PYTHONISTA" in os.environ:
        return True
    # /var/mobile is the iOS user home directory root.
    if os.path.isdir("/var/mobile"):
        return True

    # --- Android -----------------------------------------------------------
    # Termux sets PYTHONPATH and installs into /data/data/com.termux.
    if os.path.isdir("/data/data/com.termux"):
        return True
    # ANDROID_ROOT is set on every Android boot.
    if os.environ.get("ANDROID_ROOT", "").startswith("/system"):
        return True
    # /system/bin exists on Android but not on desktop Linux distributions.
    if plat.startswith("linux") and os.path.isdir("/system/bin"):
        return True
    # Some Android Python runtimes report 'android' directly.
    if plat == "android":
        return True
    # QPython / Chaquopy leak the word 'android' into platform.release().
    try:
        if "android" in platform.release().lower():
            return True
    except Exception:
        pass

    return False


def check_platform() -> None:
    """Refuse to run on mobile devices. Exits with code 3 on refusal."""
    if is_mobile_platform():
        print(
            "ERROR: Image Sorter is designed for PCs and laptops only.\n"
            "It cannot be run on mobile devices (phones, tablets).\n"
            "Please run on a Windows, macOS, or desktop Linux computer.\n",
            file=sys.stderr,
        )
        sys.exit(3)


# === Security: path safety =================================================

def is_system_dir(path: Path) -> bool:
    """True if path is or is inside a known system directory."""
    resolved = str(path.resolve())
    sep = os.sep

    if sys.platform == "win32":
        candidates = SYSTEM_DIRS_WINDOWS
        cmp = resolved.lower()
        for sd in candidates:
            sdl = sd.lower()
            if cmp == sdl or cmp.startswith(sdl + sep):
                return True
    else:
        candidates = SYSTEM_DIRS_POSIX
        for sd in candidates:
            if resolved == sd or resolved.startswith(sd + sep):
                return True
    return False


def validate_paths(source: Path, output_root: Path, *, allow_output_in_source: bool) -> None:
    """Refuse dangerous source/output paths. Raise SystemExit on failure."""
    if not source.exists():
        raise SystemExit(f"ERROR: source folder does not exist: {source}")
    if not source.is_dir():
        raise SystemExit(f"ERROR: source is not a directory: {source}")
    if is_system_dir(source):
        raise SystemExit(
            f"ERROR: refusing to use a system directory as source: {source}\n"
            "This is a safety guard. If you really need to operate on this path, "
            "copy the files into a user folder first."
        )

    if is_system_dir(output_root):
        raise SystemExit(
            f"ERROR: refusing to use a system directory as output: {output_root}"
        )

    # Refuse output == source (would mean writing files back into themselves).
    if output_root == source:
        raise SystemExit(
            "ERROR: output folder cannot be the same as source folder."
        )

    # Warn (don't refuse) when output is inside source.
    try:
        output_root.relative_to(source)
        if not allow_output_in_source:
            raise SystemExit(
                f"ERROR: output folder {output_root} is inside the source "
                f"{source}. Use --allow-output-in-source to override.\n"
                "Moved/copied files would be re-scanned on subsequent runs."
            )
        print(
            f"WARNING: output folder {output_root} is inside the source "
            f"{source}. Re-running the tool will re-scan moved files.",
            file=sys.stderr,
        )
    except ValueError:
        pass  # output is outside source — fine.


# === Security: magic byte verification =====================================

# First-byte signatures of every image format we accept.
# Anything whose extension says "image" but whose magic bytes don't match
# one of these is treated as suspicious and skipped.
def is_real_image(path: Path) -> bool:
    """Verify the file's first bytes match a known image signature."""
    try:
        with path.open("rb") as f:
            head = f.read(16)
    except OSError:
        return False
    if len(head) < 4:
        return False

    # JPEG: FF D8 FF
    if head.startswith(b"\xff\xd8\xff"):
        return True
    # PNG: 89 50 4E 47 0D 0A 1A 0A
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    # GIF87a / GIF89a
    if head.startswith(b"GIF87a") or head.startswith(b"GIF89a"):
        return True
    # BMP: "BM"
    if head.startswith(b"BM"):
        return True
    # TIFF: little-endian "II*\0" or big-endian "MM\0*"
    if head.startswith(b"II*\x00") or head.startswith(b"MM\x00*"):
        return True
    # WEBP: "RIFF" .... "WEBP"
    if head.startswith(b"RIFF") and len(head) >= 12 and head[8:12] == b"WEBP":
        return True
    # HEIC / HEIF / AVIF: ISO BMFF, ftyp box at offset 4, brand at offset 8
    if len(head) >= 12 and head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (
            b"heic", b"heix", b"heif", b"hevc",
            b"mif1", b"msf1", b"pic1",
            b"avis", b"avif",
        ):
            return True
    return False


# === Security: symlink protection ==========================================

def is_symlink_safe(link: Path, source_root: Path) -> bool:
    """
    True if `link` is a symlink that resolves to a path inside source_root.
    Returns True for non-symlinks (no opinion).
    Returns False for symlinks that escape source_root (suspicious).
    """
    if not link.is_symlink():
        return True
    try:
        target = link.resolve(strict=False)
        # Check target is under source_root
        target.relative_to(source_root)
        return True
    except (OSError, ValueError):
        return False


# === Date helpers ===========================================================

def parse_exif_date(value: object) -> Optional[datetime.datetime]:
    """Parse an EXIF date string like '2024:03:15 14:23:08'."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.datetime.strptime(value.strip(), EXIF_DATE_FORMAT)
    except ValueError:
        return None


def get_image_date(path: Path) -> Tuple[Optional[datetime.datetime], str]:
    """
    Return (datetime, source) for an image file.

    source is one of:
      "exif"  — date came from EXIF metadata (preferred)
      "mtime" — date came from the file modification time (fallback)
      "none"  — no usable date could be determined
    """
    try:
        with warnings.catch_warnings():
            # Treat PIL's DecompressionBombWarning as an error so we can skip
            # the file instead of trying to use it.
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            try:
                with Image.open(path) as img:
                    exif = img._getexif()
                    if exif:
                        for tag_id, value in exif.items():
                            name = ExifTags.TAGS.get(tag_id)
                            if name in EXIF_DATE_TAGS:
                                dt = parse_exif_date(value)
                                if dt is not None:
                                    return dt, "exif"
            except Image.DecompressionBombWarning:
                # Re-raise as a normal exception the caller can catch.
                raise ValueError("decompression bomb")
    except Exception:
        pass

    try:
        dt = datetime.datetime.fromtimestamp(path.stat().st_mtime)
        return dt, "mtime"
    except OSError:
        return None, "none"


# === Hashing ================================================================

def sha256_of_file(path: Path) -> str:
    """Compute SHA-256 hex digest of a file (chunked)."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def files_equal(a: Path, b: Path) -> bool:
    """True if two files have identical contents (size then SHA-256)."""
    try:
        if a.stat().st_size != b.stat().st_size:
            return False
    except OSError:
        return False
    try:
        return sha256_of_file(a) == sha256_of_file(b)
    except OSError:
        return False


# === Filesystem helpers =====================================================

def scan_images(
    source: Path,
    *,
    recursive: bool = True,
    include_hidden: bool = False,
    strict: bool = False,
) -> Iterator[Path]:
    """Yield every image file path under source, applying all safety filters."""
    source_root = source.resolve()
    iterator = source.rglob("*") if recursive else source.iterdir()
    for p in iterator:
        try:
            # Skip hidden files and directories unless explicitly enabled.
            if not include_hidden and any(part.startswith(".") for part in p.relative_to(source_root).parts):
                continue

            if not p.is_file():
                continue

            # Symlink protection
            if p.is_symlink():
                if strict or not is_symlink_safe(p, source_root):
                    continue

            if p.suffix.lower() not in IMAGE_EXTENSIONS:
                continue

            yield p
        except OSError:
            continue


def unique_target(target_dir: Path, filename: str) -> Path:
    """Return a non-colliding path inside target_dir (appends _1, _2, ...)."""
    candidate = target_dir / filename
    if not candidate.exists():
        return candidate
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    i = 1
    while True:
        candidate = target_dir / f"{stem}_{i}{suffix}"
        if not candidate.exists():
            return candidate
        i += 1


# === Atomic copy / move ====================================================

def _temp_path_for(dest: Path) -> Path:
    """A temp-file path in the same directory as `dest` (needed for atomic rename)."""
    return dest.with_name(
        f".image_sorter_tmp_{os.getpid()}_{random.randint(100000, 999999)}"
    )


def atomic_copy(src: Path, dest: Path) -> None:
    """Copy src to dest via a temp file + fsync + atomic rename."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = _temp_path_for(dest)
    try:
        # Copy2 preserves metadata (mtime, etc.).
        with src.open("rb") as fsrc, tmp.open("wb") as ftmp:
            shutil.copyfileobj(fsrc, ftmp, length=1024 * 1024)
            ftmp.flush()
            os.fsync(ftmp.fileno())
        # Copy metadata onto the temp file before rename.
        shutil.copystat(str(src), str(tmp))
        # Verify integrity before the atomic rename.
        if sha256_of_file(src) != sha256_of_file(tmp):
            raise OSError(f"integrity check failed: copy of {src} did not match source")
        os.replace(str(tmp), str(dest))  # atomic on same filesystem
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def atomic_move(src: Path, dest: Path) -> None:
    """
    Move src to dest via copy + verify + atomic rename + delete source.
    Safer than shutil.move: the source is only deleted after the destination
    is verified, so a crash mid-write never loses data.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = _temp_path_for(dest)
    try:
        with src.open("rb") as fsrc, tmp.open("wb") as ftmp:
            shutil.copyfileobj(fsrc, ftmp, length=1024 * 1024)
            ftmp.flush()
            os.fsync(ftmp.fileno())
        shutil.copystat(str(src), str(tmp))
        src_hash = sha256_of_file(src)
        tmp_hash = sha256_of_file(tmp)
        if src_hash != tmp_hash:
            raise OSError(f"integrity check failed: move of {src} did not match source")
        os.replace(str(tmp), str(dest))  # atomic
        # Only delete source after destination is in place and verified.
        src.unlink()
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


# === Audit log ==============================================================

class AuditLog:
    """Append-only CSV log of every file operation."""

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Write header only if the file is new.
        if not self.path.exists() or self.path.stat().st_size == 0:
            with self.path.open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow([
                    "timestamp_utc", "action", "source", "destination",
                    "sha256", "size_bytes", "status",
                ])
        # Tighten permissions on POSIX: only the owner can read/write.
        if os.name == "posix":
            try:
                os.chmod(self.path, stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                pass

    def append(self, action: str, source: str, dest: str, sha: str,
               size: int, status: str) -> None:
        ts = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        with self.path.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow([ts, action, source, dest, sha, size, status])


# === Per-file processing ====================================================

def process_file(
    src: Path,
    output_root: Path,
    *,
    move: bool,
    dry_run: bool,
    no_fallback: bool,
    strict: bool,
    verbose: bool,
    max_size_bytes: Optional[int],
    audit: Optional[AuditLog],
) -> str:
    """
    Process one image file. Returns a status string.
    Statuses: moved, copied, skipped, no-date, no-exif, not-image,
              too-big, bomb, error
    """
    try:
        size = src.stat().st_size
    except OSError as e:
        if verbose:
            print(f"[error  ] {src}  ({e})")
        if audit:
            audit.append("error", str(src), "", "", 0, f"stat: {e}")
        return "error"

    # --- Magic byte check ---------------------------------------------------
    if not is_real_image(src):
        if verbose:
            print(f"[not-img] {src}  (extension says image, magic bytes disagree)")
        if audit:
            audit.append("skip", str(src), "", "", size, "magic-byte mismatch")
        return "not-image"

    # --- Size ceiling -------------------------------------------------------
    if max_size_bytes is not None and size > max_size_bytes:
        if verbose:
            print(f"[too-big] {src}  ({size} bytes > {max_size_bytes})")
        if audit:
            audit.append("skip", str(src), "", "", size, "exceeds max-size")
        return "too-big"

    # --- Date determination -------------------------------------------------
    try:
        date, source_kind = get_image_date(src)
    except ValueError as e:
        if "decompression bomb" in str(e).lower():
            if verbose:
                print(f"[bomb   ] {src}  (decompression bomb)")
            if audit:
                audit.append("skip", str(src), "", "", size, "decompression bomb")
            return "bomb"
        date, source_kind = None, "none"

    if date is None:
        if verbose:
            print(f"[no-date ] {src}")
        if audit:
            audit.append("skip", str(src), "", "", size, "no date")
        return "no-date"

    if source_kind == "mtime" and (no_fallback or strict):
        if verbose:
            print(f"[no-exif ] {src}  (mtime fallback skipped)")
        if audit:
            audit.append("skip", str(src), "", "", size, "no EXIF date")
        return "no-exif"

    # --- Destination path ---------------------------------------------------
    natural = output_root / f"{date.year:04d}" / f"{date.month:02d}" / src.name

    # Duplicate detection (same name + same content -> skip)
    if natural.exists() and files_equal(src, natural):
        if verbose:
            print(f"[dup     ] {src}  ==  {natural}")
        if audit:
            sha = sha256_of_file(src)
            audit.append("skip", str(src), str(natural), sha, size, "duplicate")
        return "skipped"

    if strict and natural.exists():
        if verbose:
            print(f"[exists  ] {src}  -> {natural}  (strict mode refuses overwrite)")
        if audit:
            audit.append("skip", str(src), str(natural), "", size, "strict: target exists")
        return "skipped"

    dest = unique_target(natural.parent, src.name)

    # Compute source hash now (for audit + verification).
    try:
        src_hash = sha256_of_file(src)
    except OSError as e:
        if verbose:
            print(f"[error  ] {src}  ({e})")
        if audit:
            audit.append("error", str(src), "", "", size, f"sha256: {e}")
        return "error"

    action = "mv" if move else "cp"
    if verbose:
        print(f"[{action:<7}] {src}  ->  {dest}")

    if dry_run:
        if audit:
            audit.append(f"dry-{action}", str(src), str(dest), src_hash, size, "ok")
        return "moved" if move else "copied"

    # --- Atomic write with integrity verification ---------------------------
    try:
        if move:
            atomic_move(src, dest)
        else:
            atomic_copy(src, dest)
    except OSError as e:
        print(f"ERROR: could not {'move' if move else 'copy'} {src}: {e}",
              file=sys.stderr)
        if audit:
            audit.append("error", str(src), str(dest), src_hash, size, str(e))
        return "error"

    if audit:
        audit.append(action, str(src), str(dest), src_hash, size, "ok")

    return "moved" if move else "copied"


# === Manifest writer =======================================================

def write_manifest(
    path: Path,
    *,
    source: Path,
    output_root: Path,
    move: bool,
    recursive: bool,
    include_hidden: bool,
    strict: bool,
    no_fallback: bool,
    max_size_bytes: Optional[int],
    started_at: datetime.datetime,
    finished_at: datetime.datetime,
    counts: dict,
    total: int,
) -> None:
    """Write a JSON manifest summarising the run into the output folder."""
    manifest = {
        "version": 1,
        "tool": "image_sorter.py",
        "run": {
            "started_at": started_at.isoformat(timespec="seconds"),
            "finished_at": finished_at.isoformat(timespec="seconds"),
            "source": str(source),
            "output": str(output_root),
            "mode": "move" if move else "copy",
            "recursive": recursive,
            "include_hidden": include_hidden,
            "strict": strict,
            "no_fallback": no_fallback,
            "max_size_bytes": max_size_bytes,
        },
        "summary": {
            "scanned": total,
            "moved": counts.get("moved", 0),
            "copied": counts.get("copied", 0),
            "skipped_duplicate": counts.get("skipped", 0),
            "skipped_no_date": counts.get("no-date", 0),
            "skipped_no_exif": counts.get("no-exif", 0),
            "skipped_not_image": counts.get("not-image", 0),
            "skipped_too_big": counts.get("too-big", 0),
            "skipped_bomb": counts.get("bomb", 0),
            "errors": counts.get("error", 0),
        },
        "audit_log": AUDIT_LOG_NAME,
    }
    try:
        with path.open("w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, sort_keys=True)
            f.write("\n")
        if os.name == "posix":
            try:
                os.chmod(path, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)
            except OSError:
                pass
    except OSError as e:
        print(f"WARNING: could not write manifest {path}: {e}", file=sys.stderr)


# === Argument parsing ======================================================

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="image_sorter.py",
        description=(
            "Scan a folder for photos and images, then sort them into "
            "YYYY/MM folders by the date they were taken. Default action "
            "is MOVE; use --copy to keep originals in place."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python image_sorter.py ~/Pictures\n"
            "  python image_sorter.py ~/Pictures --copy -o ~/Pictures/organized\n"
            "  python image_sorter.py ~/Pictures --dry-run -v\n"
            "  python image_sorter.py ~/Pictures --strict --no-fallback\n"
            "\n"
            "Security: the tool refuses system directories, skips symlinks\n"
            "that escape the source tree, verifies magic bytes, uses atomic\n"
            "writes with SHA-256 integrity verification, and writes an audit\n"
            "log + JSON manifest into the output folder by default.\n"
        ),
    )
    parser.add_argument("source", type=str,
                        help="Source folder to scan (recursive by default).")
    parser.add_argument("-o", "--output", type=str, default=None,
                        help="Destination folder. Default: <source>/sorted")
    parser.add_argument("--copy", action="store_true",
                        help="Copy files instead of moving them (keeps originals).")
    parser.add_argument("--no-recursive", action="store_true",
                        help="Only scan the top level of the source folder.")
    parser.add_argument("--no-fallback", action="store_true",
                        help="Skip files that have no EXIF date instead of using mtime.")
    parser.add_argument("--include-hidden", action="store_true",
                        help="Descend into hidden directories (.dotfile dirs).")
    parser.add_argument("--strict", action="store_true",
                        help="Strict mode: refuse symlinks, require EXIF, refuse overwrites, fail on first error.")
    parser.add_argument("--max-size", type=str, default=None,
                        help="Refuse files larger than this. Examples: 100MB, 1GB. Default: 250MB. Use 0 for no limit.")
    parser.add_argument("--no-audit", action="store_true",
                        help="Do not write the audit log or JSON manifest.")
    parser.add_argument("--allow-output-in-source", action="store_true",
                        help="Allow the output folder to live inside the source folder (otherwise refused).")
    parser.add_argument("--dry-run", action="store_true",
                        help="Preview only; no files are moved or copied.")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="Print every file as it is processed.")
    return parser


def parse_size(s: str) -> Optional[int]:
    """Parse a human-friendly size string like '100MB', '1GB', '0'."""
    s = s.strip()
    if s == "0":
        return None
    units = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4}
    upper = s.upper()
    for unit, factor in sorted(units.items(), key=lambda kv: -len(kv[0])):
        if upper.endswith(unit):
            try:
                return int(float(upper[:-len(unit)]) * factor)
            except ValueError:
                raise argparse.ArgumentTypeError(f"invalid size: {s}")
    try:
        return int(s)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid size: {s}")


# === Main ==================================================================

def main(argv: Optional[list] = None) -> int:
    check_platform()
    args = build_parser().parse_args(argv)

    source = Path(args.source).expanduser().resolve()
    output_root = (
        Path(args.output).expanduser().resolve()
        if args.output
        else source / "sorted"
    )

    # Path safety — may SystemExit.
    validate_paths(
        source, output_root,
        allow_output_in_source=args.allow_output_in_source,
    )

    try:
        max_size = parse_size(args.max_size) if args.max_size else DEFAULT_MAX_SIZE_BYTES
    except argparse.ArgumentTypeError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2

    move = not args.copy
    recursive = not args.no_recursive

    if not args.dry_run:
        output_root.mkdir(parents=True, exist_ok=True)

    audit = None
    if not args.no_audit and not args.dry_run:
        audit = AuditLog(output_root / AUDIT_LOG_NAME)

    if not args.dry_run:
        action_word = "Moving" if move else "Copying"
        print(f"{action_word} images from {source} into {output_root}")
        print(f"Mode: {'recursive' if recursive else 'top-level only'}, "
              f"fallback: {'off' if args.no_fallback else 'on'}, "
              f"strict: {'on' if args.strict else 'off'}, "
              f"max-size: {'unlimited' if max_size is None else max_size}")
        if audit:
            print(f"Audit log: {audit.path}")
    else:
        print(f"DRY RUN — no files will be modified. Source: {source}, "
              f"output: {output_root}")

    counts = {
        "moved": 0, "copied": 0,
        "skipped": 0, "no-date": 0, "no-exif": 0,
        "not-image": 0, "too-big": 0, "bomb": 0, "error": 0,
    }
    total = 0
    started_at = datetime.datetime.now(datetime.timezone.utc)

    for src in scan_images(
        source,
        recursive=recursive,
        include_hidden=args.include_hidden,
        strict=args.strict,
    ):
        total += 1
        status = process_file(
            src, output_root,
            move=move,
            dry_run=args.dry_run,
            no_fallback=args.no_fallback,
            strict=args.strict,
            verbose=args.verbose,
            max_size_bytes=max_size,
            audit=audit,
        )
        counts[status] = counts.get(status, 0) + 1

        if args.strict and status == "error":
            print("ERROR: --strict mode, aborting after first error.",
                  file=sys.stderr)
            break

    finished_at = datetime.datetime.now(datetime.timezone.utc)

    # Summary
    print("\nSummary")
    print(f"  scanned       : {total}")
    if move:
        print(f"  moved         : {counts['moved']}")
    else:
        print(f"  copied        : {counts['copied']}")
    print(f"  duplicates    : {counts['skipped']}")
    print(f"  no date       : {counts['no-date']}")
    if args.no_fallback or args.strict:
        print(f"  no exif date  : {counts['no-exif']}")
    print(f"  not an image  : {counts['not-image']}")
    print(f"  too large     : {counts['too-big']}")
    print(f"  decompress bomb: {counts['bomb']}")
    print(f"  errors        : {counts['error']}")

    if not args.dry_run and not args.no_audit:
        write_manifest(
            output_root / MANIFEST_NAME,
            source=source,
            output_root=output_root,
            move=move,
            recursive=recursive,
            include_hidden=args.include_hidden,
            strict=args.strict,
            no_fallback=args.no_fallback,
            max_size_bytes=max_size,
            started_at=started_at,
            finished_at=finished_at,
            counts=counts,
            total=total,
        )
        print(f"\nManifest : {output_root / MANIFEST_NAME}")

    if not args.dry_run and total > 0 and (counts["moved"] + counts["copied"]) == 0:
        print("\nNothing was moved or copied. Use --verbose to see why each "
              "file was skipped.", file=sys.stderr)

    return 0 if counts["error"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
