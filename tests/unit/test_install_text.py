"""Install text: every install instruction names the GitHub URL, never PyPI or pip (R9)."""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from topdown.shell.harness_configs import topdown_path_warning
from topdown.shell.install_text import (
    INSTALL_COMMAND,
    REINSTALL_COMMAND,
    REPO_URL,
    extra_install_command,
)

ROOT_DIR = Path(__file__).resolve().parents[2]
README = ROOT_DIR / "README.md"
AGENT_TEXT: tuple[Path, ...] = (
    README,
    ROOT_DIR / "core" / "base.md",
    *sorted((ROOT_DIR / "languages").glob("*.md")),
    *sorted((ROOT_DIR / "zones").glob("*.md")),
    *sorted((ROOT_DIR / "guides").glob("*.md")),
    *sorted((ROOT_DIR / "skills").glob("**/SKILL.md")),
    *sorted((ROOT_DIR / "topdown" / "shell").glob("*.py")),
)


class TestInstallText(unittest.TestCase):
    def test_path_warning_uses_git_url(self) -> None:
        with mock.patch("shutil.which", return_value=None):
            warning = topdown_path_warning() or ""
        self.assertIn("uv tool install git+https://github.com/HughN7/topdown", warning)
        self.assertNotIn("uv tool install topdown-arch", warning)

    def test_no_pypi_or_pip_install_text(self) -> None:
        offenders: list[str] = []
        for path in AGENT_TEXT:
            text = path.read_text(encoding="utf-8")
            if "pip install" in text or "uv tool install topdown-arch" in text:
                offenders.append(path.relative_to(ROOT_DIR).as_posix())
        self.assertEqual(offenders, [], msg="install text must use the GitHub URL, not pip/PyPI")

    def test_every_uv_install_line_uses_repo_url(self) -> None:
        lines = README.read_text(encoding="utf-8").splitlines()
        install_lines = [line for line in lines if "uv tool install" in line]
        self.assertTrue(install_lines, msg="README should show at least one uv tool install")
        offenders = [line for line in install_lines if REPO_URL not in line]
        self.assertEqual(offenders, [])

    def test_readme_zig_row_names_extra(self) -> None:
        lines = README.read_text(encoding="utf-8").splitlines()
        rows = [line for line in lines if line.startswith("| **Zig**")]
        self.assertEqual(len(rows), 1)
        self.assertIn("topdown-arch[zig]", rows[0])

    def test_install_constants_and_extra_command(self) -> None:
        self.assertEqual(REPO_URL, "git+https://github.com/HughN7/topdown")
        self.assertEqual(INSTALL_COMMAND, "uv tool install git+https://github.com/HughN7/topdown")
        self.assertEqual(
            REINSTALL_COMMAND, "uv tool install --reinstall git+https://github.com/HughN7/topdown"
        )
        self.assertEqual(
            extra_install_command("zig"),
            'uv tool install --reinstall "topdown-arch[zig] @ git+https://github.com/HughN7/topdown"',
        )


if __name__ == "__main__":
    unittest.main()
