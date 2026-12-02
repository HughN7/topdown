"""An accepted oversized test stays accepted; a replaced or new one blocks (hook and Stop)."""

from __future__ import annotations

from tests.unit._gitrepo import GitRepoCase

TOML = 'require_tier_tags = false\n[hook]\nblock_on = "new"\n'
PATH = "src/a.test.ts"


def _big(title: str, rows: int = 160) -> str:
    return f"  it('{title}', () => {{\n" + "    w();\n" * rows + "  });\n"


def _small(title: str) -> str:
    return f"  it('{title}', () => {{\n    v();\n  }});\n"


def _file(*parts: str) -> str:
    return "describe('d', () => {\n" + "".join(parts) + "});\n"


class AcceptedTestTests(GitRepoCase):
    def _blocks(self, base: str, head: str) -> tuple[int, int]:
        self.write("topdown.toml", TOML)
        self.write(PATH, base)
        self.commit_all()
        self.make_remote()
        target = self.write(PATH, head)
        edit = self.hook(target)[0]
        stop = self.stop(session_id="s").returncode
        return edit, stop

    def test_a_new_test_above_an_accepted_oversized_one_adds_no_block(self) -> None:
        self.assertEqual(self._blocks(_file(_big("a")), _file(_small("b"), _big("a"))), (0, 0))

    def test_an_accepted_oversized_test_moved_below_another_adds_no_block(self) -> None:
        self.assertEqual(
            self._blocks(_file(_big("a"), _small("b")), _file(_small("b"), _big("a"))), (0, 0)
        )

    def test_a_different_oversized_test_in_its_place_blocks(self) -> None:
        self.assertEqual(self._blocks(_file(_big("a")), _file(_big("b"))), (2, 2))

    def test_the_same_test_grown_blocks(self) -> None:
        self.assertEqual(self._blocks(_file(_big("a")), _file(_big("a", 161))), (2, 2))

    def test_a_second_oversized_test_blocks(self) -> None:
        self.assertEqual(self._blocks(_file(_small("b")), _file(_small("b"), _big("a"))), (2, 2))
