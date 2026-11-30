"""Role IMPOSED_SIGNATURE data: language-specific spellings of the contract forms.

Predicates live in `imposed_contracts.py`; the framework prefixes, directive spellings, ABI
keywords and stub exception names they match are data here.
"""

from __future__ import annotations

from typing import NamedTuple

# Role IMPOSED_SIGNATURE (Swift): a class inheriting a type named with one of these prefixes
# (`NSObject`, `UIViewController`, `WKNavigationDelegate`, `AVPlayer`) takes its method signatures
# from an Apple framework. The prefix must be followed by an uppercase letter (`AVoid` is not AV).
SWIFT_FRAMEWORK_PREFIXES: tuple[str, ...] = ("NS", "UI", "WK", "AV")
# Swift attribute on a method that exposes it to the Objective-C runtime: the signature is ObjC's.
SWIFT_OBJC_ATTRIBUTE = "objc"
# Swift attributes on a method that Interface Builder calls back through a fixed `sender` signature.
SWIFT_INTERFACE_BUILDER_ATTRIBUTES: frozenset[str] = frozenset({"IBAction", "IBSegueAction"})
# Go directive comment that binds a function to a symbol the linker resolves elsewhere.
GO_LINKNAME_DIRECTIVE = "//go:linkname"
# Zig: an `export` keyword is a C-ABI symbol and a `calling_convention` clause is an explicit ABI.
# Ghostty spells its C ABI as `callconv(lib.calling_conv)`, so any explicit clause counts.
ZIG_EXPORT_KEYWORD = "export"
ZIG_CALLING_CONVENTION_NODE = "calling_convention"
# Rust: an `extern` function with no ABI string or `"C"` (Rust's default for a bare `extern`) has
# the C ABI, and so does one with `#[no_mangle]` or `#[unsafe(no_mangle)]`: both fix the symbol.
RUST_FUNCTION_MODIFIERS = "function_modifiers"
RUST_EXTERN_MODIFIER = "extern_modifier"
RUST_EXTERN_KEYWORD = "extern"
RUST_C_ABI_SPELLINGS: frozenset[str] = frozenset({"", '"C"'})
RUST_ATTRIBUTE_ITEM = "attribute_item"
RUST_NO_MANGLE_ATTRIBUTES: frozenset[str] = frozenset({"#[no_mangle]", "#[unsafe(no_mangle)]"})
# Python: a method whose whole body is `raise <name>` for one of these is an abstract contract.
PYTHON_STUB_EXCEPTIONS: frozenset[str] = frozenset({"NotImplementedError"})


class BaseClassForm(NamedTuple):
    """Where one grammar declares a class, its members and its base references (P4 overrides).

    `heritage_types` hold the base references. `base_clause_types` wrap them (TypeScript's
    `extends_clause`, which keeps `implements` names out); empty means the heritage's own children
    are the bases. `never_overrides` names methods a base's same-named member does not impose: a
    constructor is not inherited, so a derived constructor's signature is its author's own.
    """

    class_types: frozenset[str]
    body_types: frozenset[str]
    method_types: frozenset[str]
    wrapper_types: frozenset[str]
    heritage_types: frozenset[str]
    base_clause_types: frozenset[str]
    never_overrides: frozenset[str]


_JS_FORM = BaseClassForm(
    class_types=frozenset({"class_declaration", "class"}),
    body_types=frozenset({"class_body"}),
    method_types=frozenset({"method_definition"}),
    wrapper_types=frozenset(),
    heritage_types=frozenset({"class_heritage"}),
    base_clause_types=frozenset(),
    never_overrides=frozenset({"constructor"}),
)
# Per-grammar same-file base-class forms (data, not logic). Keys are the grammars that override a
# same-file base by name: Python, TypeScript, TSX and JavaScript.
BASE_CLASS_FORMS: dict[str, BaseClassForm] = {
    "python": BaseClassForm(
        class_types=frozenset({"class_definition"}),
        body_types=frozenset({"block"}),
        method_types=frozenset({"function_definition"}),
        wrapper_types=frozenset({"decorated_definition"}),
        heritage_types=frozenset({"argument_list"}),
        base_clause_types=frozenset(),
        never_overrides=frozenset(),
    ),
    "typescript": _JS_FORM._replace(
        class_types=frozenset({"class_declaration", "abstract_class_declaration", "class"}),
        base_clause_types=frozenset({"extends_clause"}),
    ),
    "tsx": _JS_FORM._replace(
        class_types=frozenset({"class_declaration", "abstract_class_declaration", "class"}),
        base_clause_types=frozenset({"extends_clause"}),
    ),
    "javascript": _JS_FORM,
}
