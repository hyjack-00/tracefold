#!/usr/bin/env python3
"""Import a trace archive while preserving every received file.

Each imported folder is a self-contained TRACE_* directory containing raw,
normalized, and aggregation output locations.  Existing source files are
copied verbatim and never replaced by derived data.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def safe_extract(archive: Path, destination: Path) -> None:
    with zipfile.ZipFile(archive) as zf:
        base = destination.resolve()
        for info in zf.infolist():
            target = (destination / info.filename).resolve()
            if not str(target).startswith(str(base)):
                raise ValueError(f"unsafe archive path: {info.filename}")
        zf.extractall(destination)


def import_archive(archive: Path, store: Path, name: str | None = None) -> Path:
    store.mkdir(parents=True, exist_ok=True)
    slug = name or archive.stem
    if not slug.startswith("TRACE_"):
        slug = "TRACE_" + slug
    destination = store / slug
    if destination.exists():
        raise FileExistsError(destination)
    with tempfile.TemporaryDirectory(prefix="trace-import-") as tmp:
        extracted = Path(tmp) / "source"
        extracted.mkdir()
        safe_extract(archive, extracted)
        root = next((p for p in extracted.iterdir() if p.is_dir()), extracted)
        (destination / "raw").mkdir(parents=True)
        (destination / "normalized").mkdir()
        (destination / "aggregated").mkdir()
        shutil.copytree(root, destination / "raw", dirs_exist_ok=True)
        files = [p for p in (destination / "raw").rglob("*") if p.is_file()]
        manifest = {
            "trace_id": slug,
            "source_archive": archive.name,
            "imported_at": datetime.now(timezone.utc).isoformat(),
            "raw_file_count": len(files),
            "raw_bytes": sum(p.stat().st_size for p in files),
            "raw_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
            "status": "ready",
            "derived": {"normalized": "normalized/", "aggregated": "aggregated/"},
        }
        (destination / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return destination


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("--store", type=Path, default=ROOT / ".trace")
    parser.add_argument("--name")
    args = parser.parse_args()
    path = import_archive(args.archive, args.store, args.name)
    print(path)


if __name__ == "__main__":
    main()
