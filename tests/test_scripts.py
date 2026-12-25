"""Les scripts à côté de l'application (installation, captures, démonstration) : aucun test ne les lance, mais ils doivent se lire."""

import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


@pytest.mark.parametrize("path", sorted(SCRIPTS.rglob("*.py")), ids=lambda p: p.name)
def test_python_scripts_can_be_read(path):
    compile(path.read_text(encoding="utf-8"), str(path), "exec")


@pytest.mark.skipif(not shutil.which("bash"), reason="sans bash")
@pytest.mark.parametrize("path", sorted(SCRIPTS.rglob("*.sh")), ids=lambda p: p.name)
def test_shell_scripts_can_be_read(path):
    run = subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
