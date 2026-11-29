"""LLM-02/quiet-fallback: a handler that logs and carries on, outside empty-catch and default-fallback."""

# ruff: noqa: E501 -- one-line Python/TS/Swift sources are the data; wrapping them would hide the shape
from __future__ import annotations

import unittest

from tests.unit._oracle import check_source
from topdown.core.rule_levels import apply_levels

PY_LOG_THEN_CONTINUE = "def load(path):\n    try:\n        read(path)\n    except Exception as error:\n        logger.error('read failed: %s', error)\n"
TS_LOG_THEN_CONTINUE = "export function load(path: string): void {\n  try {\n    read(path);\n  } catch (error) {\n    console.error(error);\n  }\n}\n"
SWIFT_LOG_THEN_CONTINUE = 'func load(path: String) {\n    do {\n        try read(path)\n    } catch {\n        print("read failed")\n    }\n}\n'


# Quiet-fallback findings of one source, as the line of each flagged handler
def quiet_lines(source: str, path: str) -> list[int]:
    return [
        entry.line
        for entry in check_source(source, path)
        if entry.rule == "LLM-02" and entry.category == "quiet-fallback"
    ]


# Empty-catch and default-fallback findings of one source, as (category, line) pairs
def silent_findings(source: str, path: str) -> list[tuple[str, int]]:
    return [
        (entry.category or "", entry.line)
        for entry in check_source(source, path)
        if entry.rule == "LLM-02" and entry.category in {"empty-catch", "default-fallback"}
    ]


class QuietFallbackTests(unittest.TestCase):
    def test_log_and_continue_flagged(self) -> None:
        self.assertEqual(quiet_lines(PY_LOG_THEN_CONTINUE, "mod.py"), [4])
        self.assertEqual(quiet_lines(TS_LOG_THEN_CONTINUE, "mod.ts"), [4])
        self.assertEqual(quiet_lines(TS_LOG_THEN_CONTINUE, "mod.tsx"), [4])
        self.assertEqual(quiet_lines(SWIFT_LOG_THEN_CONTINUE, "mod.swift"), [4])
        js_source = TS_LOG_THEN_CONTINUE.replace(": string", "").replace("): void", ")")
        self.assertEqual(quiet_lines(js_source, "mod.js"), [4])

    def test_log_and_reraise_ok(self) -> None:
        python = "def load(path):\n    try:\n        read(path)\n    except Exception:\n        logger.exception('read failed')\n        raise\n"
        typescript = "export function load(path: string): void {\n  try {\n    read(path);\n  } catch (error) {\n    console.error(error);\n    throw error;\n  }\n}\n"
        swift = 'func load() throws {\n    do {\n        try read()\n    } catch {\n        print("x")\n        throw error\n    }\n}\n'
        self.assertEqual(quiet_lines(python, "mod.py"), [])
        self.assertEqual(quiet_lines(typescript, "mod.ts"), [])
        self.assertEqual(quiet_lines(swift, "mod.swift"), [])

    def test_empty_catch_not_double_reported(self) -> None:
        empty_python = (
            "def load(path):\n    try:\n        read(path)\n    except Exception:\n        pass\n"
        )
        sentinel_python = "def load(path):\n    try:\n        return read(path)\n    except Exception:\n        return None\n"
        empty_typescript = "export function load(path: string): void {\n  try {\n    read(path);\n  } catch (error) {}\n}\n"
        for source, path, expected in (
            (empty_python, "mod.py", [("empty-catch", 4)]),
            (sentinel_python, "mod.py", [("default-fallback", 4)]),
            (empty_typescript, "mod.ts", [("empty-catch", 4)]),
        ):
            with self.subTest(path=path, expected=expected):
                self.assertEqual(quiet_lines(source, path), [])
                self.assertEqual(silent_findings(source, path), expected)

    def test_any_exception_type_and_print_flagged(self) -> None:
        narrow = "def load(path):\n    try:\n        read(path)\n    except ValueError as error:\n        logger.warning('bad value: %s', error)\n"
        printing = "def load(path):\n    try:\n        read(path)\n    except (KeyError, OSError):\n        print('missing')\n"
        self.assertEqual(quiet_lines(narrow, "mod.py"), [4])
        self.assertEqual(quiet_lines(printing, "mod.py"), [4])

    def test_quiet_tail_rules(self) -> None:
        head = "def load(path):\n    try:\n        read(path)\n    except Exception:\n        logger.error('failed')\n"
        flagged = {
            "pass": head + "        pass\n",
            "bare return": head + "        return\n",
            "return literal": head + "        return None\n",
            "return number": head + "        return -1\n",
            "return quoted": head + "        return ''\n",
        }
        for label, source in flagged.items():
            with self.subTest(tail=label):
                self.assertEqual(quiet_lines(source, "mod.py"), [4])
        kept = head + "        return read_default(path)\n"
        self.assertEqual(quiet_lines(kept, "mod.py"), [])

    def test_error_exits_not_flagged(self) -> None:
        py_head = "def main(path):\n    try:\n        read(path)\n    except Exception as error:\n        logger.error('failed: %s', error)\n"
        ts_head = "export function main(path: string): number {\n  try {\n    read(path);\n  } catch (error) {\n    console.error(error);\n"
        exits = {
            "python exit code": (py_head + "        return 1\n", "mod.py"),
            "python sys.exit": (py_head + "        sys.exit(2)\n", "mod.py"),
            "python exit": (py_head + "        exit(1)\n", "mod.py"),
            "ts exit code": (ts_head + "    return 2;\n  }\n}\n", "mod.ts"),
            "ts process.exit": (ts_head + "    process.exit(1);\n  }\n}\n", "mod.ts"),
        }
        for label, (source, path) in exits.items():
            with self.subTest(exit=label):
                self.assertEqual(quiet_lines(source, path), [])
        self.assertEqual(quiet_lines(py_head + "        return 0\n", "mod.py"), [4])

    def test_no_logging_not_flagged(self) -> None:
        typed_default = "def load(path):\n    try:\n        return read(path)\n    except ValueError:\n        return compute()\n"
        bare_continue = "def load(paths):\n    for path in paths:\n        try:\n            read(path)\n        except Exception:\n            continue\n"
        self.assertEqual(quiet_lines(typed_default, "mod.py"), [])
        self.assertEqual(quiet_lines(bare_continue, "mod.py"), [])

    def test_intent_comment_does_not_exempt(self) -> None:
        source = "def load(path):\n    try:\n        read(path)\n    except Exception:\n        # Intentional: failures here are expected and ignored.\n        logger.debug('skipped')\n"
        self.assertEqual(quiet_lines(source, "mod.py"), [4])

    def test_default_level_is_warn(self) -> None:
        found = [
            entry
            for entry in check_source(PY_LOG_THEN_CONTINUE, "mod.py")
            if entry.category == "quiet-fallback"
        ]
        levelled = apply_levels(found, {})
        self.assertEqual([entry.level for entry in levelled], ["warn"])


if __name__ == "__main__":
    unittest.main()
