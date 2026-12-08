"""Tier-1 parity rules on the ParsedFile IR: LLM-02/03/07 and CANON-03 (incl. escape-bag).

Cases are ported from tests/test_check_python.py, test_check_rust.py, test_check_ts.mjs and the
CANON-03 tests in tests/test_engine.py / tests/test_debt_checks.py (the legacy behavioral oracle).
"""

# ruff: noqa: E501
from __future__ import annotations

import unittest
from collections.abc import Sequence

from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.ir.builder import build_parsed_file
from topdown.core.lang_adapters import adapter_for
from topdown.core.models import Violation
from topdown.core.rules.registry import BlockRule, evaluate_parsed_file

Key = tuple[int, str, str | None]


def _config() -> TopdownConfig:
    cfg, err = load_config_from_toml(None, "/repo")
    assert err is None
    return cfg


def _run(source: str, path: str, rules: Sequence[BlockRule]) -> tuple[Violation, ...]:
    parsed = build_parsed_file(source, path, f"/abs/{path}")
    fatal = [msg for msg in parsed.parse_errors if "syntax error" not in msg]
    assert not fatal, fatal
    return evaluate_parsed_file(parsed, _config(), block_rules=rules)


def _keys(violations: Sequence[Violation]) -> list[Key]:
    return [(entry.line, entry.rule, entry.category) for entry in violations]


def _rules_of(module_name: str) -> tuple[BlockRule, ...]:
    module = __import__(f"topdown.core.rules.{module_name}", fromlist=["BLOCK_RULES"])
    return module.BLOCK_RULES


class Llm02ErrorsTests(unittest.TestCase):
    def test_python_broad_pass_and_silent_return_flag_but_specific_and_logging_pass(self) -> None:
        rules = _rules_of("llm02_errors")
        swallow_pass = (
            "def parse_num(raw_text: str) -> int:\n"
            "    try:\n"
            "        return int(raw_text)\n"
            "    except Exception:\n"
            "        pass\n"
            "    return 0\n"
        )
        swallow_none = (
            "def parse_opt(raw_text: str) -> int | None:\n"
            "    try:\n"
            "        return int(raw_text)\n"
            "    except:\n"
            "        return None\n"
        )
        aliased = "def run() -> None:\n    try:\n        go()\n    except BaseException as exc:\n        pass\n"
        clean = (
            "def parse_strict(raw_text: str) -> int:\n"
            "    try:\n"
            "        return int(raw_text)\n"
            "    except ValueError:\n"
            "        raise\n"
        )
        narrow_pass = (
            "def run() -> None:\n    try:\n        go()\n    except ValueError:\n        pass\n"
        )
        cleanup_ok = (
            "def release_all(resources: list[object]) -> list[Exception]:\n"
            "    errors: list[Exception] = []\n"
            "    for resource in resources:\n"
            "        try:\n"
            "            resource.close()\n"
            "        except Exception as exc:\n"
            "            errors.append(exc)\n"
            "    return errors\n"
        )
        self.assertEqual(_keys(_run(swallow_pass, "s1.py", rules)), [(4, "LLM-02", "empty-catch")])
        # `return None` in a catch-all is a typed default: a default-fallback warning (H5), not block
        self.assertEqual(
            _keys(_run(swallow_none, "s2.py", rules)), [(4, "LLM-02", "default-fallback")]
        )
        self.assertEqual(_keys(_run(aliased, "s3.py", rules)), [(4, "LLM-02", "empty-catch")])
        for source in (clean, narrow_pass, cleanup_ok):
            self.assertEqual(_run(source, "ok.py", rules), ())
        found = _run(swallow_pass, "s1.py", rules)[0]
        self.assertEqual(found.confidence, "review-candidate")
        self.assertIn("outer layer", found.message)
        self.assertIn("cleanup", found.message)

    def test_cleanup_teardown_functions_are_isolation_guards(self) -> None:
        rules = _rules_of("llm02_errors")
        guarded = (
            "class Pool:\n"
            "    def __exit__(self, *exc: object) -> None:\n"
            "        try:\n"
            "            self.conn.close()\n"
            "        except Exception:\n"
            "            pass\n"
        )
        # The unguarded twin calls a non-cleanup method, so only the cleanup-scope rule is tested here
        # (a lone `close()` body is a single cleanup call, which is exempt on its own).
        unguarded = guarded.replace("__exit__", "refresh").replace("close()", "flush()")
        self.assertEqual(_run(guarded, "pool.py", rules), ())
        self.assertEqual(_keys(_run(unguarded, "pool.py", rules)), [(5, "LLM-02", "empty-catch")])

    def test_typescript_empty_catch_comment_only_and_silent_return(self) -> None:
        rules = _rules_of("llm02_errors")
        bad = "function parse(raw: string): number {\n  try {\n    return Number(raw);\n  } catch (err) {}\n  return 0;\n}\n"
        commented = (
            "function parse(raw: string): number {\n  try {\n    return Number(raw);\n"
            "  } catch (err) {\n    // ignored\n  }\n  return 0;\n}\n"
        )
        silent = "function parse(raw: string): number | null {\n  try {\n    return Number(raw);\n  } catch {\n    return null;\n  }\n}\n"
        good = "function parse(raw: string): number {\n  try {\n    return Number(raw);\n  } catch (err) {\n    throw err;\n  }\n}\n"
        self.assertEqual([entry.category for entry in _run(bad, "c.ts", rules)], ["empty-catch"])
        # H5: a catch-all whose only statement is `return null` is a typed default (warn)
        self.assertEqual(
            [entry.category for entry in _run(silent, "c.ts", rules)], ["default-fallback"]
        )
        # R10b: a comment-only catch is exempt only when its comment states intent. `// ignored` is a
        # stoplist token, so it stays silent; a sentence that explains the fallback is intent.
        self.assertEqual(
            [entry.category for entry in _run(commented, "c3.ts", rules)], ["empty-catch"]
        )
        explained = (
            "function parse(raw: string): number {\n  try {\n    return Number(raw);\n"
            "  } catch (err) {\n    // the input may be empty, so zero is the fallback\n  }\n"
            "  return 0;\n}\n"
        )
        self.assertEqual(_run(explained, "c4.ts", rules), ())
        self.assertEqual(_run(good, "c2.ts", rules), ())
        self.assertEqual([entry.category for entry in _run(bad, "c.js", rules)], ["empty-catch"])

    def test_swift_empty_catch_and_handled_catch(self) -> None:
        rules = _rules_of("llm02_errors")
        bad = "func load() {\n    do {\n        try read()\n    } catch {\n    }\n}\n"
        handled = "func load() {\n    do {\n        try read()\n    } catch {\n        report(error)\n    }\n}\n"
        self.assertEqual(_keys(_run(bad, "load.swift", rules)), [(4, "LLM-02", "empty-catch")])
        self.assertEqual(_run(handled, "load.swift", rules), ())

    def test_rust_unwrap_and_default_fallback_skip_cfg_test_and_test_paths(self) -> None:
        rules = _rules_of("llm02_errors")
        source = (
            "fn load(value: Option<i32>, text: &str) -> i32 {\n"
            "    let first = value.unwrap();\n"
            "    let second = text.parse::<i32>().unwrap_or_default();\n"
            "    first + second + value.unwrap_or(0)\n"
            "}\n\n"
            "#[cfg(test)]\n"
            "mod tests {\n"
            "    fn probe() -> i32 {\n"
            "        Some(1).unwrap()\n"
            "    }\n"
            "}\n"
        )
        got = _run(source, "src/lib.rs", rules)
        self.assertEqual(
            _keys(got), [(2, "LLM-02", "panic-unwrap"), (3, "LLM-02", "default-fallback")]
        )
        self.assertEqual(got[0].confidence, "structural")
        self.assertEqual(got[1].confidence, "review-candidate")
        self.assertEqual(_run(source, "tests/lib_test.rs", rules), ())

    def test_waiver_suppresses_llm02_category(self) -> None:
        rules = _rules_of("llm02_errors")
        waived = (
            '# topdown-ignore(LLM-02/empty-catch, reason="best effort probe")\n'
            "def probe() -> None:\n"
            "    try:\n"
            "        go()\n"
            "    except Exception:\n"
            "        pass\n"
        )
        self.assertEqual(_run(waived, "probe.py", rules), ())


class Llm03NamesTests(unittest.TestCase):
    def test_python_vague_and_single_char_params_locals_and_loops(self) -> None:
        rules = _rules_of("llm03_names")
        bad_param = (
            "def process(data: int) -> int:\n    temp = data + 1\n"
            + "    _ = 0\n" * 16
            + "    return temp\n"
        )
        bad_loop = (
            "def list_names(names: list[str]) -> list[str]:\n"
            "    lines: list[str] = []\n"
            "    for q, n in enumerate(names):\n"
            '        lines.append(f"{q}: {n}")\n'
            "    return lines\n"
        )
        self.assertEqual(
            _keys(_run(bad_param, "v1.py", rules)),
            [(1, "LLM-03", "vague-name"), (2, "LLM-03", "vague-name")],
        )
        self.assertEqual(
            _keys(_run(bad_loop, "sc1.py", rules)),
            [(3, "LLM-03", "single-char"), (3, "LLM-03", "single-char")],
        )
        self.assertEqual(
            _keys(_run("def square(q: int) -> int:\n    return q * q\n", "sc2.py", rules)),
            [(1, "LLM-03", "single-char")],
        )

    def test_python_false_positives_comprehension_vague_underscore_self(self) -> None:
        rules = _rules_of("llm03_names")
        ok_comp = (
            "def double_values(amounts: list[int]) -> list[int]:\n"
            "    return [item * 2 for item in amounts]\n"
        )
        good_discard = (
            "def repeat_count(times: int) -> int:\n"
            "    total = 0\n"
            "    for _ in range(times):\n"
            "        total += 1\n"
            "    return total\n"
        )
        method = (
            "class Box:\n"
            "    def grow(self, amount: int) -> int:\n"
            "        self.data = amount\n"
            "        return self.data\n"
            "    @classmethod\n"
            "    def make(cls, amount: int) -> int:\n"
            "        return amount\n"
        )
        comp_single = "def pairs(rows: list[int]) -> list[int]:\n    return [n for n in rows]\n"
        for source in (ok_comp, good_discard, method):
            self.assertEqual(_run(source, "ok.py", rules), ())
        self.assertEqual(_keys(_run(comp_single, "c.py", rules)), [(2, "LLM-03", "single-char")])

    def test_typescript_params_destructuring_and_locals(self) -> None:
        rules = _rules_of("llm03_names")
        source = (
            "export function build(data: number, {info, name}: Opts, ...rest: number[]): number {\n"
            "  const result = data + 1;\n"
            "  const [ok, err] = pair;\n"
            "  for (const v of rest) { total(v); }\n" + "  void 0;\n" * 16 + "  return result;\n"
            "}\n"
        )
        got = _run(source, "build.ts", rules)
        self.assertEqual(
            [(entry.line, entry.category) for entry in got],
            [(1, "vague-name"), (1, "vague-name"), (2, "vague-name"), (4, "single-char")],
        )
        self.assertEqual(
            _run(
                "export function ok(_: number, count: number): number {\n  return count;\n}\n",
                "ok.ts",
                rules,
            ),
            (),
        )
        arrow = (
            "export const double = (value: number) => {\n"
            "  return [value].map(q => {\n"
            "    const doubled = q * 2;\n"
            "    return doubled;\n"
            "  });\n"
            "};\n"
        )
        self.assertEqual(_keys(_run(arrow, "arrow.ts", rules)), [(2, "LLM-03", "single-char")])

    def test_typescript_module_scope_callbacks_and_type_only_signatures(self) -> None:
        rules = _rules_of("llm03_names")
        top_callback = (
            "const matched = entries.filter((q) => {\n"
            '  const hit = q.value === "search";\n'
            "  return hit;\n"
            "});\n"
        )
        self.assertEqual(
            _keys(_run(top_callback, "cb_top.ts", rules)), [(1, "LLM-03", "single-char")]
        )
        bare_param = (
            "const names = rows.map(row => row.name);"
            + "\n"
            + "const firsts = rows.map(q => {\n"
            + "  const hit = q;\n"
            + "  return hit;\n"
            + "});\n"
        )
        self.assertEqual(_keys(_run(bare_param, "bare.ts", rules)), [(2, "LLM-03", "single-char")])
        self.assertEqual(
            _run("const labels = rows.map((row) => row.label);" + "\n", "ok.ts", rules), ()
        )
        type_only = (
            "export type Mapper = (e: string) => number;" + "\n"
            "export interface Lookup { (x: number): string; }" + "\n"
        )
        self.assertEqual(_run(type_only, "types.ts", rules), ())

    def test_rust_self_exempt_and_go_receiver_flagged(self) -> None:
        rules = _rules_of("llm03_names")
        rust = (
            "impl Worker {\n"
            "    fn run(&self, data: i32) -> i32 {\n"
            "        let (left, q) = (data, 1);\n"
            + "        let _ = 0;\n"
            * 16
            + "        left + q\n"
            "    }\n"
            "}\n"
        )
        go = (
            "package sample\n\n"
            "func (s *Server) Handle(info string) string {\n"
            "    temp := info\n" + "    _ = 0\n" * 16 + "    return temp\n"
            "}\n"
        )
        self.assertEqual(
            _keys(_run(rust, "w.rs", rules)),
            [(2, "LLM-03", "vague-name"), (3, "LLM-03", "single-char")],
        )
        self.assertEqual(
            _keys(_run(go, "srv.go", rules)),
            [
                (3, "LLM-03", "single-char"),
                (3, "LLM-03", "vague-name"),
                (4, "LLM-03", "vague-name"),
            ],
        )

    def test_swift_params_and_locals(self) -> None:
        rules = _rules_of("llm03_names")
        source = (
            "func build(_ data: Int, count: Int) -> Int {\n"
            "    let result = data + count\n" + "    _ = 0\n" * 16 + "    return result\n"
            "}\n"
        )
        self.assertEqual(
            _keys(_run(source, "b.swift", rules)),
            [(1, "LLM-03", "vague-name"), (2, "LLM-03", "vague-name")],
        )

    def test_category_toggle_and_waiver(self) -> None:
        rules = _rules_of("llm03_names")
        cfg, err = load_config_from_toml('[rules]\n"LLM-03/single-char" = false\n', "/repo")
        self.assertIsNone(err)
        parsed = build_parsed_file(
            "def f(x: int, data: int) -> int:\n" + "    _ = 0\n" * 16 + "    return x\n",
            "a.py",
            "/a.py",
        )
        got = evaluate_parsed_file(parsed, cfg, block_rules=rules)
        self.assertEqual(_keys(got), [(1, "LLM-03", "vague-name")])
        waived = '# topdown-ignore(LLM-03, reason="math notation for tests")\ndef f(q: int) -> int:\n    return q\n'
        self.assertEqual(_run(waived, "a.py", rules), ())


class Llm07TestBranchingTests(unittest.TestCase):
    def test_python_env_marker_and_sys_modules_checks(self) -> None:
        rules = _rules_of("llm07_tests")
        prod_pytest = (
            "import os\n\n"
            "def send_email(address: str) -> str:\n"
            '    if os.getenv("PYTEST_CURRENT_TEST"):\n'
            '        return "stub"\n'
            "    return address\n"
        )
        prod_unittest = (
            "import sys\n\n"
            "def send_email(address: str) -> str:\n"
            '    if "unittest" in sys.modules:\n'
            '        return "stub"\n'
            "    return address\n"
        )
        negated = prod_unittest.replace(" in ", " not in ")
        unrelated = 'def f(values: list[str]) -> bool:\n    return "unittest" in values\n'
        expected = [(4, "LLM-07", "test-branching")]
        self.assertEqual(_keys(_run(prod_pytest, "src/mailer.py", rules)), expected)
        self.assertEqual(_keys(_run(prod_unittest, "src/mailer.py", rules)), expected)
        self.assertEqual(_keys(_run(negated, "src/mailer.py", rules)), expected)
        self.assertEqual(_run(prod_pytest, "tests/test_mailer.py", rules), ())
        self.assertEqual(_run(unrelated, "src/util.py", rules), ())
        self.assertIn("PYTEST_CURRENT_TEST", _run(prod_pytest, "src/mailer.py", rules)[0].message)

    def test_typescript_node_env_vitest_jest_and_globals(self) -> None:
        rules = _rules_of("llm07_tests")
        prod = (
            "export function sendEmail(address: string): string {\n"
            '  if (process.env.NODE_ENV === "test" || process.env.VITEST) {\n'
            '    return "stub";\n'
            "  }\n"
            '  if (typeof jest !== "undefined") {\n'
            "    return address;\n"
            "  }\n"
            "  return process.env.JEST_WORKER_ID ?? address;\n"
            "}\n"
        )
        got = _run(prod, "src/mailer.ts", rules)
        self.assertEqual([entry.line for entry in got], [2, 2, 5, 8])
        self.assertEqual(_run(prod, "src/__tests__/mailer.test.ts", rules), ())
        benign = (
            "export function mode(): string {\n"
            '  return process.env.NODE_ENV === "production" ? "p" : "d";\n'
            "}\n"
        )
        self.assertEqual(_run(benign, "src/mode.ts", rules), ())

    def test_rust_cfg_macro_and_inline_cfg_attribute_in_runtime_code(self) -> None:
        rules = _rules_of("llm07_tests")
        source = (
            "fn send(address: &str) -> String {\n"
            "    if cfg!(test) {\n"
            '        return String::from("stub");\n'
            "    }\n"
            "    #[cfg(test)]\n"
            "    let extra = 1;\n"
            "    address.to_string()\n"
            "}\n\n"
            "#[cfg(test)]\n"
            "mod tests {\n"
            "    fn probe() -> bool {\n"
            "        cfg!(test)\n"
            "    }\n"
            "}\n"
        )
        got = _run(source, "src/lib.rs", rules)
        self.assertEqual([entry.line for entry in got], [2, 5])
        self.assertEqual(_run(source, "tests/lib_test.rs", rules), ())

    def test_module_level_marker_constants_are_not_runtime_branching(self) -> None:
        rules = _rules_of("llm07_tests")
        source = 'MARKERS = frozenset({"PYTEST_CURRENT_TEST"})\n'
        self.assertEqual(_run(source, "src/markers.py", rules), ())


class Canon03ArityTests(unittest.TestCase):
    def test_python_positional_and_total_limits_with_keyword_only(self) -> None:
        rules = _rules_of("canon03_arity")
        bad_pos = "def fn_bad(a: int, b: int, c: int, d: int, e: int) -> int:\n    return a + b + c + d + e\n"
        good_kw = (
            "def fn_good(first: int, second: int, third: int, *, fourth: int, fifth: int) -> int:\n"
            "    return first + second + third + fourth + fifth\n"
        )
        # Keyword-only params count toward neither limit; one finding per function (R3).
        bad_total = (
            "def fn_many(a: int, b: int, c: int, d: int, e: int, *, f: int, g: int) -> int:\n"
            "    return a + b + c + d + e + f + g\n"
        )
        kw_only_many = (
            "def fn_kw(a: int, b: int, *, c: int, d: int, e: int, f: int, g: int) -> int:\n"
            "    return a + b + c + d + e + f + g\n"
        )
        self.assertEqual(_run(kw_only_many, "p4.py", rules), ())
        self.assertEqual(_keys(_run(bad_pos, "p1.py", rules)), [(1, "CANON-03", "arity")])
        self.assertEqual(_run(good_kw, "p2.py", rules), ())
        got = _run(bad_total, "p3.py", rules)
        self.assertEqual(_keys(got), [(1, "CANON-03", "arity")])
        self.assertIn("5 positional args (max 4)", got[0].message)
        self.assertEqual(got[0].confidence, "structural")
        self.assertIn(adapter_for("python").arity_remedy, got[0].message)
        self.assertNotIn("topdown-ignore", got[0].message)

    def test_python_self_cls_kwargs_and_splat_do_not_count(self) -> None:
        rules = _rules_of("canon03_arity")
        method = (
            "class Box:\n"
            "    def grow(self, first: int, second: int, third: int, **extras: int) -> int:\n"
            "        return first + second + third\n"
            "    @classmethod\n"
            "    def make(cls, first: int, second: int, third: int, /) -> int:\n"
            "        return first\n"
        )
        self.assertEqual(_run(method, "box.py", rules), ())
        too_many = method.replace(
            "third: int, **extras", "third: int, fourth: int, fifth: int, **extras"
        )
        self.assertEqual(_keys(_run(too_many, "box.py", rules)), [(2, "CANON-03", "arity")])
        splat = (
            "def run(first: int, second: int, *args: int, third: int, fourth: int) -> int:\n"
            "    return first\n"
        )
        self.assertEqual(_run(splat, "splat.py", rules), ())

    def test_cli_command_decorators_exempt_framework_surface(self) -> None:
        rules = _rules_of("canon03_arity")
        params = ", ".join(f"p{i}: int" for i in range(11))
        for decorator in (
            "@app.command()",
            "@app.command",
            '@app.command("run")',
            "@app.callback()",
            "@cli.group()",
            "@click.command()",
            "@click.group",
            '@click.option("--x")',
        ):
            source = f"{decorator}\ndef cmd({params}) -> int:\n    return p0\n"
            self.assertEqual(_run(source, "cli.py", rules), (), decorator)
        bare = f"def cmd({params}) -> int:\n    return p0\n"
        self.assertEqual(
            [(v.rule, v.category) for v in _run(bare, "plain.py", rules)],
            [("CANON-03", "arity")],
        )
        unrelated = f"@functools.cache\ndef cmd({params}) -> int:\n    return p0\n"
        self.assertEqual(len(_run(unrelated, "other.py", rules)), 1)
        pass_context = f"@click.pass_context\ndef cmd({params}) -> int:\n    return p0\n"
        self.assertEqual(len(_run(pass_context, "cli.py", rules)), 1)
        pass_context = f"@click.pass_context\ndef cmd({params}) -> int:\n    return p0\n"
        self.assertEqual(len(_run(pass_context, "cli.py", rules)), 1)
        stacked = f"@staticmethod\n@app.command()\ndef cmd({params}) -> int:\n    return p0\n"
        self.assertEqual(_run(stacked, "stack.py", rules), ())

    def test_waiver_is_category_scoped(self) -> None:
        rules = _rules_of("canon03_arity")
        waived = (
            '# topdown-ignore(CANON-03/arity, reason="fixed external callback")\n'
            "def external_cb(first: int, second: int, third: int, fourth: int, fifth: int) -> int:\n"
            "    return first\n"
        )
        self.assertEqual(_run(waived, "cb.py", rules), ())
        other = waived.replace("CANON-03/arity", "CANON-03/tuple-width")
        self.assertEqual([entry.category for entry in _run(other, "cb.py", rules)], ["arity"])

    def test_typescript_destructured_options_count_as_one(self) -> None:
        rules = _rules_of("canon03_arity")
        bad = (
            "export function build(a: number, b: number, c: number, d: number, e: number): number {\n"
            "  return a;\n}\n"
        )
        options = "export function build(a: number, b: number, { c, d }: Opts): number {\n  return a;\n}\n"
        this_param = (
            "export function build(this: Ctx, a: number, b: number, c: number): number {\n"
            "  return a;\n}\n"
        )
        self.assertEqual(_keys(_run(bad, "b.ts", rules)), [(1, "CANON-03", "arity")])
        self.assertEqual(_run(options, "o.ts", rules), ())
        self.assertEqual(_run(this_param, "t.ts", rules), ())

    def test_rust_swift_go_parameter_counts(self) -> None:
        rules = _rules_of("canon03_arity")
        rust = (
            "impl A {\n"
            "    fn run(&self, a: i32, b: i32, c: i32) -> i32 { a }\n"
            "    fn big(a: i32, b: i32, c: i32, d: i32, e: i32) -> i32 { a }\n"
            "}\n"
        )
        swift = (
            "func build(_ a: Int, _ b: Int, _ c: Int, _ d: Int, _ e: Int) -> Int { a }\n"
            "func ok(a: Int, b: Int, c: Int) -> Int { a }\n"
        )
        go = (
            "package s\n\nfunc (r *R) Run(a, b int, c, d, e string) {}\nfunc Fine(a, b, c int) {}\n"
        )
        self.assertEqual(_keys(_run(rust, "a.rs", rules)), [(3, "CANON-03", "arity")])
        self.assertEqual(_keys(_run(swift, "b.swift", rules)), [(1, "CANON-03", "arity")])
        self.assertEqual(_keys(_run(go, "c.go", rules)), [(3, "CANON-03", "arity")])


class Canon03StateTests(unittest.TestCase):
    def test_python_class_function_and_waiver_cases(self) -> None:
        rules = _rules_of("canon03_state")
        bad_dataclass = (
            "from dataclasses import dataclass\n\n"
            "@dataclass(frozen=True)\n"
            "class FetchState:\n"
            "    is_loading: bool = False\n"
            "    is_error: bool = False\n"
        )
        bad_params = (
            "def render_badge(*, is_pending: bool, is_completed: bool) -> str:\n"
            '    return "done" if is_completed else "wait"\n'
        )
        self.assertEqual(
            _keys(_run(bad_dataclass, "state.py", rules)), [(4, "CANON-03", "state-candidate")]
        )
        got = _run(bad_params, "view.py", rules)
        self.assertEqual(_keys(got), [(1, "CANON-03", "state-candidate")])
        self.assertEqual(got[0].confidence, "review-candidate")
        self.assertIn("render_badge", got[0].message)
        self.assertIn("mutually exclusive", got[0].message)
        self.assertIn("orthogonal", got[0].message)
        suppressed = (
            '# topdown-ignore(CANON-03, reason="external wire format")\n'
            "class WireState:\n"
            "    is_loading: bool = False\n"
            "    is_error: bool = False\n"
        )
        stacked = (
            "from dataclasses import dataclass\n\n"
            "@dataclass(frozen=True)\n"
            '# topdown-ignore(CANON-03, reason="legacy schema for tests")\n'
            "class LegacyState:\n"
            "    is_loading: bool = False\n"
            "    is_error: bool = False\n"
        )
        above_decorator = (
            "from dataclasses import dataclass\n\n"
            '# topdown-ignore(CANON-03, reason="legacy schema for tests")\n'
            "@dataclass(frozen=True)\n"
            "class LegacyState:\n"
            "    is_loading: bool = False\n"
            "    is_error: bool = False\n"
        )
        for source in (suppressed, stacked, above_decorator):
            self.assertEqual(_run(source, "w.py", rules), ())

    def test_python_false_positives_and_self_attribute_scoping(self) -> None:
        rules = _rules_of("canon03_state")
        orthogonal = (
            "class Account:\n"
            "    is_active: bool = True\n"
            "    is_verified: bool = False\n"
            "    is_loading: bool = False\n"
        )
        counts = (
            "from dataclasses import dataclass\n\n"
            "@dataclass(frozen=True)\n"
            "class QueueCounts:\n"
            "    pending: int = 0\n"
            "    failed: int = 0\n"
            "    succeeded: int = 0\n\n"
            "def format_counts(pending: int, failed: int) -> str:\n"
            '    return f"{pending}/{failed}"\n'
        )
        nested = (
            "class Outer:\n"
            "    def __init__(self) -> None:\n"
            "        self.is_loading = False\n"
            "    class Inner:\n"
            "        def __init__(self) -> None:\n"
            "            self.is_error = False\n"
        )
        int_literal = (
            "class NumericFlags:\n"
            "    def __init__(self) -> None:\n"
            "        self.is_loading = 1\n"
            "        self.is_error = 0\n"
        )
        bare_non_literal = (
            "class QueueMetrics:\n"
            "    def __init__(self, count: int, items: list[str]) -> None:\n"
            "        self.loading = count\n"
            "        self.pending = len(items)\n"
        )
        for source in (orthogonal, counts, nested, int_literal, bare_non_literal):
            self.assertEqual(_run(source, "ok.py", rules), ())

    def test_python_init_locals_defaults_and_non_literal_self_assignments(self) -> None:
        rules = _rules_of("canon03_state")
        init_and_locals = (
            "class FetchController:\n"
            "    def __init__(self) -> None:\n"
            "        self.is_loading = False\n"
            "        self.is_error = False\n\n"
            "def run_request() -> bool:\n"
            "    is_loading = True\n"
            "    is_error = False\n"
            "    return is_loading or is_error\n"
        )
        branch_locals = (
            "def run_sync(should_run: bool, loading=False) -> bool:\n"
            "    if should_run:\n"
            "        is_error = True\n"
            "        return is_error\n"
            "    return loading\n"
        )
        non_literal = (
            "class SyncWorker:\n"
            "    def __init__(self, loading: bool, err: str) -> None:\n"
            "        self.is_loading = loading\n"
            "        self.has_error = bool(err)\n"
        )
        waived = (
            '# topdown-ignore(CANON-03/state-candidate, reason="orthogonal facts for tests")\n'
            "def collect_facts(first: int) -> int:\n"
            "    is_loading = True\n"
            "    has_error = False\n"
            "    return first if (is_loading or has_error) else 0\n"
        )
        self.assertEqual([entry.line for entry in _run(init_and_locals, "i.py", rules)], [1, 6])
        self.assertEqual([entry.line for entry in _run(branch_locals, "b.py", rules)], [1])
        self.assertEqual([entry.line for entry in _run(non_literal, "n.py", rules)], [1])
        self.assertEqual(_run(waived, "w.py", rules), ())

    def test_typescript_interface_class_hook_and_orthogonal_cases(self) -> None:
        rules = _rules_of("canon03_state")
        bad_interface = (
            "export interface QueryState {\n"
            "  readonly isLoading: boolean;\n"
            "  readonly isError: boolean;\n"
            "}\n"
        )
        svelte_store = (
            "class CheckoutStore {\n"
            "  isSubmitting = $state(false);\n"
            "  isSuccess = $state(false);\n"
            "}\n"
        )
        hook = (
            "export function useRequest(cond: boolean) {\n"
            "  const [is_loading, setLoading] = useState(false);\n"
            "  if (cond) {\n"
            "    const [hasError, setHasError] = useState(false);\n"
            "    return { is_loading, hasError, setLoading, setHasError };\n"
            "  }\n"
            "  return { is_loading, hasError: false, setLoading, setHasError: setLoading };\n"
            "}\n"
        )
        suppressed = '// topdown-ignore(CANON-03, reason="legacy API payload")\n' + bad_interface
        orthogonal = (
            "export interface Merchant {\n"
            "  readonly isActive: boolean;\n"
            "  readonly isCleared: boolean;\n"
            "  readonly isLoading: boolean;\n"
            "}\n"
            "export interface OtherView {\n"
            "  readonly isError: boolean;\n"
            "}\n"
            "export class OrderController {\n"
            "  setLoading(isLoading: boolean): boolean {\n"
            "    return isLoading;\n"
            "  }\n"
            "  setError(isError: boolean): boolean {\n"
            "    return isError;\n"
            "  }\n"
            "}\n"
        )
        outer_class = (
            "export class OrderStore {\n"
            "  isLoading = false;\n"
            "  isError = false;\n"
            '  // topdown-ignore(CANON-03, reason="method only for tests")\n'
            "  compute(a: number): number {\n"
            "    return a;\n"
            "  }\n"
            "}\n"
        )
        self.assertEqual([entry.line for entry in _run(bad_interface, "state.ts", rules)], [1])
        self.assertEqual(
            [entry.line for entry in _run(svelte_store, "store.svelte.ts", rules)], [1]
        )
        self.assertEqual([entry.line for entry in _run(hook, "hook.ts", rules)], [1])
        got_outer = [
            entry for entry in _run(outer_class, "outer.ts", rules) if entry.rule == "CANON-03"
        ]
        self.assertEqual([entry.line for entry in got_outer], [1])
        self.assertEqual(_run(suppressed, "legacy.ts", rules), ())
        self.assertEqual(_run(orthogonal, "merchant.ts", rules), ())

    def test_svelte_script_state_runes_rust_struct_swift_and_go(self) -> None:
        rules = _rules_of("canon03_state")
        svelte = (
            '<script lang="ts">\n'
            "  let isLoading = $state(false);\n"
            "  let isError = $state(false);\n"
            "</script>\n"
            "<p>{isLoading}</p>\n"
        )
        rust = "struct Req {\n    is_loading: bool,\n    is_error: bool,\n    retries: u32,\n}\n"
        rust_orthogonal = "struct Req {\n    is_loading: bool,\n    is_active: bool,\n}\n"
        swift = "struct S {\n    var isLoading: Bool = false\n    var isError = true\n}\n"
        go = "package s\n\ntype S struct {\n    isLoading bool\n    isError bool\n}\n"
        self.assertEqual([entry.line for entry in _run(svelte, "A.svelte", rules)], [2])
        self.assertEqual([entry.line for entry in _run(rust, "a.rs", rules)], [1])
        self.assertEqual(_run(rust_orthogonal, "a.rs", rules), ())
        self.assertEqual([entry.line for entry in _run(swift, "a.swift", rules)], [1])
        self.assertEqual([entry.line for entry in _run(go, "a.go", rules)], [3])


class Canon03TypesTests(unittest.TestCase):
    def test_python_generic_depth_and_tuple_width_oracle(self) -> None:
        rules = _rules_of("canon03_types")
        bad = (
            "from typing import Optional\n\n"
            "def deep_return(\n"
            "    matrix: dict[str, dict[str, list[set[int]]]],\n"
            ") -> dict[tuple[tuple[str, list[int]], tuple[str, int]], int]:\n"
            "    state: tuple[int, int, int, int, bool, list[str]] = (1, 2, 3, 4, True, [])\n"
            "    return {}\n\n"
            "def wide_return() -> tuple[str, int, bool, float]:\n"
            "    return ('a', 1, True, 2.0)\n\n"
            '# topdown-ignore(CANON-03, reason="external wire format")\n'
            "def suppressed_wide() -> tuple[str, int, bool, float]:\n"
            "    return ('a', 1, True, 2.0)\n"
        )
        got = _run(bad, "types.py", rules)
        self.assertEqual(len(got), 4, msg=str(got))
        self.assertTrue(any("nesting depth 4" in entry.message for entry in got))
        self.assertTrue(any("6 elements" in entry.message for entry in got))
        self.assertTrue(any("4 elements" in entry.message for entry in got))
        self.assertTrue(all(entry.confidence == "structural" for entry in got))
        good = (
            "from typing import Callable, Optional, TypeAlias\n\n"
            "DeepMap = dict[tuple[tuple[str, int], tuple[str, int]], int]\n"
            "WideRow: TypeAlias = tuple[int, int, int, int]\n"
            "type Pep695Wide = tuple[int, int, int, int]\n\n"
            "def clean_signatures(\n"
            "    grouped: dict[str, list[int]],\n"
            "    pairs: list[tuple[str, int]],\n"
            "    callback: Callable[[int, str], bool],\n"
            ") -> Optional[dict[str, list[int]]]:\n"
            "    maybe: dict[str, list[int]] | None = None\n"
            "    variadic: tuple[str, ...] = ('a', 'b')\n"
            "    triple: tuple[str, int, bool] = ('a', 1, True)\n"
            "    return maybe\n"
        )
        self.assertEqual(_run(good, "clean_types.py", rules), ())

    def test_python_categories_lines_and_category_scoped_waivers(self) -> None:
        rules = _rules_of("canon03_types")
        source = (
            "def build_report(matrix: dict[str, dict[str, list[set[int]]]]) -> tuple[str, int, bool, float]:\n"
            "    return ('ok', len(matrix), True, 1.0)\n"
        )
        self.assertEqual(
            _keys(_run(source, "types_cat.py", rules)),
            [(1, "CANON-03", "generic-depth"), (1, "CANON-03", "tuple-width")],
        )
        waived = (
            '# topdown-ignore(CANON-03/tuple-width, reason="wire tuple for tests")\n'
            "def keep_deep(matrix: dict[str, dict[str, list[set[int]]]]) -> tuple[int, int, int, int]:\n"
            "    return (1, 2, 3, 4)\n"
        )
        self.assertEqual(_keys(_run(waived, "w.py", rules)), [(2, "CANON-03", "generic-depth")])
        cfg, err = load_config_from_toml('[rules]\n"CANON-03/tuple-width" = false\n', "/repo")
        self.assertIsNone(err)
        parsed = build_parsed_file(source, "t.py", "/t.py")
        only_depth = evaluate_parsed_file(parsed, cfg, block_rules=rules)
        self.assertEqual(_keys(only_depth), [(1, "CANON-03", "generic-depth")])

    def test_multi_language_type_complexity_counts(self) -> None:
        rules = _rules_of("canon03_types")
        samples = (
            (
                "types.ts",
                "type DeepAlias = Record<string, Map<string, Array<number>>>;\n\n"
                "export function badFn(matrix: Record<string, Map<string, Array<Set<number>>>>): [number, number, number, number] {\n"
                "  return [1, 2, 3, 4];\n"
                "}\n\n"
                "export async function cleanFn(items: Record<string, number[]>): Promise<Readonly<Record<string, number[]>>> {\n"
                "  const castVal = items as [number, number, number, number];\n"
                "  return items;\n"
                "}\n",
                2,
            ),
            (
                "types.rs",
                "type WideAlias = (i32, i32, i32, i32);\n\n"
                "pub fn bad_fn(matrix: HashMap<String, Vec<Vec<Vec<i32>>>>) -> (i32, i32, i32, i32) {\n"
                "    (1, 2, 3, 4)\n"
                "}\n\n"
                "pub fn clean_fn(items: Result<Option<Vec<i32>>, String>) -> Option<Vec<i32>> {\n"
                "    None\n"
                "}\n",
                2,
            ),
            (
                "types.swift",
                "typealias WideAlias = (Int, Int, Int, Int)\n\n"
                "func badFn(matrix: Dictionary<String, Array<Array<Array<Int>>>>) -> (Int, Int, Int, Int) {\n"
                "    return (1, 2, 3, 4)\n"
                "}\n\n"
                "func cleanFn(items: [String: [Int]]?) -> Dictionary<String, Array<()>> {\n"
                "    let built = Dictionary<String, Array<Array<Int>>>()\n"
                "    return [:]\n"
                "}\n",
                2,
            ),
            (
                "types.go",
                "package sample\n\n"
                "type DeepAlias = map[string]map[string][]int\n\n"
                "func badFn(matrix map[string]map[string][][]int) [][][][]int {\n"
                "    return nil\n"
                "}\n\n"
                "func cleanFn(items map[string][]int) []int {\n"
                "    _ = [2][2][2]int{}\n"
                "    return nil\n"
                "}\n",
                2,
            ),
        )
        for filename, code, expected in samples:
            got = _run(code, filename, rules)
            self.assertEqual(len(got), expected, msg=f"{filename}: {got}")
        ts_only = _run(samples[0][1], "types.ts", rules)
        self.assertEqual(
            [(entry.line, entry.category) for entry in ts_only],
            [(3, "generic-depth"), (3, "tuple-width")],
        )

    def test_type_laundering_chained_casts_in_typescript_and_svelte(self) -> None:
        rules = _rules_of("canon03_types")
        ts_src = (
            "export function decode(raw: unknown): number {\n"
            "  const a = raw as unknown as number;\n"
            "  const b = <number><any>raw;\n"
            "  const c = raw as number;\n"
            "  const tuple = [1, 2] as const;\n"
            "  return a + b + c + tuple[0];\n"
            "}\n"
        )
        got = _run(ts_src, "src/decode.ts", rules)
        self.assertEqual(
            _keys(got), [(2, "CANON-03", "type-laundering"), (3, "CANON-03", "type-laundering")]
        )
        self.assertEqual(got[0].confidence, "structural")
        svelte = (
            '<script lang="ts">\n'
            "  export function parseItem(raw: unknown): number {\n"
            "    const first = (raw as unknown) as number;\n"
            "    const second = raw as unknown as any as number;\n"
            "    return first + second;\n"
            "  }\n"
            "</script>\n"
        )
        self.assertEqual([entry.line for entry in _run(svelte, "src/Item.svelte", rules)], [3, 4])
        python_src = "def f(raw: object) -> int:\n    return raw  # as unknown as int\n"
        self.assertEqual(_run(python_src, "p.py", rules), ())

    def test_typescript_labeled_tuple_elements_are_named_not_anonymous(self) -> None:
        rules = _rules_of("canon03_types")
        named = (
            "export function span(range: [start: number, end: number, unit: string, live: boolean])"
            ": [start: number, end: number, unit: string, live: boolean] {\n"
            "  return range;\n"
            "}\n"
        )
        self.assertEqual(_run(named, "src/span.ts", rules), ())
        anonymous = (
            "export function pair(): [number, number, number, number] {\n"
            "  return [1, 2, 3, 4];\n"
            "}\n"
        )
        self.assertEqual(
            _keys(_run(anonymous, "src/pair.ts", rules)), [(1, "CANON-03", "tuple-width")]
        )


class Canon03EscapeBagTests(unittest.TestCase):
    def test_python_flags_any_bare_dict_and_dict_any_but_allows_object_values(self) -> None:
        rules = _rules_of("canon03_escape")
        source = (
            "from typing import Any\n\n"
            "def a(payload: dict) -> int:\n    return 1\n\n"
            "def b(payload: dict[str, Any]) -> int:\n    return 1\n\n"
            "def c(payload: Any) -> int:\n    return 1\n\n"
            "def d() -> dict[str, Any]:\n    return {}\n\n"
            "def e(payload: dict[str, object], node: TreeSitterNode) -> dict[str, object]:\n    return payload\n\n"
            "def f(payload: Mapping[str, Any]) -> int:\n    return 1\n"
        )
        got = _run(source, "src/api.py", rules)
        self.assertEqual(
            _keys(got),
            [
                (3, "CANON-03", "escape-bag"),
                (6, "CANON-03", "escape-bag"),
                (9, "CANON-03", "escape-bag"),
                (12, "CANON-03", "escape-bag"),
                (18, "CANON-03", "escape-bag"),
            ],
        )
        self.assertEqual(got[0].confidence, "structural")
        self.assertIn("escape bag", got[0].message)
        self.assertEqual(_run(source, "tests/test_api.py", rules), ())

    def test_python_exempts_overload_stubs_dataclass_fields_and_waived_decoders(self) -> None:
        rules = _rules_of("canon03_escape")
        overloads = (
            "from typing import Any, overload\n\n"
            "@overload\ndef parse(raw: Any) -> int: ...\n"
            "@overload\ndef parse(raw: str) -> str: ...\n"
            "def parse(raw: object) -> object:\n    return raw\n"
        )
        fields = (
            "from dataclasses import dataclass\nfrom typing import Any, NamedTuple\n\n"
            "@dataclass(frozen=True)\nclass Envelope:\n    payload: dict[str, Any]\n\n"
            "class Row(NamedTuple):\n    extras: dict\n"
        )
        waived = (
            "from typing import Any\n\n"
            '# topdown-ignore(CANON-03/escape-bag, reason="boundary JSON decoder")\n'
            "def decode(raw: str) -> dict[str, Any]:\n    return {}\n"
        )
        for source in (overloads, fields, waived):
            self.assertEqual(_run(source, "src/ok.py", rules), ())

    def test_typescript_any_record_unknown_and_index_signature(self) -> None:
        rules = _rules_of("canon03_escape")
        source = (
            "export function a(x: any): void {}\n"
            "export function b(x: Record<string, unknown>): void {}\n"
            "export function c(x: { [key: string]: any }): void {}\n"
            "export function d(x: unknown, y: Record<string, number>): Promise<void> {}\n"
            "export function e(): any { return 1; }\n"
        )
        # Line 2 (`Record<string, unknown>`) is the typed alternative (T3a), so it is no longer flagged.
        self.assertEqual([entry.line for entry in _run(source, "src/api.ts", rules)], [1, 3, 5])

    def test_rust_go_swift_escape_bags(self) -> None:
        rules = _rules_of("canon03_escape")
        rust = (
            "use serde_json::Value;\n"
            "fn a(v: serde_json::Value) {}\n"
            "fn b(v: Value) -> i32 { 1 }\n"
            "fn c(v: i32) {}\n"
        )
        go = (
            "package s\n\n"
            "func A(m map[string]any) {}\n"
            "func B(m map[string]interface{}) {}\n"
            "func C(v interface{}) any { return v }\n"
            "func D(m map[string]int) {}\n"
        )
        swift = (
            "func a(payload: [String: Any]) {}\n"
            "func b(payload: [String: Int]) -> [String: Any] { [:] }\n"
        )
        # Rust serde_json::Value is a typed dynamic-data sum, not type erasure (ruling S1): no finding.
        self.assertEqual([entry.line for entry in _run(rust, "a.rs", rules)], [])
        # Line 5 has an `any` parameter and an `any` return type: one finding for the line.
        self.assertEqual([entry.line for entry in _run(go, "a.go", rules)], [3, 4, 5])
        self.assertEqual([entry.line for entry in _run(swift, "a.swift", rules)], [1, 2])


class LegacyOracleExtrasTests(unittest.TestCase):
    """Rust/TS/Python edge cases ported from the legacy Tier-1 suites."""

    def test_rust_same_line_scoped_waiver_expect_and_cfg_test_module(self) -> None:
        rules = _rules_of("llm02_errors")
        same_line = (
            "fn combine(first: &str, second: Option<i64>) -> i64 {\n"
            "    let sum = first.parse::<i64>().unwrap_or_default() + second.unwrap();\n"
            "    sum\n"
            "}\n"
        )
        self.assertEqual(
            _keys(_run(same_line, "same_line.rs", rules)),
            [(2, "LLM-02", "default-fallback"), (2, "LLM-02", "panic-unwrap")],
        )
        scoped_waiver = (
            "fn load_items(first: &str, second: Option<i64>) -> i64 {\n"
            '    // topdown-ignore(LLM-02/default-fallback, reason="deliberate empty Option contract")\n'
            "    let a = first.parse::<i64>().unwrap_or_default();\n"
            "    let b = second.unwrap();\n"
            "    a + b\n"
            "}\n"
        )
        self.assertEqual(
            _keys(_run(scoped_waiver, "scoped.rs", rules)), [(4, "LLM-02", "panic-unwrap")]
        )
        expected_invariant = (
            "fn compile_pattern(input: &str) -> bool {\n"
            '    let re = Regex::new("^ok$").expect("invariant: valid static pattern");\n'
            "    re.is_match(input)\n"
            "}\n"
        )
        self.assertEqual(_run(expected_invariant, "regex_ok.rs", rules), ())
        cfg_module = (
            "pub fn add(a: i64, b: i64) -> i64 {\n    a + b\n}\n\n"
            "#[cfg(test)]\nmod tests {\n    #[test]\n    fn works() {\n"
            "        let val = Some(1).unwrap();\n        assert_eq!(val, 1);\n    }\n}\n"
        )
        self.assertEqual(_run(cfg_module, "t.rs", rules), ())

    def test_rust_comments_strings_and_single_line_cfg_test_declaration(self) -> None:
        rules = _rules_of("llm02_errors")
        no_false_positive = (
            "pub fn describe() -> &'static str {\n"
            "    // opt.unwrap() and opt.unwrap_or_default()\n"
            '    let note = "fn fake() { x.unwrap(); }";\n'
            "    note\n"
            "}\n"
        )
        raw_and_char = (
            "pub fn parse(opt: Option<i64>) -> i64 {\n"
            "    let q = '\"';\n"
            '    let path = r#"say "hi" ok"#;\n'
            "    let _ = (q, path);\n"
            "    opt.unwrap()\n"
            "}\n"
        )
        single_line_cfg = (
            "#[cfg(test)] mod tests;\npub fn prod(opt: Option<i64>) -> i64 {\n    opt.unwrap()\n}\n"
        )
        self.assertEqual(_run(no_false_positive, "s.rs", rules), ())
        self.assertEqual(_keys(_run(raw_and_char, "rc.rs", rules)), [(5, "LLM-02", "panic-unwrap")])
        self.assertEqual(
            _keys(_run(single_line_cfg, "cfg.rs", rules)), [(3, "LLM-02", "panic-unwrap")]
        )

    def test_rust_state_candidate_oracle_cases(self) -> None:
        rules = _rules_of("canon03_state")
        bad_struct = (
            "pub struct SyncView {\n    pub is_loading: bool,\n    pub is_error: bool,\n}\n"
        )
        suppressed = (
            '// topdown-ignore(CANON-03, reason="FFI struct layout")\n'
            "#[derive(Debug, Clone)]\n"
            "pub struct FfiState {\n    pub is_pending: bool,\n    pub is_failed: bool,\n}\n"
        )
        separate_clean = (
            "pub struct Account {\n    pub is_active: bool,\n    pub is_cleared: bool,\n"
            "    pub is_loading: bool,\n}\n"
            "pub struct ErrorBanner {\n    pub is_error: bool,\n}\n"
            "impl ErrorBanner {\n"
            "    pub fn check_loading(&self, is_loading: bool) -> bool {\n        is_loading\n    }\n"
            "    pub fn check_error(&self, is_error: bool) -> bool {\n        is_error\n    }\n}\n"
        )
        branch_fn = (
            "pub fn run_sync(cond: bool) -> bool {\n"
            "    let is_loading = true;\n"
            "    if cond {\n        let is_error = true;\n        return is_error;\n    }\n"
            "    is_loading\n}\n"
        )
        got = _run(bad_struct, "view.rs", rules)
        self.assertEqual(_keys(got), [(1, "CANON-03", "state-candidate")])
        self.assertIn("[scope: struct SyncView]", got[0].message)
        self.assertEqual(_run(suppressed, "ffi.rs", rules), ())
        self.assertEqual(_run(separate_clean, "clean.rs", rules), ())
        self.assertEqual(
            _keys(_run(branch_fn, "branch.rs", rules)), [(1, "CANON-03", "state-candidate")]
        )

    def test_typescript_comments_and_strings_are_not_handlers_or_markers(self) -> None:
        errors = _rules_of("llm02_errors")
        tests = _rules_of("llm07_tests")
        source = (
            "export function describe(): string {\n"
            "  // catch (e) {} and process.env.NODE_ENV === 'test'\n"
            '  const note = "try { x() } catch (e) {} process.env.VITEST";\n'
            "  return note;\n"
            "}\n"
        )
        self.assertEqual(_run(source, "d.ts", errors), ())
        self.assertEqual(_run(source, "d.ts", tests), ())
        optional_catch = (
            "export function load(p: Promise<number>): Promise<number | undefined> {\n"
            "  return p.catch((err) => { throw err; });\n}\n"
        )
        self.assertEqual(_run(optional_catch, "l.ts", errors), ())

    def test_python_silent_returns_cover_empty_literals_and_ignore_nested_logging(self) -> None:
        rules = _rules_of("llm02_errors")
        # Quiet empty literals stay empty-catch; typed defaults (`[]`, `{}`, `None`) are H5 sentinels
        expected = {
            '""': "empty-catch",
            "()": "empty-catch",
            "[]": "default-fallback",
            "{}": "default-fallback",
            "None": "default-fallback",
        }
        for literal, category in expected.items():
            source = f"def f() -> object:\n    try:\n        return g()\n    except Exception:\n        return {literal}\n"
            self.assertEqual(_keys(_run(source, "f.py", rules)), [(4, "LLM-02", category)], literal)
        logged = (
            "def f() -> object:\n    try:\n        return g()\n"
            "    except Exception:\n        log()\n        return None\n"
        )
        value = "def f() -> object:\n    try:\n        return g()\n    except Exception:\n        return 0\n"
        # Logging first is no empty-catch or default-fallback; it is the quiet-fallback case alone
        self.assertEqual(_keys(_run(logged, "f.py", rules)), [(4, "LLM-02", "quiet-fallback")])
        self.assertEqual(_run(value, "f.py", rules), ())

    def test_escape_bag_rule_off_by_config_and_waiver_stale_detection(self) -> None:
        rules = _rules_of("canon03_escape")
        source = "from typing import Any\n\ndef a(payload: Any) -> int:\n    return 1\n"
        cfg, err = load_config_from_toml('[rules]\n"CANON-03/escape-bag" = false\n', "/repo")
        self.assertIsNone(err)
        parsed = build_parsed_file(source, "src/a.py", "/src/a.py")
        self.assertEqual(evaluate_parsed_file(parsed, cfg, block_rules=rules), ())
        stale = (
            '# topdown-ignore(CANON-03/escape-bag, reason="boundary decoder for tests")\n'
            "def a(payload: dict[str, object]) -> int:\n    return 1\n"
        )
        got = _run(stale, "src/a.py", rules)
        self.assertEqual([entry.category for entry in got], ["stale-waiver"])


class ExpressionArrowTests(unittest.TestCase):
    def test_expression_bodied_const_arrow_is_scanned_without_duplicates(self) -> None:
        escape = _rules_of("canon03_escape")
        names = _rules_of("llm03_names")
        expr = "export const scale = (data: any) => [\n" + "  1,\n" * 16 + "];\n"
        self.assertEqual([entry.line for entry in _run(expr, "a.ts", escape)], [1])
        self.assertEqual(_keys(_run(expr, "a.ts", names)), [(1, "LLM-03", "vague-name")])
        clean = "export const scale = (value: number): number => value;\n"
        self.assertEqual(_run(clean, "a.ts", (*escape, *names)), ())
        block_body = (
            "export const scale = (data: any) => {\n" + "  void 0;\n" * 16 + "  return data;\n};\n"
        )
        self.assertEqual(len(_run(block_body, "a.ts", escape)), 1)
        self.assertEqual(len(_run(block_body, "a.ts", names)), 1)

    def test_typing_dict_and_splat_params(self) -> None:
        escape = _rules_of("canon03_escape")
        names = _rules_of("llm03_names")
        ok = "import typing\n\ndef f(a_map: typing.Dict[str, int]) -> int:\n    return 1\n"
        bad = "import typing\n\ndef f(a_map: typing.Dict[str, typing.Any]) -> int:\n    return 1\n"
        self.assertEqual(_run(ok, "a.py", escape), ())
        self.assertEqual(len(_run(bad, "a.py", escape)), 1)
        clean = "def f(*args, **kwargs) -> int:\n    return 1\n"
        self.assertEqual(_run(clean, "a.py", names), ())
        single = "def f(*a, **k) -> int:\n    return 1\n"
        self.assertEqual(
            _keys(_run(single, "a.py", names)),
            [(1, "LLM-03", "single-char"), (1, "LLM-03", "single-char")],
        )
        vague = "def f(*data, **info) -> int:\n" + "    _ = 0\n" * 16 + "    return 1\n"
        self.assertEqual(
            _keys(_run(vague, "a.py", names)),
            [(1, "LLM-03", "vague-name"), (1, "LLM-03", "vague-name")],
        )


if __name__ == "__main__":
    unittest.main()
