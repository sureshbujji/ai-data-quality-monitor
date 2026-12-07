"""Run the ai-data-quality-monitor demo.

Usage: ``python3 examples/demo.py`` (run from the project root with
``PYTHONPATH=src``).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from dataquality.demo import run_demo  # noqa: E402

if __name__ == "__main__":
    sys.exit(run_demo())
