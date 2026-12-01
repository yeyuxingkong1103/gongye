"""Standalone evaluation CLI; importing this module has no side effects."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "研发/src"))
from wo05.evaluation import gate, main, validate_output

if __name__ == "__main__":
    raise SystemExit(main())
