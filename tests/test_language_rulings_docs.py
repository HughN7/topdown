import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SHARED_RULINGS = (
    'order = "callees-first"',
    "[[overrides]]",
    "topdown init",
    "call-depth",
    "3 lines or fewer",
    "instead of chaining them",
)


class LanguageRulingDocsTests(unittest.TestCase):
    def test_documents_rulings(self) -> None:
        pack_needles = {
            "swift.md": ("computed propert", "some View"),
            "rust.md": ("Self::", "impl IntoElement"),
        }
        for pack, extra in pack_needles.items():
            text = (ROOT_DIR / "languages" / pack).read_text(encoding="utf-8")
            for needle in (*SHARED_RULINGS, *extra):
                self.assertIn(needle, text, msg=f"languages/{pack} must document {needle!r}")


if __name__ == "__main__":
    unittest.main()
