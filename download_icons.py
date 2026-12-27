# -*- coding: utf-8 -*-
"""
Google Drive icon pack downloader for ARES Item Giver (stdlib-only).

Downloads `ares-itemgiver-icons.zip` from a Google Drive file ID or direct URL
(handling Google Drive's large-file virus-scan confirmation form/token), then
safely extracts PNG icon files into `./icons_real/` so `item_giver.py` picks
them up automatically.
"""

from __future__ import annotations

import argparse
import html
import http.cookiejar
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import List, Optional, Tuple

TOOL_DIR = Path(__file__).resolve().parent
DEFAULT_OUT_DIR = TOOL_DIR / "icons_real"

# Set this after uploading `ares-itemgiver-icons.zip` to Google Drive
# (Share -> Anyone with the link -> Viewer), or pass --file-id / --url.
DEFAULT_FILE_ID = "1yOXfY-9Gut7udJ6IE7gmUUn6y_STofWI"

_USER_AGENT = "Mozilla/5.0 (compatible; ARES-ItemGiver-IconDownloader/1.0)"
_CHUNK_SIZE = 1024 * 256


def _extract_drive_file_id(value: str) -> Optional[str]:
    """Extract a Google Drive file ID from a bare ID or share URL."""
    s = (value or "").strip()
    if not s:
        return None
    if re.fullmatch(r"[A-Za-z0-9_\-]{20,}", s):
        return s
    m = re.search(r"/file/d/([A-Za-z0-9_\-]{20,})", s)
    if m:
        return m.group(1)
    parsed = urllib.parse.urlsplit(s)
    if "drive.google.com" in (parsed.netloc or "").lower():
        qs = urllib.parse.parse_qs(parsed.query)
        if qs.get("id"):
            cand = qs["id"][0].strip()
            if re.fullmatch(r"[A-Za-z0-9_\-]{20,}", cand):
                return cand
    return None


def _parse_gdrive_confirm_url(body_html: str, file_id: str) -> Optional[str]:
    """Extract the confirmed download URL from Google Drive's warning HTML."""
    # Newer Drive warning page uses <form id="download-form" action="https://drive.usercontent.google.com/download">
    form_match = re.search(r'<form[^>]+action="([^"]+)"[^>]*>(.*?)</form>', body_html, re.IGNORECASE | re.DOTALL)
    if form_match:
        action = html.unescape(form_match.group(1))
        inner = form_match.group(2)
        params: dict[str, str] = {}
        for inp in re.finditer(r'<input[^>]+>', inner, re.IGNORECASE):
            tag = inp.group(0)
            name_m = re.search(r'name="([^"]+)"', tag, re.IGNORECASE)
            val_m = re.search(r'value="([^"]*)"', tag, re.IGNORECASE)
            if name_m:
                params[html.unescape(name_m.group(1))] = html.unescape(val_m.group(1)) if val_m else ""
        if params:
            sep = "&" if "?" in action else "?"
            return f"{action}{sep}{urllib.parse.urlencode(params)}"

    # Legacy confirm token inside href or query
    m_href = re.search(r'href="(/uc\?export=download[^"]+)"', body_html, re.IGNORECASE)
    if m_href:
        return "https://drive.google.com" + html.unescape(m_href.group(1))

    m_tok = re.search(r'confirm=([0-9A-Za-z_\-]+)', body_html)
    if m_tok:
        tok = m_tok.group(1)
        return f"https://drive.google.com/uc?export=download&confirm={urllib.parse.quote(tok)}&id={urllib.parse.quote(file_id)}"

    return None


def _stream_to_file(resp, dst: Path) -> Tuple[int, str]:
    """Stream an HTTP response to `dst`, printing compact progress."""
    ctype = (resp.headers.get("Content-Type") or "").lower()
    total_raw = resp.headers.get("Content-Length")
    total = int(total_raw) if (total_raw and total_raw.isdigit()) else 0
    written = 0
    last_pct = -10
    with dst.open("wb") as fh:
        while True:
            chunk = resp.read(_CHUNK_SIZE)
            if not chunk:
                break
            fh.write(chunk)
            written += len(chunk)
            if total > 0:
                pct = int(written * 100 / total)
                if pct >= last_pct + 20 or written == total:
                    last_pct = pct
                    print(f"  downloading: {pct}% ({written / (1024 * 1024):.1f} / {total / (1024 * 1024):.1f} MB)", flush=True)
    if total == 0 and written > 0:
        print(f"  downloaded: {written / (1024 * 1024):.1f} MB", flush=True)
    return written, ctype


def download_from_url(url: str, dst: Path, file_id: Optional[str] = None, timeout: float = 60.0) -> None:
    """Download a zip archive from Google Drive or any direct HTTP(S) URL."""
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    opener.addheaders = [("User-Agent", _USER_AGENT)]

    target_url = url
    if file_id:
        target_url = f"https://drive.google.com/uc?export=download&id={urllib.parse.quote(file_id)}"

    print(f"Fetching: {target_url}", flush=True)
    with opener.open(target_url, timeout=timeout) as resp:
        written, ctype = _stream_to_file(resp, dst)

    # Check whether Google Drive returned an HTML virus-scan warning page instead of the zip
    is_zip = zipfile.is_zipfile(dst)
    if not is_zip and file_id and ("html" in ctype or written < 512 * 1024):
        body = dst.read_text(encoding="utf-8", errors="replace")
        confirm_url = _parse_gdrive_confirm_url(body, file_id)
        if not confirm_url:
            for c in jar:
                if c.name.startswith("download_warning"):
                    confirm_url = (
                        f"https://drive.google.com/uc?export=download"
                        f"&confirm={urllib.parse.quote(c.value)}&id={urllib.parse.quote(file_id)}"
                    )
                    break
        if confirm_url:
            print("Google Drive confirmation page detected; retrying confirmed download...", flush=True)
            with opener.open(confirm_url, timeout=timeout) as resp:
                _stream_to_file(resp, dst)
        else:
            raise RuntimeError(
                "Google Drive returned an HTML page instead of a zip archive. "
                "Verify the file is shared as 'Anyone with the link' and has not hit its quota."
            )

    if not zipfile.is_zipfile(dst):
        raise RuntimeError(
            "Downloaded file is not a valid ZIP archive. "
            "Check the URL/file ID or download the archive manually and pass --zip <path>."
        )


def _safe_target_name(member_name: str) -> Optional[str]:
    """Validate zip member path and return a safe flat PNG filename (zip-slip protection)."""
    norm = member_name.replace("\\", "/")
    if norm.endswith("/") or norm.startswith("/") or "\x00" in norm:
        return None
    parts = [p for p in norm.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        return None
    if ":" in norm:
        return None
    filename = parts[-1]
    if not filename.lower().endswith(".png"):
        return None
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+\.png", filename, re.IGNORECASE):
        return None
    return filename


def extract_icons_zip(zip_path: Path, out_dir: Path, overwrite: bool = False) -> Tuple[int, int, int]:
    """Safely extract PNG icon files from `zip_path` flat into `out_dir`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    out_root = out_dir.resolve()
    extracted = 0
    skipped = 0
    ignored = 0

    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        total = len(infos)
        for idx, info in enumerate(infos, start=1):
            fname = _safe_target_name(info.filename)
            if fname is None:
                ignored += 1
                continue
            dst = (out_root / fname).resolve()
            if dst.parent != out_root:
                ignored += 1
                continue
            if not overwrite and dst.is_file() and dst.stat().st_size > 0:
                skipped += 1
                continue
            with zf.open(info, "r") as src, dst.open("wb") as out_fh:
                while True:
                    buf = src.read(_CHUNK_SIZE)
                    if not buf:
                        break
                    out_fh.write(buf)
            extracted += 1
            if idx % 200 == 0 or idx == total:
                print(f"  extracting: {idx}/{total} (extracted={extracted}, skipped={skipped})", flush=True)

    return extracted, skipped, ignored


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="download_icons.py",
        description=(
            "Download and safely extract the ARES Item Giver PNG icon pack "
            "into ./icons_real/ (stdlib-only, zero third-party packages)."
        ),
    )
    p.add_argument(
        "--file-id",
        default=DEFAULT_FILE_ID or None,
        help="Google Drive file ID (or share URL) for ares-itemgiver-icons.zip.",
    )
    p.add_argument(
        "--url",
        default=None,
        help="Direct HTTP(S) URL to ares-itemgiver-icons.zip (alternative to --file-id).",
    )
    p.add_argument(
        "--zip",
        dest="zip_path",
        default=None,
        help="Extract from an already-downloaded local zip archive instead of downloading.",
    )
    p.add_argument(
        "--out",
        default=str(DEFAULT_OUT_DIR),
        help="Destination folder for PNG icons (default: ./icons_real).",
    )
    p.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing PNG files in --out.",
    )
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    out_dir = Path(args.out).expanduser().resolve()

    if args.zip_path:
        zip_file = Path(args.zip_path).expanduser().resolve()
        if not zip_file.is_file():
            print(f"[ERROR] Local zip not found: {zip_file}", file=sys.stderr)
            return 2
        if not zipfile.is_zipfile(zip_file):
            print(f"[ERROR] Not a valid zip archive: {zip_file}", file=sys.stderr)
            return 2
        print(f"Extracting local archive: {zip_file} -> {out_dir}", flush=True)
        extracted, skipped, ignored = extract_icons_zip(zip_file, out_dir, overwrite=args.overwrite)
        print(f"Done: extracted={extracted}, skipped={skipped}, ignored={ignored} -> {out_dir}")
        return 0

    file_id = _extract_drive_file_id(args.file_id or "") or _extract_drive_file_id(args.url or "")
    url = (args.url or "").strip()

    if not file_id and not url:
        print(
            "[ERROR] No Google Drive file ID or download URL configured yet.\n"
            "  Pass one of:\n"
            "    python download_icons.py --file-id <GOOGLE_DRIVE_FILE_ID>\n"
            "    python download_icons.py --url <DIRECT_ZIP_URL>\n"
            "    python download_icons.py --zip path/to/ares-itemgiver-icons.zip",
            file=sys.stderr,
        )
        return 2

    with tempfile.TemporaryDirectory(prefix="ares_icons_") as tmp_dir:
        tmp_zip = Path(tmp_dir) / "ares-itemgiver-icons.zip"
        try:
            download_from_url(url or "", tmp_zip, file_id=file_id)
        except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as exc:
            print(f"[ERROR] Download failed: {exc}", file=sys.stderr)
            return 1
        print(f"Extracting to: {out_dir}", flush=True)
        extracted, skipped, ignored = extract_icons_zip(tmp_zip, out_dir, overwrite=args.overwrite)

    print(f"Done: extracted={extracted}, skipped={skipped}, ignored={ignored} -> {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
