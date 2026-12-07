# Security Policy

This document describes the security model of Image Sorter, the layers
that protect the program from malicious inputs and accidents, how to
report a vulnerability, and what is intentionally **out of scope**.

## Supported versions

Only the latest release on the `main` branch receives security fixes.

## Threat model

Image Sorter is a single-user, local, command-line tool. It has no
network surface, no authentication, no privilege escalation, and no
remote input. The realistic threats are therefore:

1. **A malicious or malformed image file** that crashes the parser or
   attempts to exhaust memory (decompression bomb).
2. **A maliciously crafted filename or symlink** that escapes the source
   directory and causes the tool to read or overwrite files it should
   not.
3. **An accidental run against the wrong folder** (e.g. `C:\Windows` or
   `/System`) that damages the operating system.
4. **A crash mid-write** that leaves a half-written destination file
   that the user mistakes for a complete one.
5. **A copy that silently differs from the source** (disk error, full
   disk, FS bug) and is then used as if it were the original.

The security layers below address each of these. Threats that are
**out of scope** are listed at the bottom.

## Security layers

### 1. Path safety

The tool refuses to operate on a list of system directories:

- **POSIX:** `/`, `/etc`, `/usr`, `/bin`, `/sbin`, `/var`, `/dev`,
  `/proc`, `/sys`, `/System`, `/Library`, `/Applications`,
  `/private/etc`, `/private/var`, `/opt`
- **Windows:** `C:\Windows`, `C:\Program Files`,
  `C:\Program Files (x86)`, `C:\ProgramData`, `C:\$Recycle.Bin`

Both source and output paths are checked. The check is performed on the
**resolved** absolute path (after `..` and symlinks are expanded), so
attacks like `~/Pictures/../../../etc` are caught.

If the output folder would be the same as the source folder, the run is
aborted. If the output folder is *inside* the source folder, the tool
requires the explicit `--allow-output-in-source` flag and emits a
warning.

### 2. Symlink protection

During scanning, every file is checked with `Path.is_symlink()`. If it
is a symlink, the resolved target must lie **inside the source tree**;
otherwise the file is skipped.

In `--strict` mode, all symlinks are skipped regardless of target.

### 3. Decompression bomb protection

Pillow ships with a guard against decompression bombs:
`Image.MAX_IMAGE_PIXELS`, defaulting to roughly 89 million pixels
(~250 MB of uncompressed RGB). The tool sets this explicitly and treats
the corresponding warning as an error so the offending file is skipped
instead of loaded.

Files that trigger the guard are reported with the `[bomb]` status and
counted separately in the summary.

### 4. Magic byte verification

A file's extension is not trusted. Before any EXIF parsing or copying,
the tool reads the first 16 bytes and checks them against known image
signatures:

- JPEG (`FF D8 FF`)
- PNG (`89 50 4E 47 0D 0A 1A 0A`)
- GIF (`GIF87a` / `GIF89a`)
- BMP (`BM`)
- TIFF (`II*\0` little-endian or `MM\0*` big-endian)
- WEBP (`RIFF....WEBP`)
- HEIC / HEIF / AVIF (ISO BMFF `ftyp` box with brand `heic`, `heix`,
  `heif`, `hevc`, `mif1`, `msf1`, `pic1`, `avis`, or `avif`)

If the extension says image but the magic bytes do not match, the file
is reported as `[not-img]` and skipped. This prevents the tool from
copying arbitrary non-image files that have been renamed to look like
images.

### 5. Atomic writes

Files are never written directly to their final destination. Instead:

1. A temp file is created in the **same directory** as the destination
   (so `os.replace` is atomic on the same filesystem).
2. The file is copied in 1 MB chunks.
3. `fflush` + `os.fsync` are called so the bytes hit disk.
4. File metadata is copied onto the temp file (`shutil.copystat`).
5. The temp file is atomically renamed onto the destination via
   `os.replace`.

If any step fails, the temp file is deleted and the destination is
untouched. A crash mid-write therefore never leaves a partial
destination.

### 6. Integrity verification (SHA-256)

After the temp file is written and before it is renamed onto the
destination, the tool computes the SHA-256 of both the source and the
temp file. If the hashes do not match (disk error, full disk, FS bug),
the operation is aborted and the temp file is deleted.

For **moves**, the source is only deleted *after* the destination has
been verified. A move that fails integrity verification leaves the
source intact.

### 7. Audit log

Unless `--no-audit` is passed, every operation is appended to an
append-only CSV at `<output>/.image_sorter_audit.log`. The log contains:

| Column | Description |
| --- | --- |
| `timestamp_utc` | ISO 8601 timestamp of the operation |
| `action` | `move`, `copy`, `skip`, `error`, or `dry-mv` / `dry-cp` |
| `source` | Absolute path of the source file |
| `destination` | Absolute path of the destination, or empty |
| `sha256` | SHA-256 of the source (for verification) |
| `size_bytes` | Size of the source file |
| `status` | Free-text status (`ok`, `duplicate`, `magic-byte mismatch`, …) |

On POSIX systems the audit log is created with mode `0600` (only the
owner can read or write it).

### 8. JSON manifest

At the end of every (non-dry-run) run, the tool writes a manifest to
`<output>/.image_sorter_manifest.json`. It contains:

- Run metadata (start, finish, source, output, mode, all flags)
- A summary of counts (moved, copied, skipped, errors, …)
- A pointer to the audit log

The manifest is intended for forensics and as a basis for a future
`--undo` flag.

### 9. Strict mode (`--strict`)

Strict mode is the paranoid preset. It enables:

- Refuse all symlinks (not just ones that escape source).
- Require an EXIF date (do not fall back to file modification time).
- Refuse to overwrite any existing destination file.
- Abort the run on the first error.

Strict mode is appropriate when sorting a library whose provenance you
do not fully trust.

### 10. Hidden directory skipping

By default the tool does not descend into directories whose name starts
with `.` (e.g. `.git`, `.Trash`, `~/.config`). This avoids accidentally
copying files out of version control or OS dotfiles. Use
`--include-hidden` to override.

### 11. Size ceiling

By default the tool refuses files larger than 250 MB. This protects
against accidentally processing huge RAW files, disk images that have
been renamed, or mounted virtual disks. Override with `--max-size`,
e.g. `--max-size 1GB` or `--max-size 0` for no limit.

### 12. Per-file error isolation

One bad file never stops the run. Every error is logged and the tool
moves on to the next file, except in `--strict` mode where the first
error aborts.

## Reporting a vulnerability

If you find a security issue, **do not open a public GitHub issue**.
Instead, contact the maintainer privately through GitHub's security
advisory feature:

1. Go to <https://github.com/tech1tim/Image-image-sorter/security/advisories/new>
2. Fill in the details: what the issue is, how to reproduce it, and the
   impact.
3. Submit. The maintainer will respond within 7 days.

Please include:

- A minimal reproducer (a sample file, a command, an expected vs. actual
  outcome).
- The operating system and Python version you tested on.
- Whether you have a proposed fix.

## Out of scope

The following are not considered security issues for this tool:

- An attacker who already has write access to your source folder can
  still damage your files in any number of ways. The tool does not
  protect against a privileged local attacker.
- The tool does not encrypt files at rest. Use full-disk encryption
  (FileVault, BitLocker) if you need that.
- The tool does not verify the EXIF date is "real" (a forged EXIF date
  will be honoured). This is by design — the tool's job is to organise,
  not to authenticate.
- The audit log and manifest are not signed. An attacker with write
  access to the output folder could tamper with them. If you need
  tamper-evidence, store them on write-once media or in a separate
  audit system.
