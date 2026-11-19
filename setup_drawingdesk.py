"""Set up this checkout's local virtual environment and validate the engine."""

from pathlib import Path
import os
import shlex
import subprocess
import sys
import tempfile
import venv

from common import safe_local


def main():
    if sys.version_info < (3, 11):
        raise SystemExit("DrawingDesk requires Python 3.11 or newer.")
    repo = safe_local(Path(__file__).parent)
    env = repo / ".venv"
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        if env.exists() and any(env.iterdir()):
            raise SystemExit(
                f"Incomplete environment at {env}. Inspect it before retrying."
            )
        venv.EnvBuilder(with_pip=True).create(env)
    check = """
import sqlite3
import sys
if sys.version_info < (3, 11):
    raise SystemExit("The existing virtual environment requires Python 3.11 or newer.")
db = sqlite3.connect(":memory:")
db.execute("CREATE VIRTUAL TABLE probe USING fts5(label)")
db.execute("SELECT json_valid('{}')")
db.close()
"""
    subprocess.run([python, "-c", check], check=True, cwd=repo)
    subprocess.run(
        [
            python,
            "-m",
            "pip",
            "--disable-pip-version-check",
            "install",
            "-r",
            "requirements.txt",
        ],
        check=True,
        cwd=repo,
    )
    with tempfile.TemporaryDirectory() as scratch:
        settings = dict(
            os.environ,
            DRAWINGDESK_CATALOG=str(Path(scratch) / "jobs.json"),
            PYTHONUTF8="1",
        )
        subprocess.run(
            [python, "-B", "-m", "unittest", "discover", "-s", "tests"],
            cwd=repo,
            env=settings,
            check=True,
        )
    command = [str(python), "-B", str(repo / "drawingdesk.py"), "--help"]
    print("DrawingDesk is ready. CLI command:")
    print(subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command))


if __name__ == "__main__":
    main()
