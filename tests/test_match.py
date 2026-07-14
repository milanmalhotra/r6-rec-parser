import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from recparser.match import parse_match

FOLDER = Path(os.environ.get(
    "REC_SAMPLE_DIR",
    r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match\Match-2026-07-11_19-40-20-14148",
))


def test_missing_folder_raises():
    with pytest.raises(FileNotFoundError):
        parse_match(r"C:\nope\definitely-not-here")


def test_empty_folder_raises(tmp_path):
    with pytest.raises(ValueError, match="no .rec files"):
        parse_match(tmp_path)


@pytest.mark.skipif(not FOLDER.exists(), reason="real sample match not present")
def test_parse_match_real_folder():
    d = parse_match(FOLDER)
    assert d["parserVersion"] == "0.1.0"
    assert d["matchID"] == "a3e58861-8764-4cd9-a9e3-5740ebe2ac1c"
    assert len(d["rounds"]) == 3
    assert [r["roundNumber"] for r in d["rounds"]] == sorted(
        r["roundNumber"] for r in d["rounds"])


@pytest.mark.skipif(not FOLDER.exists(), reason="real sample match not present")
def test_cli_round_trip(tmp_path):
    out = tmp_path / "match.json"
    res = subprocess.run(
        [sys.executable, "-m", "recparser", str(FOLDER), "-o", str(out)],
        capture_output=True, text=True,
    )
    assert res.returncode == 0, res.stderr
    d = json.loads(out.read_text(encoding="utf-8"))
    assert d["matchID"] == "a3e58861-8764-4cd9-a9e3-5740ebe2ac1c"
