"""Idiomatic discards for LLM-02/discarded-error: a discarded result whose failure is intended.

Each exemption is one language-neutral role. The per-language node types, callee names and evidence
markers are data here. The discard rule finds a discard and the call it throws away; these roles say
whether that call is one whose failure is not a lost result. A language missing from a role has no
exemption of that kind.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from types import MappingProxyType

from topdown.core.roles.fallbacks import INTENT_STOPLIST, MIN_INTENT_WORDS
from topdown.core.ts_node import TreeSitterNode

# CALLEE_SHAPE: a method call's callee node type, its receiver field and its method-name field.
CALLEE_SHAPE: Mapping[str, tuple[str, str, str]] = MappingProxyType(
    {
        "rust": ("field_expression", "value", "field"),
        "go": ("selector_expression", "operand", "field"),
        "zig": ("field_expression", "object", "member"),
    }
)

# Role CHANNEL_SEND: a channel send. Its Err means the receiver was dropped (shutdown), not a result
# the caller could have kept.
CHANNEL_SEND_METHODS: Mapping[str, frozenset[str]] = MappingProxyType(
    {"rust": frozenset({"send", "try_send", "unbounded_send", "send_blocking"})}
)

# Role DROPPED_ENTITY: a gpui-style handle call whose Err means the app or entity was dropped. Only
# the `.ok()` form is exempt; a `let _ =` of the same call stays flagged.
DROPPED_ENTITY_METHODS: Mapping[str, frozenset[str]] = MappingProxyType(
    {"rust": frozenset({"update", "update_in", "read_with", "update_global", "update_entity"})}
)

# Role METRIC_RECORD: a histogram or metric sink's record call. Its Err means the sink was dropped.
METRIC_RECORD_METHODS: Mapping[str, frozenset[str]] = MappingProxyType(
    {"rust": frozenset({"record", "record_n"})}
)
METRIC_SINK_MARKERS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {"rust": ("histogram", "hist", "metric", "stats", "counter")}
)

# Role CLEANUP_SCOPE: teardown code. No caller can act on an error raised while releasing.
CLEANUP_FUNCTION_NAMES = frozenset({"drop", "deinit", "cleanup", "shutdown", "close"})
DEFER_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "go": frozenset({"defer_statement"}),
        "zig": frozenset({"defer_statement", "errdefer_statement"}),
    }
)
TRAIT_IMPL_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {"rust": frozenset({"impl_item"})}
)
CLEANUP_TRAITS = frozenset({"Drop"})

# Role NUDGE: a fire-and-forget wakeup, rename or scheduling hint. Its Err has no caller to tell.
NUDGE_METHODS: Mapping[str, frozenset[str]] = MappingProxyType(
    {"zig": frozenset({"setName", "notify", "wakeup", "queueRender", "madvise", "setPriority"})}
)

# Role STREAM_WRITE: a write on a stream or buffer. Its Err is harmless when the receiver is the
# process stderr/stdout (diagnostics) or a buffer declared in the same function (cannot fail).
STREAM_WRITE_METHODS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "zig": frozenset({"print", "flush", "writeAll", "writeByte"}),
        "go": frozenset({"Write", "WriteString", "WriteByte", "WriteRune"}),
    }
)
DIAGNOSTIC_STREAM_NAMES = ("stderr", "stdout")
BUFFER_MARKERS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "zig": ("ArrayList", "BoundedArray", "fixedBufferStream"),
        "go": (
            "strings.Builder",
            "bytes.Buffer",
            "hash.Hash",
            "sha1.New",
            "sha256.New",
            "md5.New",
            "fnv.New",
            "crc32.New",
        ),
    }
)

# Role SECONDARY_ERROR: a handler that returns its own payload (`catch |err| { ...; return err; }`).
# A discard ahead of that return can only lose a secondary failure; the primary error is returned.
HANDLER_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {"zig": frozenset({"catch_expression"})}
)
HANDLER_BLOCK_NODES: Mapping[str, str] = MappingProxyType({"zig": "block"})
PAYLOAD_NODES: Mapping[str, str] = MappingProxyType({"zig": "payload"})
RETURN_NODES: Mapping[str, str] = MappingProxyType({"zig": "return_expression"})

# Role INTENT: a comment that states why a discard is intended (the R10b wording).
WORD_PATTERN = re.compile(r"[a-z]+(?:-[a-z]+)*")
IDENTIFIER_PATTERN = re.compile(r"[A-Za-z_]\w*")


# [L3] Role Test: The Receiver Node And Method Name Of A Call, Or The Callee Text For A Bare Call
def callee_receiver_and_method(
    call: TreeSitterNode, language: str
) -> tuple[TreeSitterNode | None, str]:
    callee = call.child_by_field_name("function")
    if callee is None:
        return None, ""
    shape = CALLEE_SHAPE.get(language)
    if shape is None or callee.type != shape[0]:
        return None, (callee.text or b"").decode("utf8", "replace")
    method = callee.child_by_field_name(shape[2])
    method_text = (method.text or b"").decode("utf8", "replace") if method is not None else ""
    return callee.child_by_field_name(shape[1]), method_text


# [L3] Role Test: A Channel Send Whose Err Means The Receiver Is Gone
def is_channel_send(method: str, language: str) -> bool:
    return method in CHANNEL_SEND_METHODS.get(language, frozenset())


# [L3] Role Test: A Dropped-Entity Call Whose `.ok()` Drops Only The Dead-Handle Error
def is_dropped_entity_call(method: str, language: str, ok_form: bool) -> bool:
    return ok_form and method in DROPPED_ENTITY_METHODS.get(language, frozenset())


# [L3] Role Test: A Record Call On A Histogram Or Metric Sink, Judged By Its Receiver Text
def is_metric_record(method: str, receiver_text: str, language: str) -> bool:
    lowered = receiver_text.lower()
    markers = METRIC_SINK_MARKERS.get(language, ())
    return method in METRIC_RECORD_METHODS.get(language, frozenset()) and any(
        marker in lowered for marker in markers
    )


# [L3] Role Test: A Fire-And-Forget Nudge Such As A Wakeup Or A Thread Rename
def is_nudge(method: str, language: str) -> bool:
    return method in NUDGE_METHODS.get(language, frozenset())


# [L3] Role Test: A Teardown Function Name (drop, deinit, cleanup, shutdown, close), Any Case
def is_cleanup_function(name: str) -> bool:
    return name.lower() in CLEANUP_FUNCTION_NAMES


# [L3] Role Test: A Trait Named In An `impl` Header That Marks Teardown Code
def is_cleanup_trait(trait_text: str) -> bool:
    return trait_text in CLEANUP_TRAITS


# [L3] Role Test: A Method Name That Is A Stream Write In This Language
def is_stream_method(method: str, language: str) -> bool:
    return method in STREAM_WRITE_METHODS.get(language, frozenset())


# [L3] Role Test: A Write To The Process stderr/stdout Or To A Buffer Declared In The Same Function
def is_stream_write(method: str, receiver_text: str, function_text: str, language: str) -> bool:
    if method not in STREAM_WRITE_METHODS.get(language, frozenset()):
        return False
    lowered = receiver_text.lower()
    if any(name in lowered for name in DIAGNOSTIC_STREAM_NAMES):
        return True
    root = IDENTIFIER_PATTERN.match(receiver_text)
    if root is None:
        return False
    # The buffer's declaration: a line of this function that mentions its root name and a marker.
    mention = re.compile(rf"\b{re.escape(root.group(0))}\b")
    markers = BUFFER_MARKERS.get(language, ())
    for line in function_text.splitlines():
        if mention.search(line) is not None and any(marker in line for marker in markers):
            return True
    return False


# [L3] Role Test: A Comment That States Intent: enough words that are not all stoplist tokens
def is_intent_comment(comment: str) -> bool:
    words = WORD_PATTERN.findall(comment.lower())
    return len(words) >= MIN_INTENT_WORDS and not set(words) <= INTENT_STOPLIST


# [L3] Source Text Of A Tree-Sitter Node, Decoded Leniently
def node_text(node: TreeSitterNode | None) -> str:
    if node is None:
        return ""
    return (node.text or b"").decode("utf8", "replace")
