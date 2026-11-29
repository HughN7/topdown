"""LLM-02/discarded-error idiomatic exemptions (task 0.31 H10).

Each exemption has an exempt case and a keep-flagged case. The cases run through the real LLM-02
block rules on parsed sources, so the tree-sitter shapes the roles depend on are exercised too.
"""

# ruff: noqa: E501
from __future__ import annotations

import unittest

from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import Violation
from topdown.core.rules import llm02_errors
from topdown.core.rules.registry import evaluate_parsed_file


def _config() -> TopdownConfig:
    cfg, err = load_config_from_toml(None, "/repo")
    assert err is None
    return cfg


def _run(source: str, path: str) -> tuple[Violation, ...]:
    parsed = build_parsed_file(source, path, f"/abs/{path}")
    fatal = [msg for msg in parsed.parse_errors if "syntax error" not in msg]
    assert not fatal, fatal
    return evaluate_parsed_file(parsed, _config(), block_rules=llm02_errors.BLOCK_RULES)


def _flagged(source: str, path: str) -> list[str]:
    """Source text of each line that LLM-02/discarded-error still flags."""
    lines = source.splitlines()
    return [
        lines[v.line - 1].strip()
        for v in _run(source, path)
        if v.rule == "LLM-02" and v.category == "discarded-error"
    ]


class RustDiscardIdiomTests(unittest.TestCase):
    def test_channel_send_discards_are_exempt(self) -> None:
        source = (
            "use std::sync::mpsc::Sender;\n"
            "pub fn announce(tx: &Sender<u32>, value: u32) {\n"
            "    let _ = tx.send(value);\n"
            "    tx.send(value).ok();\n"
            "}\n"
        )
        self.assertEqual(_flagged(source, "src/lib.rs"), [])

    def test_channel_send_exemption_keeps_io_write_flagged(self) -> None:
        source = (
            "use std::sync::mpsc::Sender;\n"
            "pub fn announce(tx: &Sender<u32>, file: &mut File, value: u32) {\n"
            "    let _ = tx.send(value);\n"
            '    let _ = file.write_all(b"bytes");\n'
            "}\n"
        )
        self.assertEqual(_flagged(source, "src/lib.rs"), ['let _ = file.write_all(b"bytes");'])

    def test_metric_record_on_histogram_is_exempt(self) -> None:
        source = (
            "pub struct Probe { histogram: Histogram }\n"
            "fn record(value: u32) -> Result<(), String> { Ok(()) }\n"
            "pub fn sample(probe: &Probe, value: u32) {\n"
            "    probe.histogram.record(value).ok();\n"
            "    let _ = probe.histogram.record(value);\n"
            "}\n"
        )
        self.assertEqual(_flagged(source, "src/lib.rs"), [])

    def test_record_on_a_non_metric_receiver_stays_flagged(self) -> None:
        source = (
            "pub struct Probe { cache: Cache }\n"
            "fn record(value: u32) -> Result<(), String> { Ok(()) }\n"
            "pub fn sample(probe: &Probe, value: u32) {\n"
            "    probe.cache.record(value).ok();\n"
            "}\n"
        )
        self.assertEqual(_flagged(source, "src/lib.rs"), ["probe.cache.record(value).ok();"])

    def test_dropped_entity_ok_form_is_exempt(self) -> None:
        source = (
            "pub fn refresh(entity: &Entity, cx: &mut App) {\n"
            "    entity.update_entity(cx, |state, cx| state.refresh(cx)).ok();\n"
            "}\n"
        )
        self.assertEqual(_flagged(source, "src/lib.rs"), [])

    def test_fs_result_dropped_with_ok_stays_flagged(self) -> None:
        source = (
            "pub fn persist(path: &str, data: &[u8]) {\n    std::fs::write(path, data).ok();\n}\n"
        )
        self.assertEqual(_flagged(source, "src/lib.rs"), ["std::fs::write(path, data).ok();"])

    def test_drop_impl_and_teardown_fn_discards_are_exempt(self) -> None:
        source = (
            "pub struct Writer { file: File }\n"
            "impl Drop for Writer {\n"
            "    fn finish(&mut self) {\n"
            '        let _ = self.file.write_all(b"end");\n'
            "    }\n"
            "}\n"
            "pub fn close(writer: &mut Writer) {\n"
            '    let _ = writer.file.write_all(b"end");\n'
            "}\n"
        )
        self.assertEqual(_flagged(source, "src/lib.rs"), [])

    def test_ordinary_fn_discard_stays_flagged(self) -> None:
        source = (
            "pub struct Writer { file: File }\n"
            "pub fn save(writer: &mut Writer) {\n"
            '    let _ = writer.file.write_all(b"data");\n'
            "}\n"
        )
        self.assertEqual(
            _flagged(source, "src/lib.rs"), ['let _ = writer.file.write_all(b"data");']
        )

    def test_intent_comment_above_or_trailing_exempts_the_discard(self) -> None:
        source = (
            "pub fn flush_quietly(file: &mut File) {\n"
            "    // the peer hung up first, so the final flush has nobody left to tell\n"
            '    let _ = file.write_all(b"bye");\n'
            '    let _ = file.write_all(b"again"); // the caller already logged the close\n'
            "}\n"
        )
        self.assertEqual(_flagged(source, "src/lib.rs"), [])

    def test_stoplist_only_comment_keeps_the_discard_flagged(self) -> None:
        source = (
            "pub fn flush_quietly(file: &mut File) {\n"
            "    // ignore\n"
            '    let _ = file.write_all(b"bye");\n'
            "    // ignore it\n"
            '    let _ = file.write_all(b"again");\n'
            "}\n"
        )
        self.assertEqual(
            _flagged(source, "src/lib.rs"),
            ['let _ = file.write_all(b"bye");', 'let _ = file.write_all(b"again");'],
        )


class ZigDiscardIdiomTests(unittest.TestCase):
    def test_defer_and_errdefer_cleanup_is_exempt(self) -> None:
        source = (
            "fn release(self: *Self) void {\n"
            "    defer {\n"
            "        self.file.close() catch {};\n"
            "    }\n"
            "    errdefer {\n"
            "        self.other.flush() catch {};\n"
            "    }\n"
            "}\n"
        )
        self.assertEqual(_flagged(source, "src/a.zig"), [])

    def test_discard_outside_defer_stays_flagged(self) -> None:
        source = "fn finish(self: *Self) void {\n    self.file.sync() catch {};\n}\n"
        self.assertEqual(_flagged(source, "src/a.zig"), ["self.file.sync() catch {};"])

    def test_nudge_calls_are_exempt(self) -> None:
        source = (
            "pub fn wake(surface: *Surface) void {\n"
            '    surface.thread.setName("worker") catch {};\n'
            "    surface.app.wakeup() catch {};\n"
            "}\n"
        )
        self.assertEqual(_flagged(source, "src/a.zig"), [])

    def test_file_removal_discard_stays_flagged(self) -> None:
        source = 'pub fn drop_file(dir: std.fs.Dir) void {\n    dir.deleteFile("x") catch {};\n}\n'
        self.assertEqual(_flagged(source, "src/a.zig"), ['dir.deleteFile("x") catch {};'])

    def test_diagnostic_stream_and_same_fn_buffer_writes_are_exempt(self) -> None:
        source = (
            "pub fn report(message: []const u8) void {\n"
            "    const stderr = std.io.getStdErr().writer();\n"
            '    stderr.print("{s}\\n", .{message}) catch {};\n'
            "    var buf = std.ArrayList(u8).init(allocator);\n"
            '    buf.writer().print("{s}", .{message}) catch {};\n'
            "}\n"
        )
        self.assertEqual(_flagged(source, "src/a.zig"), [])

    def test_file_stream_write_stays_flagged(self) -> None:
        source = 'pub fn save(file: std.fs.File) void {\n    file.writeAll("data") catch {};\n}\n'
        self.assertEqual(_flagged(source, "src/a.zig"), ['file.writeAll("data") catch {};'])

    def test_secondary_failure_ahead_of_returning_the_primary_is_exempt(self) -> None:
        source = (
            "pub fn start(self: *Self) !void {\n"
            "    self.spawn() catch |err| {\n"
            '        self.log.warn("spawn failed") catch {};\n'
            "        return err;\n"
            "    };\n"
            "}\n"
        )
        self.assertEqual(_flagged(source, "src/a.zig"), [])

    def test_handler_that_returns_a_different_error_keeps_the_discard_flagged(self) -> None:
        source = (
            "pub fn start(self: *Self) !void {\n"
            "    self.spawn() catch |err| {\n"
            '        self.log.warn("spawn failed") catch {};\n'
            "        return error.SpawnFailed;\n"
            "    };\n"
            "}\n"
        )
        self.assertEqual(_flagged(source, "src/a.zig"), ['self.log.warn("spawn failed") catch {};'])


class GoDiscardIdiomTests(unittest.TestCase):
    def test_deferred_closure_cleanup_is_exempt(self) -> None:
        source = (
            "package main\nfunc process(path string) {\n\tdefer func() { _ = f.Close() }()\n}\n"
        )
        self.assertEqual(_flagged(source, "src/a.go"), [])

    def test_close_outside_defer_stays_flagged(self) -> None:
        source = "package main\nfunc process(path string) {\n\t_ = f.Close()\n}\n"
        self.assertEqual(_flagged(source, "src/a.go"), ["_ = f.Close()"])

    def test_buffer_and_diagnostic_writes_are_exempt(self) -> None:
        source = (
            "package main\n"
            "func digest(data []byte) []byte {\n"
            "\th := sha256.New()\n"
            "\t_, _ = h.Write(data)\n"
            "\tvar sb strings.Builder\n"
            '\t_, _ = sb.WriteString("x")\n'
            "\t_, _ = os.Stderr.Write(data)\n"
            "\treturn h.Sum(nil)\n"
            "}\n"
        )
        self.assertEqual(_flagged(source, "src/a.go"), [])

    def test_writer_parameter_write_stays_flagged(self) -> None:
        source = "package main\nfunc store(w io.Writer, data []byte) {\n\t_, _ = w.Write(data)\n}\n"
        self.assertEqual(_flagged(source, "src/a.go"), ["_, _ = w.Write(data)"])
