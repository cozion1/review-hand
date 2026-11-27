"""Entry point that needs no install:  python run.py demo"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from reviewhand.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
