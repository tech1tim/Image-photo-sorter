# Image Sorter

A simple, free, cross-platform (**Windows** and **macOS**) command-line tool
that scans a folder for photos and images, then sorts them into `YYYY/MM`
folders based on the date they were taken.

- Free and open source (MIT)
- Python 3.9+
- Works on Windows and macOS
- Reads EXIF date (`DateTimeOriginal` / `DateTimeDigitized` / `DateTime`)
- Falls back to file modification time when no EXIF date is available
- Supports JPG, PNG, TIFF, BMP, GIF, WEBP, **HEIC / HEIF (iPhone)**, AVIF,
  and common RAW formats (CR2, NEF, ARW, DNG)
- Default action: **move** (use `--copy` for a non-destructive run)
- Handles filename collisions and skips duplicate files
- Per-file error handling — one bad file never stops the whole run

## Install

```bash
pip install -r requirements.txt
```

Requires two free libraries: [Pillow](https://python-pillow.org/) and
[pillow-heif](https://github.com/carsales/pillow-heif) (both MIT / BSD-style
licensed).

## Usage

```bash
python image_sorter.py <source_dir> [options]
```

### Examples

```bash
# Move all images from ~/Pictures into ~/Pictures/sorted, organized as 2024/03/
python image_sorter.py ~/Pictures

# Copy instead of move, into a specific output folder
python image_sorter.py ~/Pictures --copy -o ~/Pictures/organized

# Preview what would happen — no files are modified
python image_sorter.py ~/Pictures --dry-run -v

# Only move photos that have a real EXIF date (skip screenshots, etc.)
python image_sorter.py ~/Pictures --no-fallback
```

## Options

| Option            | Description                                                              |
| ----------------- | ------------------------------------------------------------------------ |
| `source`          | Source folder to scan (recursive by default).                            |
| `-o, --output DIR`| Destination folder. Default: `<source>/sorted`.                          |
| `--copy`          | Copy files instead of moving them (keeps originals in place).            |
| `--no-recursive`  | Only scan the top level of the source folder.                            |
| `--no-fallback`   | Skip files that have no EXIF date instead of using the file mtime.       |
| `--dry-run`       | Preview only; no files are moved or copied.                              |
| `-v, --verbose`   | Print every file as it is processed.                                     |
| `-h, --help`      | Show the help message and exit.                                          |

## How dates are chosen

For each image the tool reads EXIF metadata and uses, in order:

1. `DateTimeOriginal`   — the moment the photo was taken
2. `DateTimeDigitized`  — when the photo was digitized
3. `DateTime`           — last modified in the camera

If none of these are present (e.g. for a PNG screenshot or a downloaded
image with its EXIF stripped), it falls back to the file's modification
time on disk. Use `--no-fallback` to skip such files instead.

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
```

## Duplicate handling

- If a file with the same name already exists in the destination **and the
  contents match**, the source file is skipped (counted as `duplicates`).
- If a file with the same name already exists but the **contents differ**,
  a `_1`, `_2`, ... suffix is added to the incoming file's name.

## Notes

- The default action is **MOVE**. If you want to keep originals in place,
  use `--copy`.
- For the first run on a large library, it is a good idea to use
  `--dry-run` first, then `--copy`, and only switch to `--move` once you
  are happy with the result.
- HEIC / HEIF support requires `pillow-heif`. The script auto-registers
  the plugin on import; nothing else needs to be configured.
- The script never deletes files that it cannot parse — it logs an error
  and continues with the next file.

## License

MIT. See [LICENSE](LICENSE).
