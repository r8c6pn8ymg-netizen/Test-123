"""Anti-Fake-Check: App-Code (ohne tests/) darf keine Zufalls- oder Fake-Daten erzeugen."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATTERN = re.compile(r"random|faker|np\.random", re.IGNORECASE)
EXTS = {".py", ".js", ".html", ".css", ".sh", ".bat", ".yaml", ".yml", ".txt"}
SKIP_DIRS = {"tests", ".venv", "venv", "__pycache__", ".git", "hf_cache"}


def app_files():
    for p in ROOT.rglob("*"):
        if p.is_file() and p.suffix in EXTS and not (set(p.relative_to(ROOT).parts) & SKIP_DIRS):
            yield p


def test_no_random_or_faker_in_app_code():
    files = list(app_files())
    assert any(f.name == "main.py" for f in files) and any(f.name == "app.js" for f in files)
    hits = []
    for f in files:
        for i, line in enumerate(f.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if PATTERN.search(line):
                hits.append(f"{f.relative_to(ROOT)}:{i}: {line.strip()}")
    assert not hits, "Verdächtige Treffer:\n" + "\n".join(hits)
