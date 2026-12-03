"""Copy the interactive E-23 guide from the app to docs/ (the two must stay identical).

The guide lives in the app (apps/mrm/mrm_app/static/e23-guide.html), where it can draw each
passage's bounding box on the loaded guideline; docs/e23-guide.html is the standalone copy.
Run after editing the guide:  python scripts/build_guide.py
"""

from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "apps" / "mrm" / "mrm_app" / "static" / "e23-guide.html"
DST = ROOT / "docs" / "e23-guide.html"

if __name__ == "__main__":
    shutil.copyfile(SRC, DST)
    print(f"Wrote {DST.relative_to(ROOT)}")
