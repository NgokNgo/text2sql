"""Tai va giai nen Spider 1.0 (ban phat hanh chinh thuc) cho Kaggle/Linux/Windows.

Chi dung thu vien chuan (stdlib). Script se:
  1. Tai file zip chinh thuc (hoac dung cache/local zip).
  2. Kiem tra size + sha256 truoc khi giai nen.
  3. Trich xuat dung 10 file data vao <root>/data va 206 database
     vao <root>/database/spider/<db_id>/<db_id>.sqlite.
  4. Kiem tra lai so luong file sau khi giai nen.

Vi du:
  python scripts/download_spider.py
  python scripts/download_spider.py --root /kaggle/working/text2sql
  python scripts/download_spider.py --root /kaggle/working/text2sql --url https://drive.google.com/file/d/<ID>/view
  python scripts/download_spider.py --url dist/spider_data.zip
  python scripts/download_spider.py --archive /path/to/spider_data.zip --force
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from html.parser import HTMLParser
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DRIVE_URL = "https://drive.google.com/file/d/1403EGqzIDoHMdQF4c9Bkyl7dZLZ5Wt6J/view"
OFFICIAL_SIZE = 205800266
OFFICIAL_SHA256 = "00636695dabed6b5f4b8328a16b13e069a2f16591d5efcce57660669c85b121b"

EXPECTED_DATA_FILES = (
    "dev.json",
    "dev_gold.sql",
    "test.json",
    "test_tables.json",
    "train_others.json",
    "train_spider.json",
    "train_gold.sql",
    "test_gold.sql",
    "tables.json",
    "README.txt",
)
EXPECTED_DB_COUNT = 206
DATA_MEMBER_PREFIX = "spider_data/"
DB_MEMBER_RE = re.compile(r"^spider_data/test_database/([A-Za-z0-9_.-]+)/\1\.sqlite$")
USER_AGENT = "Mozilla/5.0 (compatible; text2sql-spider-downloader/1.0)"


class _ConfirmFormParser(HTMLParser):
    """Parse form xac nhan tai file cua Google Drive (gdown-style)."""

    def __init__(self) -> None:
        super().__init__()
        self.action: str | None = None
        self.inputs: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs) -> None:
        values = {str(k).lower(): (v or "") for k, v in attrs}
        tag = tag.lower()
        if tag == "form" and self.action is None and values.get("action"):
            self.action = values["action"]
        elif tag == "input":
            name = values.get("name")
            if name:
                self.inputs[name] = values.get("value", "")


def to_download_url(url: str) -> str:
    """Doi link chia se Google Drive thanh endpoint tai truc tiep; giu nguyen URL khac."""
    raw = url.strip()
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https"):
        return raw
    host = parsed.netloc.lower()
    if host not in ("drive.google.com", "docs.google.com"):
        return raw
    query = urllib.parse.parse_qs(parsed.query)
    match = re.search(r"/(?:file/)?d/([A-Za-z0-9_-]+)", parsed.path)
    file_id = match.group(1) if match else (query.get("id") or [None])[0]
    if not file_id:
        return raw
    params = {"id": file_id, "export": "download", "confirm": "t"}
    if query.get("resourcekey"):
        params["resourcekey"] = query["resourcekey"][0]
    return "https://drive.usercontent.google.com/download?" + urllib.parse.urlencode(params)


def _open_download(url: str, headers: dict[str, str], timeout: float):
    """Mo ket noi download, tu xu ly trang HTML confirm cua Google Drive."""
    current = url
    for _ in range(5):
        request = urllib.request.Request(current, headers=headers)
        response = urllib.request.urlopen(request, timeout=timeout)
        content_type = (response.headers.get_content_type() or "").lower()
        if content_type != "text/html":
            return response, current

        body = response.read()
        final_url = response.geturl()
        response.close()
        parser = _ConfirmFormParser()
        parser.feed(body.decode("utf-8", "replace"))
        if not parser.action:
            snippet = body[:300].decode("utf-8", "replace").replace("\n", " ")
            raise RuntimeError(
                "Google Drive tra ve trang HTML khong co form download "
                f"(kiem tra quyen truy cap / dung luong file): {snippet!r}"
            )
        next_url = urllib.parse.urljoin(final_url, parser.action)
        if parser.inputs:
            separator = "&" if urllib.parse.urlparse(next_url).query else "?"
            next_url = next_url + separator + urllib.parse.urlencode(parser.inputs)
        current = next_url
    raise RuntimeError("Qua nhieu lan xac nhan redirect HTML tu Google Drive.")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def verify_archive(path: Path, expected_size: int | None, expected_sha256: str | None) -> tuple[bool, str]:
    """Kiem tra size va sha256 cua file zip. Tra ve (ok, thong bao)."""
    if not path.is_file():
        return False, f"khong tim thay file: {path}"
    size = path.stat().st_size
    if expected_size is not None and size != expected_size:
        return False, f"size={size} != {expected_size}"
    if expected_sha256:
        actual = sha256_file(path)
        if actual.lower() != expected_sha256.lower():
            return False, f"sha256={actual} != {expected_sha256}"
        return True, f"size={size}, sha256={actual}"
    return True, f"size={size} (bo qua hash theo --no-verify)"


def download_http(
    url: str,
    archive: Path,
    *,
    force: bool = False,
    timeout: float = 60.0,
) -> None:
    """Tai file ve archive.part (co resume Range) roi doi ten thanh archive."""
    archive.parent.mkdir(parents=True, exist_ok=True)
    part = archive.with_name(archive.name + ".part")
    if force and part.exists():
        part.unlink()

    download_url = to_download_url(url)
    print(f"[download] URL: {download_url}", flush=True)
    print(f"[download] Dich: {archive}", flush=True)
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}

    for _ in range(3):
        existing = part.stat().st_size if part.is_file() else 0
        request_headers = dict(headers)
        if existing > 0:
            request_headers["Range"] = f"bytes={existing}-"
        try:
            response, _final_url = _open_download(download_url, request_headers, timeout)
        except urllib.error.HTTPError as exc:
            if exc.code == 416 and existing > 0:
                print("[download] Range khong hop le, tai lai tu dau.", flush=True)
                part.unlink(missing_ok=True)
                continue
            raise

        status = getattr(response, "status", None) or response.getcode()
        content_length = response.headers.get("Content-Length")
        if existing > 0 and status == 206:
            mode = "ab"
            received = existing
            total = existing + int(content_length) if content_length else None
            print(f"[download] Resume tu {existing / 1e6:.1f} MB", flush=True)
        else:
            if existing > 0 and status == 200:
                print("[download] Server khong ho tro Range, tai lai tu dau.", flush=True)
            mode = "wb"
            received = 0
            total = int(content_length) if content_length else None

        last_print = time.monotonic()
        try:
            with open(part, mode) as handle:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    handle.write(chunk)
                    received += len(chunk)
                    now = time.monotonic()
                    if now - last_print >= 5.0:
                        last_print = now
                        if total:
                            print(
                                f"\r[download] {received / 1e6:.1f}/{total / 1e6:.1f} MB "
                                f"({100 * received / total:.1f}%)",
                                end="",
                                flush=True,
                            )
                        else:
                            print(f"\r[download] {received / 1e6:.1f} MB", end="", flush=True)
        finally:
            response.close()

        if total is not None and received < total:
            raise RuntimeError(
                f"Tai file chua du: {received}/{total} bytes. "
                f"Chay lai de resume (file tam: {part})."
            )
        print(f"\n[download] Da nhan {received} bytes.", flush=True)
        os.replace(part, archive)
        return
    raise RuntimeError("Khong the tai file Spider zip sau nhieu lan thu.")


def check_populated(root: Path, *, verbose: bool = True) -> tuple[bool, list[str], list[Path]]:
    """Kiem tra <root>/data va <root>/database/spider da day du chua."""
    data_dir = root / "data"
    db_root = root / "database" / "spider"
    problems: list[str] = []
    data_ok = 0
    for name in EXPECTED_DATA_FILES:
        path = data_dir / name
        if not path.is_file() or path.stat().st_size <= 0:
            problems.append(f"thieu/rong: {path}")
        else:
            data_ok += 1
    db_files = sorted(p for p in db_root.glob("*/*.sqlite") if p.is_file())
    non_empty = [p for p in db_files if p.stat().st_size > 0]
    wrong_name = [p for p in non_empty if p.stem != p.parent.name]
    if len(non_empty) != EXPECTED_DB_COUNT:
        problems.append(
            f"database/spider co {len(non_empty)} file .sqlite (can {EXPECTED_DB_COUNT}) tai {db_root}"
        )
    if wrong_name:
        problems.append(f"co {len(wrong_name)} file sqlite sai ten <db_id>/<db_id>.sqlite")
    if verbose:
        print(
            f"[check] data: {data_ok}/{len(EXPECTED_DATA_FILES)} file tai {data_dir}",
            flush=True,
        )
        print(
            f"[check] database: {len(non_empty)}/{EXPECTED_DB_COUNT} file sqlite (khong rong) tai {db_root}",
            flush=True,
        )
        for problem in problems:
            print(f"[check] van de: {problem}", flush=True)
    return not problems, problems, non_empty


def extract_archive(archive: Path, root: Path, *, force: bool = False) -> None:
    """Trich xuat chon loc 10 file data + 206 sqlite tu zip vao root."""
    data_dir = root / "data"
    db_root = root / "database" / "spider"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_root.mkdir(parents=True, exist_ok=True)

    written = existing = skipped = 0
    found_data: set[str] = set()
    found_dbs: set[str] = set()

    with zipfile.ZipFile(archive, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            parts = name.split("/")
            base = parts[-1]
            if "__MACOSX" in parts or base == ".DS_Store" or base.startswith("._"):
                skipped += 1
                continue

            target: Path | None = None
            if name.startswith(DATA_MEMBER_PREFIX):
                relative = name[len(DATA_MEMBER_PREFIX):]
                if "/" not in relative and relative in EXPECTED_DATA_FILES:
                    target = data_dir / relative
                    found_data.add(relative)
                else:
                    match = DB_MEMBER_RE.match(name)
                    if match:
                        db_id = match.group(1)
                        target = db_root / db_id / f"{db_id}.sqlite"
                        found_dbs.add(db_id)
            if target is None:
                # Bo qua __MACOSX, .DS_Store, CSV/annotation/schema.sql, database/ khac...
                skipped += 1
                continue

            if (
                not force
                and target.is_file()
                and target.stat().st_size == info.file_size
            ):
                existing += 1
                continue

            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_name(target.name + ".part")
            try:
                with zf.open(info, "r") as source, open(temp, "wb") as destination:
                    shutil.copyfileobj(source, destination, length=1024 * 1024)
                os.replace(temp, target)
            finally:
                if temp.exists():
                    temp.unlink()
            written += 1

    print(
        f"[extract] Da ghi {written} file, giu nguyen {existing} file khop size, "
        f"bo qua {skipped} muc khong can thiet "
        f"({len(found_data)}/{len(EXPECTED_DATA_FILES)} data, {len(found_dbs)}/{EXPECTED_DB_COUNT} DB).",
        flush=True,
    )

    missing_data = [name for name in EXPECTED_DATA_FILES if name not in found_data]
    if missing_data:
        raise RuntimeError(f"Zip thieu file data bat buoc: {missing_data}")
    if len(found_dbs) != EXPECTED_DB_COUNT:
        raise RuntimeError(
            f"Zip chi co {len(found_dbs)} database test_database/<db>/<db>.sqlite "
            f"(can {EXPECTED_DB_COUNT})."
        )


def _resolve_local_source(value: str) -> Path | None:
    """Neu --url la duong dan file local thi tra ve Path, nguoc lai None."""
    stripped = value.strip()
    if stripped.lower().startswith(("http://", "https://")):
        return None
    candidate = Path(stripped).expanduser()
    if candidate.is_file():
        return candidate.resolve()
    parsed = urllib.parse.urlparse(stripped)
    if parsed.scheme and len(parsed.scheme) > 1:
        # URL khac http(s) nhu ftp://... -> khong ho tro
        return None
    return candidate.resolve()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Tai va giai nen Spider 1.0 zip (stdlib-only) cho Kaggle/Linux/Windows.",
    )
    parser.add_argument(
        "--root",
        default=None,
        help="Thu muc goc chua data/ va database/spider/ (mac dinh: repo root).",
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_DRIVE_URL,
        help="Link Google Drive, URL truc tiep, hoac duong dan file zip local.",
    )
    parser.add_argument(
        "--archive",
        default=None,
        help="Vi tri cache file zip (mac dinh: <root>/dist/spider_data.zip).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Tai lai archive va ghi de file da giai nen (ke ca khi da day du).",
    )
    parser.add_argument(
        "--no-verify",
        action="store_true",
        help="Bo qua kiem tra size/sha256 chinh thuc (chi dung cho file zip tuy chinh).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="Timeout ket noi HTTP (giay).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = (
        Path(args.root).expanduser().resolve()
        if args.root
        else DEFAULT_ROOT.resolve()
    )
    archive = (
        Path(args.archive).expanduser().resolve()
        if args.archive
        else root / "dist" / "spider_data.zip"
    )
    expected_size = None if args.no_verify else OFFICIAL_SIZE
    expected_sha256 = None if args.no_verify else OFFICIAL_SHA256

    print(f"[info] Root du lieu: {root}", flush=True)
    populated, problems, _db_files = check_populated(root, verbose=False)
    if populated and not args.force:
        print("[skip] Du lieu Spider da day du; bo qua tai/giai nen.", flush=True)
        check_populated(root, verbose=True)
        print(f"[done] data: {root / 'data'}", flush=True)
        print(f"[done] database: {root / 'database' / 'spider'}", flush=True)
        return 0
    if populated and args.force:
        print("[info] --force: tai lai archive va giai nen lai toan bo.", flush=True)
    elif problems:
        print(f"[info] Du lieu chua day du ({len(problems)} van de); bat dau tai/giai nen.", flush=True)

    local_source = _resolve_local_source(args.url)
    source_zip: Path
    if local_source is not None:
        if not local_source.is_file():
            print(f"[error] Khong tim thay file zip local: {local_source}", file=sys.stderr)
            return 1
        source_zip = local_source
        print(f"[info] Dung file zip local: {source_zip}", flush=True)
    else:
        source_zip = archive
        use_cache = False
        if source_zip.is_file() and not args.force:
            ok, message = verify_archive(source_zip, expected_size, expected_sha256)
            if ok:
                print(f"[cache] Dung archive hop le: {source_zip} ({message})", flush=True)
                use_cache = True
            else:
                print(
                    f"[warn] Archive cache khong hop le ({message}); se tai lai.",
                    flush=True,
                )
                source_zip.unlink(missing_ok=True)

        if not use_cache:
            download_http(args.url, source_zip, force=args.force, timeout=args.timeout)
            ok, message = verify_archive(source_zip, expected_size, expected_sha256)
            if not ok:
                # File vua tai xong nhung sai hash/size -> xoa de tranh dung lai
                source_zip.unlink(missing_ok=True)
                raise RuntimeError(
                    f"Archive tai ve KHONG hop le ({message}). "
                    "Da xoa file loi; kiem tra lai URL hoac thu lai voi --force."
                )
            print(f"[verify] OK: {message}", flush=True)
        elif args.no_verify:
            print("[verify] Bo qua kiem tra hash theo --no-verify.", flush=True)

    if local_source is not None:
        ok, message = verify_archive(source_zip, expected_size, expected_sha256)
        if not ok:
            raise RuntimeError(
                f"File zip local KHONG hop le ({message}): {source_zip}. "
                "Dung --no-verify neu day la zip tuy chinh."
            )
        print(f"[verify] OK: {message}", flush=True)

    print(f"[extract] Giai nen chon loc tu {source_zip} ...", flush=True)
    extract_archive(source_zip, root, force=args.force)

    ok, problems, _db_files = check_populated(root, verbose=True)
    if not ok:
        print("[error] Kiem tra sau giai nen that bai:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1

    print(f"[done] data: {root / 'data'}", flush=True)
    print(f"[done] database: {root / 'database' / 'spider'}", flush=True)
    print(
        f"[done] {len(EXPECTED_DATA_FILES)} file data + {EXPECTED_DB_COUNT} database sqlite san sang.",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n[abort] Da dung boi nguoi dung.", file=sys.stderr)
        sys.exit(130)
    except Exception as exc:  # pragma: no cover - loi runtime/network
        print(f"[error] {exc}", file=sys.stderr)
        sys.exit(1)
