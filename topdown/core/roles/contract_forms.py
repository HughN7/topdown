"""Role IMPOSED_SIGNATURE data: language-specific spellings of the contract forms.

Predicates live in `imposed_contracts.py`; the framework prefixes, directive spellings, ABI
keywords and stub exception names they match are data here.
"""

from __future__ import annotations

# Role IMPOSED_SIGNATURE (Swift): a class inheriting a type named with one of these prefixes
# (`NSObject`, `UIViewController`, `WKNavigationDelegate`, `AVPlayer`) takes its method signatures
# from an Apple framework. The prefix must be followed by an uppercase letter (`AVoid` is not AV).
SWIFT_FRAMEWORK_PREFIXES: tuple[str, ...] = ("NS", "UI", "WK", "AV")
# Swift attribute on a method that exposes it to the Objective-C runtime: the signature is ObjC's.
SWIFT_OBJC_ATTRIBUTE = "objc"
# Go directive comment that binds a function to a symbol the linker resolves elsewhere.
GO_LINKNAME_DIRECTIVE = "//go:linkname"
# Zig: an `export` keyword is a C-ABI symbol and a `calling_convention` clause is an explicit ABI.
# Ghostty spells its C ABI as `callconv(lib.calling_conv)`, so any explicit clause counts.
ZIG_EXPORT_KEYWORD = "export"
ZIG_CALLING_CONVENTION_NODE = "calling_convention"
# Python: a method whose whole body is `raise <name>` for one of these is an abstract contract.
PYTHON_STUB_EXCEPTIONS: frozenset[str] = frozenset({"NotImplementedError"})
