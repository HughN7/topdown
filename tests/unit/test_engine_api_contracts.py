"""Public engine API return values that the CLI/JSON conformance contract does not expose."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from ._oracle import parse, run_cli

HAS_TREE_SITTER = (
    importlib.util.find_spec("tree_sitter") is not None
    and importlib.util.find_spec("tree_sitter_language_pack") is not None
)


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class TestEngineApiContracts(unittest.TestCase):
    def test_count_waivers_counts_comment_directives_only(self) -> None:
        from topdown.core.report.receipt import count_waivers

        python_sample = (
            '# topdown-ignore(CANON-01, reason="C ABI for tests")\n'
            'note = "# topdown-ignore inside string"\n'
            'url = "https://example.com/topdown-ignore"\n'
        )
        rust_sample = (
            'const NOTE: &str = "// topdown-ignore inside string";\n'
            'pub fn alpha() -> i32 { 1 } // topdown-ignore(CANON-05, reason="inline for tests")\n'
            'const URL: &str = "https://example.com/topdown-ignore";\n'
        )
        with self.subTest(language="python"):
            self.assertEqual(count_waivers([parse(python_sample, "sample.py")]), 1)
        with self.subTest(language="rust"):
            self.assertEqual(count_waivers([parse(rust_sample, "sample.rs")]), 1)

    def test_json_coverage_not_proven_list_is_exact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
            proc = run_cli("--json", str(root), cwd=root)
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            coverage = json.loads(proc.stdout)["coverage"]
        self.assertEqual(
            coverage["not_proven"],
            [
                "async freshness",
                "resource teardown",
                "runtime/framework scheduling",
                "cross-file state ownership",
            ],
        )


if __name__ == "__main__":
    unittest.main()
