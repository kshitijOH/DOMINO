"""Run the offline lab regressions, including Streamlit's application harness."""
from pathlib import Path

import pytest


if __name__ == "__main__":
    suite = Path(__file__).resolve().parents[1] / "tests" / "test_lab.py"
    raise SystemExit(pytest.main(["-q", str(suite), str(suite.with_name("test_graphite.py")),
                                 str(suite.with_name("test_functional.py")),
                                 str(suite.with_name("test_final_lab.py"))]))
