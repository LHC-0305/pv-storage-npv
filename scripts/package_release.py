"""Create a clean release zip of the project (excludes caches and virtualenvs)."""
from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT.parent / "pv-storage-npv-v0.1.0.zip"
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".venv", "venv", ".git"}


def main() -> None:
    files = [
        p
        for p in ROOT.rglob("*")
        if p.is_file()
        and not any(part in SKIP_PARTS for part in p.parts)
        and p.suffix != ".pyc"
    ]
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(files):
            zf.write(p, Path("pv-storage-npv") / p.relative_to(ROOT))
    print(f"Created {OUT} ({OUT.stat().st_size:,} bytes, {len(files)} files)")
    for p in sorted(files):
        print("  ", p.relative_to(ROOT))


if __name__ == "__main__":
    main()

