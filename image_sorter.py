#!/usr/bin/env python3
"""
Image Sorter
============
Scans a folder for photos and images, then organizes them into YEAR/MM
folders based on the date the photo was taken.

Date source priority (per file):
  1. EXIF DateTimeOriginal   (most accurate for camera / phone photos)
  2. EXIF DateTimeDigitized
  3. EXIF DateTime
  4. File modification time   (fallback when no EXIF date is available)

Cross-platform: Windows and macOS. Free and open source (MIT).
Requires Python 3.9+ and the libraries listed in requirements.txt
(Pillow + pillow-heif).
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import shutil
import sys
from pathlib import Path
from typing import Iterator, Optional, Tuple

# --- Dependency bootstrap ---------------------------------------------------

try:
    from PIL import Image, ExifTags  # type: ignore
    from pillow_heif import register_heif_opener  # type: ignore

    # Register HEIC / HEIF / AVIF support with Pillow.
    register_heif_opener()
except ImportError:
    print(
        "ERROR: required libraries are not installed.\n"
        "Install them with one of:\n"
        "    pip install -r requirements.txt\n"
        "    pip install Pillow pillow-heif\n",
        file=sys.stderr,
    )
    sys.exit(1)


# --- Constants --------------------------------------------------------------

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


# --- Date helpers -----------------------------------------------------------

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
        with Image.open(path) as img:
            exif = img._getexif()
            if exif:
                for tag_id, value in exif.items():
                    name = ExifTags.TAGS.get(tag_id)
                    if name in EXIF_DATE_TAGS:
                        dt = parse_exif_date(value)
                        if dt is not None:
                            return dt, "exif"
    except Exception:
        # Corrupt image, unsupported format, permission error, etc.
        # Fall through to the mtime fallback below.
        pass

    try:
        dt = datetime.datetime.fromtimestamp(path.stat().st_mtime)
        return dt, "mtime"
    except OSError:
        return None, "none"


# --- Filesystem helpers -----------------------------------------------------

def scan_images(source: Path, recursive: bool = True) -> Iterator[Path]:
    """Yield every image file path under source."""
    iterator = source.rglob("*") if recursive else source.iterdir()
    for p in iterator:
        try:
            if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS:
                yield p
        except OSError:
            continue


def unique_target(target_dir: Path, filename: str) -> Path:
    """
    Return a path inside target_dir that does not collide with an existing file.
    If <filename> is taken, append _1, _2, ... before the extension.
    """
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


def files_equal(a: Path, b: Path) -> bool:
    """True if two files have identical contents (size check then MD5)."""
    try:
        if a.stat().st_size != b.stat().st_size:
            return False
    except OSError:
        return False

    ha = hashlib.md5()
    hb = hashlib.md5()
    try:
        with a.open("rb") as fa, b.open("rb") as fb:
            while True:
                chunk_a = fa.read(1024 * 1024)
                chunk_b = fb.read(1024 * 1024)
                if not chunk_a and not chunk_b:
                    # Both files ended at the same offset → identical.
                    return True
                ha.update(chunk_a)
                hb.update(chunk_b)
                if ha.hexdigest() != hb.hexdigest():
                    return False
    except OSError:
        return False


# --- Per-file processing ----------------------------------------------------

def process_file(
    src: Path,
    output_root: Path,
    *,
    move: bool,
    dry_run: bool,
    no_fallback: bool,
    verbose: bool,
) -> str:
    """
    Process one image file.
    Returns a status string from:
      "moved", "copied", "skipped", "no-date", "no-exif", "error"
    """
    date, source = get_image_date(src)

    if date is None:
        if verbose:
            print(f"[no-date ] {src}")
        return "no-date"

    if source == "mtime" and no_fallback:
        if verbose:
            print(f"[no-exif ] {src}  (mtime fallback skipped)")
        return "no-exif"

    # Natural destination: output_root/YYYY/MM/<filename>.
    natural = output_root / f"{date.year:04d}" / f"{date.month:02d}" / src.name

    # If a file with the same name already exists at the natural destination
    # AND its contents match, this is a true duplicate — skip it.
    if natural.exists() and files_equal(src, natural):
        if verbose:
            print(f"[dup     ] {src}  ==  {natural}")
        return "skipped"

    # Otherwise pick a collision-safe destination (may append _1, _2, ...).
    dest = unique_target(natural.parent, src.name)

    action = "mv" if move else "cp"
    if verbose:
        print(f"[{action:<7}] {src}  ->  {dest}")

    if dry_run:
        return "moved" if move else "copied"

    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if move:
            shutil.move(str(src), str(dest))
        else:
            shutil.copy2(str(src), str(dest))
    except OSError as e:
        print(
            f"ERROR: could not {'move' if move else 'copy'} {src}: {e}",
            file=sys.stderr,
        )
        return "error"

    return "moved" if move else "copied"


# --- Argument parsing -------------------------------------------------------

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
        ),
    )
    parser.add_argument(
        "source",
        type=str,
        help="Source folder to scan (recursive by default).",
    )
    parser.add_argument(
        "-o", "--output",
        type=str,
        default=None,
        help="Destination folder. Default: <source>/sorted",
    )
    parser.add_argument(
        "--copy",
        action="store_true",
        help="Copy files instead of moving them (keeps originals).",
    )
    parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Only scan the top level of the source folder.",
    )
    parser.add_argument(
        "--no-fallback",
        action="store_true",
        help=(
            "Skip files that have no EXIF date instead of using the "
            "file modification time as a fallback."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview what would happen; do not move or copy anything.",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Print every file as it is processed.",
    )
    return parser


# --- Main -------------------------------------------------------------------

def main(argv: Optional[list] = None) -> int:
    args = build_parser().parse_args(argv)

    source = Path(args.source).expanduser().resolve()
    if not source.exists() or not source.is_dir():
        print(f"ERROR: source folder does not exist or is not a directory: {source}",
              file=sys.stderr)
        return 2

    output_root = (
        Path(args.output).expanduser().resolve()
        if args.output
        else source / "sorted"
    )

    # Warn if output is inside source: future runs would re-scan moved files.
    try:
        output_root.relative_to(source)
        print(
            f"WARNING: output folder {output_root} is inside the source "
            f"{source}. Moved/copied files will be re-scanned on the next run.",
            file=sys.stderr,
        )
    except ValueError:
        pass  # output is outside source — fine.

    move = not args.copy
    recursive = not args.no_recursive

    if not args.dry_run:
        action_word = "Moving" if move else "Copying"
        print(f"{action_word} images from {source} into {output_root}")
        print(f"Mode: {'recursive' if recursive else 'top-level only'}, "
              f"fallback: {'off' if args.no_fallback else 'on'}")
    else:
        print(f"DRY RUN — no files will be modified. Source: {source}, "
              f"output: {output_root}")

    counts = {
        "moved": 0, "copied": 0,
        "skipped": 0, "no-date": 0, "no-exif": 0, "error": 0,
    }
    total = 0

    for src in scan_images(source, recursive=recursive):
        total += 1
        status = process_file(
            src, output_root,
            move=move,
            dry_run=args.dry_run,
            no_fallback=args.no_fallback,
            verbose=args.verbose,
        )
        counts[status] = counts.get(status, 0) + 1

    # Summary
    print("\nSummary")
    print(f"  scanned       : {total}")
    if move:
        print(f"  moved         : {counts['moved']}")
    else:
        print(f"  copied        : {counts['copied']}")
    print(f"  duplicates    : {counts['skipped']}")
    print(f"  no date       : {counts['no-date']}")
    if args.no_fallback:
        print(f"  no exif date  : {counts['no-exif']}")
    print(f"  errors        : {counts['error']}")

    if not args.dry_run and total > 0 and (counts["moved"] + counts["copied"]) == 0:
        print("\nNothing was moved or copied. Use --verbose to see why each "
              "file was skipped.", file=sys.stderr)

    return 0 if counts["error"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
