"""Packaging regressions: files needed to run the public demonstration."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def test_renamed_template_exists_and_is_used():
    assert (ROOT / "reference_original.html").is_file()
    assert '"reference_original.html"' in (ROOT / "web_portal.py").read_text(encoding="utf-8")

def test_compressed_black_friday_dataset_is_included():
    path = ROOT / "northstar_black_friday_2026.csv.gz"
    assert path.exists()
    assert path.read_bytes()[:2] == b"\x1f\x8b"

def test_all_demo_assets_and_tests_are_present():
    for filename in ("demo_api_logs.csv", "showcase_demo_logs.csv", "retry_test_logs.csv",
                     "generate_black_friday.py", "requirements.txt", "run_portal.bat",
                     "CASE_STUDY.md", "DEMO_SCRIPT.md", "README.md", "portal_logic.py",
                     "web_portal.py", "dashboard.py", "test_black_friday.py"):
        assert (ROOT / filename).exists(), filename
