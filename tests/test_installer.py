"""Exercise the Linux upgrade script without touching system packages or the network."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which("bash"), "Requires Bash")
class InstallerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home / "project dir"
        self.root.mkdir()
        for name in ("fix_ubuntu_tiny_dependency.sh", "requirements.txt"):
            shutil.copy(Path(__file__).resolve().parents[1] / name, self.root)
        self.trace = self.home / "calls"
        self.cache = self.home / ".cache"
        self.executable("uname", 'if [[ $1 == -s ]]; then echo Linux; else echo x86_64; fi')
        self.executable("flock", "exit 0")
        for name in ("apt-get", "sudo", "python3"):
            self.executable(name, "exit 99")
        self.python = self.executable("pyenv/bin/python", """
            echo "$0 $*" >> "$HOME/calls"
            if [[ $1 == -m && $2 == venv ]]; then
                mkdir -p "$3/bin"
                cp "$0" "$3/bin/python"
                touch "$3/pyvenv.cfg"
            elif [[ $* == '-m pip check' ]]; then
                exit "${CHECK_RESULT:-0}"
            elif [[ $* == '-m camoucat fetch' ]]; then
                test -d "$HOME/.cache/camoucat"
            elif [[ $1 == - ]]; then
                cat > "$HOME/startup.py"
            fi
        """)

    def executable(self, name, body):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/bash\nset -e\n" + body + "\n")
        path.chmod(0o700)
        return path

    def upgrade(self, **options):
        return subprocess.run(
            [shutil.which("bash"), str(self.root / "fix_ubuntu_tiny_dependency.sh"), "--python-only"],
            env={"HOME": str(self.home), "PATH": f"{self.home}:/usr/bin:/bin", **options},
            cwd=self.home, capture_output=True, text=True, timeout=10,
        )

    def test_new_environment_then_reuse_without_system_python(self):
        old = self.cache / "camoufox" / "version.json"
        old.parent.mkdir(parents=True)
        old.write_text("legacy")
        result = self.upgrade(PYTHON_BIN=str(self.python))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.trace.write_text("")
        result = self.upgrade()
        self.assertEqual(result.returncode, 0, result.stderr)
        python = self.root / ".venv/bin/python"
        self.assertEqual(self.trace.read_text().splitlines()[-4:], [
            f"{python} -m pip install -r {self.root}/requirements.txt",
            f"{python} -m pip check",
            f"{python} -m camoucat fetch",
            f"{python} -",
        ])
        self.assertIn("from camoucat.async_api import AsyncCamoucat", (self.home / "startup.py").read_text())
        self.assertEqual(old.read_text(), "legacy")

    def test_pyenv_no_venv(self):
        result = self.upgrade(USE_VENV="0", PYTHON_BIN=str(self.python))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"{self.python} -m camoucat fetch", self.trace.read_text())
        self.assertFalse((self.root / ".venv").exists())

    def test_dependency_conflict_stops_before_fetch(self):
        result = self.upgrade(USE_VENV="0", PYTHON_BIN=str(self.python), CHECK_RESULT="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("-m pip check", self.trace.read_text())
        self.assertNotIn("camoucat fetch", self.trace.read_text())
