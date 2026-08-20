import subprocess
import sys


def test_version_flag():
    out = subprocess.run(
        [sys.executable, "-m", "memdeck", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert out.stdout.strip() == "memdeck 0.1.0"
