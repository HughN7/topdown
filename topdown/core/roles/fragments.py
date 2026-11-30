"""Role data for LLM-01 fragments: how each grammar spells a forwarding body and its parameters.

Every table is keyed by all nine supported languages (tests/unit/test_roles_completeness.py), so a
language with no such construct carries an empty set rather than a silent gap. Node names were
read from each grammar's parse tree; a construct missing here makes the detector decline to fire.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

_SCRIPT_RETURN = frozenset({"expression_statement", "return_statement"})
_EXPRESSION_RETURN = frozenset({"expression_statement", "return_expression"})
_NONE: frozenset[str] = frozenset()
_JSX_ELEMENTS = ("JSX.Element", "ReactNode", "React.ReactElement", "ReactElement")

# Role FORWARD_WRAPPERS: statement nodes whose single significant child is the forwarded call.
FORWARD_WRAPPERS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": _SCRIPT_RETURN,
        "typescript": _SCRIPT_RETURN,
        "tsx": _SCRIPT_RETURN,
        "javascript": _SCRIPT_RETURN,
        "rust": _EXPRESSION_RETURN,
        "go": frozenset({"return_statement", "expression_list"}),
        "swift": frozenset({"control_transfer_statement"}),
        "c": _SCRIPT_RETURN,
        "zig": _EXPRESSION_RETURN,
    }
)

# Role BODY_SEQUENCES: a single node that groups a body's statements one level down.
BODY_SEQUENCES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": _NONE,
        "typescript": _NONE,
        "tsx": _NONE,
        "javascript": _NONE,
        "rust": _NONE,
        "go": frozenset({"statement_list"}),
        "swift": frozenset({"statements"}),
        "c": _NONE,
        "zig": _NONE,
    }
)

# Role ARGUMENT_CARRIERS: wrappers between a call and its value arguments (Swift call_suffix).
ARGUMENT_CARRIERS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": _NONE,
        "typescript": _NONE,
        "tsx": _NONE,
        "javascript": _NONE,
        "rust": _NONE,
        "go": _NONE,
        "swift": frozenset({"call_suffix", "value_arguments"}),
        "c": _NONE,
        "zig": _NONE,
    }
)

# Role ARGUMENT_NODES: one node per call argument, when the call has no `arguments` field (Swift).
ARGUMENT_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": _NONE,
        "typescript": _NONE,
        "tsx": _NONE,
        "javascript": _NONE,
        "rust": _NONE,
        "go": _NONE,
        "swift": frozenset({"value_argument"}),
        "c": _NONE,
        "zig": _NONE,
    }
)

# Role PARAMETER_FIELD_CHAIN: field path from a function node to its parameter container.
# An empty path means the parameters are direct children of the function (Swift).
PARAMETER_FIELD_CHAIN: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "python": ("parameters",),
        "typescript": ("parameters",),
        "tsx": ("parameters",),
        "javascript": ("parameters",),
        "rust": ("parameters",),
        "go": ("parameters",),
        "swift": (),
        "c": ("declarator", "parameters"),
        "zig": (),
    }
)

# Role PARAMETER_NODES: parameter nodes read as direct children when PARAMETER_FIELD_CHAIN is empty.
PARAMETER_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": _NONE,
        "typescript": _NONE,
        "tsx": _NONE,
        "javascript": _NONE,
        "rust": _NONE,
        "go": _NONE,
        "swift": frozenset({"parameter"}),
        "c": _NONE,
        "zig": frozenset({"parameter"}),
    }
)

# Role PARAMETER_CONTAINERS: unlabeled wrapper nodes whose children are parameters (Zig).
PARAMETER_CONTAINERS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": _NONE,
        "typescript": _NONE,
        "tsx": _NONE,
        "javascript": _NONE,
        "rust": _NONE,
        "go": _NONE,
        "swift": _NONE,
        "c": _NONE,
        "zig": frozenset({"parameters"}),
    }
)

# Role UI_ELEMENT_RETURN_TYPES: return types of a function that builds one piece of UI. Extracting
# a view piece into a single-use helper is the idiom there, so such a helper is not a fragment.
UI_ELEMENT_RETURN_TYPES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "python": (),
        "typescript": _JSX_ELEMENTS,
        "tsx": _JSX_ELEMENTS,
        "javascript": _JSX_ELEMENTS,
        "rust": ("impl IntoElement", "impl Element", "AnyElement", "Div", "Stateful<Div>"),
        "go": (),
        "swift": ("some View", "AnyView", "some Scene"),
        "c": (),
        "zig": (),
    }
)

# Role DECORATOR_NODES: decorator or attribute nodes that sit on a function (child or modifiers).
DECORATOR_NODES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": _NONE,
        "typescript": frozenset({"decorator"}),
        "tsx": frozenset({"decorator"}),
        "javascript": frozenset({"decorator"}),
        "rust": frozenset({"attribute_item"}),
        "go": _NONE,
        "swift": frozenset({"attribute"}),
        "c": _NONE,
        "zig": _NONE,
    }
)

# Python wraps a decorated function in this node; the function is its child.
DECORATED_WRAPPER = "decorated_definition"

# Field names that hold a parameter's bound name, tried in order (TS/Rust pattern, Swift/Go/Zig
# name, C declarator). A parameter with no such field falls back to its first identifier child.
PARAMETER_NAME_FIELDS: tuple[str, ...] = ("pattern", "name", "declarator")


# Role STDLIB_IMPORT_ROOTS: top-level module roots a language's standard library owns. An import
# whose root is listed binds stdlib names, so a call to one of them is never a project function.
# The Python set is the public `sys.stdlib_module_names` of CPython 3.13 (underscore modules are
# omitted so a project `_x` module is never mistaken for stdlib). C system headers are
# angle-bracketed and yield no import target, so the C set is empty.
_PYTHON_STDLIB = """
abc argparse array ast asyncio atexit base64 bdb binascii bisect builtins bz2 cProfile calendar
cmath cmd code codecs codeop collections colorsys compileall concurrent configparser contextlib
contextvars copy copyreg csv ctypes curses dataclasses datetime dbm decimal difflib dis doctest
email encodings ensurepip enum errno faulthandler fcntl filecmp fileinput fnmatch fractions ftplib
functools gc genericpath getopt getpass gettext glob graphlib grp gzip hashlib heapq hmac html http
idlelib imaplib importlib inspect io ipaddress itertools json keyword linecache locale logging lzma
mailbox marshal math mimetypes mmap modulefinder msvcrt multiprocessing netrc nt ntpath nturl2path
numbers opcode operator optparse os pathlib pdb pickle pickletools pkgutil platform plistlib poplib
posix posixpath pprint profile pstats pty pwd py_compile pyclbr pydoc pydoc_data pyexpat queue
quopri random re readline reprlib resource rlcompleter runpy sched secrets select selectors shelve
shlex shutil signal site smtplib socket socketserver sqlite3 sre_compile sre_constants sre_parse
ssl stat statistics string stringprep struct subprocess symtable sys sysconfig syslog tabnanny
tarfile tempfile termios textwrap this threading time timeit tkinter token tokenize tomllib trace
traceback tracemalloc tty turtle turtledemo types typing unicodedata unittest urllib uuid venv
warnings wave weakref webbrowser winreg winsound wsgiref xml xmlrpc zipapp zipfile zipimport zlib
zoneinfo
"""
_NODE_STDLIB = """
assert async_hooks buffer child_process cluster console constants crypto dgram diagnostics_channel
dns domain events fs http http2 https inspector module net os path perf_hooks process punycode
querystring readline repl stream string_decoder sys test timers tls trace_events tty url util v8
vm wasi worker_threads zlib
"""
_GO_STDLIB = """
archive bufio bytes cmp compress container context crypto database debug embed encoding errors
expvar flag fmt go hash html image index io iter log maps math mime net os path plugin reflect
regexp runtime slices sort strconv strings sync syscall testing text time unicode unique unsafe
"""
_RUST_STDLIB = "std core alloc proc_macro"
_SWIFT_STDLIB = "Foundation Swift Darwin Dispatch CoreFoundation UIKit AppKit SwiftUI Combine os"
_ZIG_STDLIB = "std builtin"

STDLIB_IMPORT_ROOTS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": frozenset(_PYTHON_STDLIB.split()),
        "typescript": frozenset(_NODE_STDLIB.split()),
        "tsx": frozenset(_NODE_STDLIB.split()),
        "javascript": frozenset(_NODE_STDLIB.split()),
        "rust": frozenset(_RUST_STDLIB.split()),
        "go": frozenset(_GO_STDLIB.split()),
        "swift": frozenset(_SWIFT_STDLIB.split()),
        "c": frozenset(),
        "zig": frozenset(_ZIG_STDLIB.split()),
    }
)

# Role RECEIVER_NAMES: the names a method body uses for its own instance or class. A call through
# one of these is a project call. Go method receivers are named by each method, so none is listed
# and a Go call through its receiver is not recognized (a documented gap, never a false positive).
RECEIVER_NAMES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "python": frozenset({"self", "cls"}),
        "typescript": frozenset({"this"}),
        "tsx": frozenset({"this"}),
        "javascript": frozenset({"this"}),
        "rust": frozenset({"self", "Self"}),
        "go": _NONE,
        "swift": frozenset({"self"}),
        "c": _NONE,
        "zig": frozenset({"self"}),
    }
)
