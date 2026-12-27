"""Run the real measured household-load example (wrapper around scripts/)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from run_real_household import main  # noqa: E402

if __name__ == "__main__":
    main()
