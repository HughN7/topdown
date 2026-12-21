"""Imposition table, Rust: what a snippet imposes (exempt) or flags, one row per case.

Each row is (case, path, source, probe, expected). Probes are listed in _imposition_rows.py.
Positive twins sit next to the negative rows they were written against.
"""

from __future__ import annotations

import unittest

from ._imposition_rows import (
    RULES_ONLY,
    Row,
    call_depth_message,
    check_rows,
    finding_rows,
    member_rows,
)
from .test_member_tier_graph import RUST as LIST_RUST

RUST_PARAMS = "first: u8, second: u8, third: u8, fourth: u8, fifth: u8"
RUST_STUB_PARAMS = "a: i32, b: i32, c: i32, d: i32, e: i32, f: i32, g: i32"
NINE_RUST = (
    "alpha: u32, beta: u32, gamma: u32, delta: u32, eps: u32, zeta: u32, eta: u32, theta: u32"
)

# Role IMPOSED_SIGNATURE: extern "C", no_mangle and the C ABI fix a signature.
RUST_PLAIN_FN = f"pub fn handle({RUST_PARAMS}) {{}}\n"
RUST_EXTERN_C_FN = f'pub extern "C" fn handle({RUST_PARAMS}) {{}}\n'
RUST_BARE_EXTERN_FN = f"pub extern fn handle({RUST_PARAMS}) {{}}\n"
RUST_NO_MANGLE_FN = f"/// Called from C.\n#[no_mangle]\npub fn handle({RUST_PARAMS}) {{}}\n"
RUST_UNSAFE_NO_MANGLE_FN = f"#[unsafe(no_mangle)]\npub fn handle({RUST_PARAMS}) {{}}\n"
RUST_OTHER_ATTRIBUTE_FN = f"#[inline]\npub fn handle({RUST_PARAMS}) {{}}\n"
RUST_TRAIT_IMPL = (
    "impl Debuggable for Widget {\n"
    "    fn debug_state(&self, first: u8, second: u8, third: u8, fourth: u8, fifth: u8) {}\n"
    "}\n"
)
RUST_INHERENT_IMPL = (
    "impl Widget {\n"
    "    fn debug_state(&self, first: u8, second: u8, third: u8, fourth: u8, fifth: u8) {}\n"
    "}\n"
)
# serde_json::Value is a typed dynamic-data sum, not type erasure (ruling S1): never an escape bag.
RUST_SERDE_VALUE_FUNCTION = "fn debug_state(value: serde_json::Value) -> serde_json::Value {}\n"

# Requirements: the trait fixes the signature, so the requirement is judged.
WIDE_RUST = (
    "trait Wide {\n"
    f"    fn configure(&self, {NINE_RUST}, iota: Box<dyn Any>);\n"
    "}\n"
    "\n"
    "struct Impl;\n"
    "\n"
    "impl Wide for Impl {\n"
    f"    fn configure(&self, {NINE_RUST}, iota: Box<dyn Any>) {{\n"
    "    }\n"
    "}\n"
)
DEFAULT_RUST = (
    f"trait Wide {{\n    fn configure(&self, {NINE_RUST}, iota: Box<dyn Any>) {{\n    }}\n}}\n"
)
DEEP_RUST = (
    "trait Deep {\n"
    "    fn go(&self, a: u32) -> u32 {\n"
    "        if a > 1 { if a > 2 { if a > 3 { if a > 4 { if a > 5 { return a; } } } } }\n"
    "        0\n"
    "    }\n"
    "}\n"
)

# Callbacks and copies: an argument warns instead of silencing the function.
RUST_REGISTER_ARGUMENT = (
    "pub fn build_report(title: &str, owner: &str, region: &str, year: i32, month: i32, "
    "day: i32, flag: bool) -> String {\n"
    '    format!("{title}{owner}{region}{year}{month}{day}{flag}")\n'
    "}\n\n"
    "pub fn run() {\n    register(build_report);\n}\n"
)
RUST_STUB_FAMILY = (
    "".join(f"fn {name}({RUST_STUB_PARAMS}) {{}}\n" for name in ("handle", "h2", "h3"))
    + "fn run() {\n    register(h2);\n}\n"
)


# Members: accessors, interior mutability, roles and tier-tag exemption.
# [L0] Rust Source Of A Six-Stage Chain Whose Stages All Share One Body Template
def rust_chain(stage_body: str) -> str:
    names = ["stage_one", "stage_two", "stage_three", "stage_four", "stage_five"]
    lines = ["struct Pipeline { stage: std::cell::Cell<u32> }", "", "impl Pipeline {"]
    lines += ["    fn run(&self) -> u32 { let seed = 0; seed + self.stage_one() }", ""]
    for index, name in enumerate(names):
        nxt = "self." + names[index + 1] + "()" if index + 1 < len(names) else "7"
        body = stage_body.format(n=index + 1, nxt=nxt)
        lines += [f"    fn {name}(&self) -> u32 {{", f"        {body}", "    }", ""]
    lines.append("}")
    return "\n".join(lines) + "\n"


# [L0] Rust Source Of A Getter `total` That Is One Expression Spread Over `terms` Lines
def rust_source(terms: int) -> str:
    lines = " +\n".join(f"        self.base * {index}" for index in range(terms))
    return (
        "struct Bag { base: u32 }\n\nimpl Bag {\n"
        f"    fn total(&self) -> u32 {{\n{lines}\n    }}\n\n"
        "    pub fn label(&self) -> bool {\n        self.total() > 0\n    }\n}\n"
    )


RUST_INTERIOR_CHAIN = rust_chain("self.stage.set({n}); {nxt}")
RUST_TAIL_SET = (
    "struct B { c: Cell<u32> }\nimpl B {\n    fn put(&self) -> () { self.c.set(1) }\n}\n"
)
RUST_REAL_GETTERS = (
    "struct B { items: Vec<u32>, name: String }\nimpl B {\n"
    "    fn len(&self) -> usize { self.items.len() }\n"
    "    fn is_empty(&self) -> bool { self.len() == 0 }\n"
    "    fn name(&self) -> &str { &self.name }\n}\n"
)
RUST_GPUI_RENDER = (
    "struct V;\nimpl V {\n"
    "    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>)"
    " -> impl IntoElement {\n"
    "        div()\n    }\n}\n"
)
# render calls a tagged helper, so the tier check runs; only render's UI exemption hides it
RUST_RENDER_CALLS_HELPER = (
    "struct V { items: Vec<u32> }\nimpl V {\n"
    "    fn render(&self) -> impl IntoElement {\n"
    "        div().child(self.label())\n    }\n\n"
    "    // [L3] Label\n"
    "    fn label(&self) -> String {\n"
    "        let count = self.items.len();\n        let text = count.to_string();\n"
    "        let padded = text.repeat(2);\n        padded\n    }\n}\n"
)
RUST_STAGE_CHAIN = (
    "struct Pipeline { stage: u32 }\n"
    "\n"
    "impl Pipeline {\n"
    "    pub fn run(&mut self) {\n"
    "        self.stage_one();\n"
    "    }\n"
    "\n"
    "    fn stage_one(&mut self) {\n"
    "        self.stage = 1;\n"
    "        self.stage_two();\n"
    "    }\n"
    "\n"
    "    fn stage_two(&mut self) {\n"
    "        self.stage = 2;\n"
    "        self.stage_three();\n"
    "    }\n"
    "\n"
    "    fn stage_three(&mut self) {\n"
    "        self.stage = 3;\n"
    "        self.stage_four();\n"
    "    }\n"
    "\n"
    "    fn stage_four(&mut self) {\n"
    "        self.stage = 4;\n"
    "        self.stage_five();\n"
    "    }\n"
    "\n"
    "    fn stage_five(&mut self) {\n"
    "        self.stage = 5;\n"
    "    }\n"
    "}\n"
)
RUST_GETTERS = (
    "struct Bag { items: Vec<u32> }\n"
    "\n"
    "impl Bag {\n"
    "    fn len(&self) -> usize { self.items.len() }\n"
    "    fn total(&self) -> usize { self.len() + 1 }\n"
    "}\n"
)
RUST_CALLS_WRITER = (
    "struct Bag { n: u32 }\n"
    "\n"
    "impl Bag {\n"
    "    fn size(&self) -> u32 { self.grow() }\n"
    "    fn grow(&mut self) -> u32 { self.n += 1; self.n }\n"
    "    fn total(&self) -> u32 { self.size() + 1 }\n"
    "}\n"
)
ROLES_RUST = (
    "struct L { n: u32 }\n"
    "\n"
    "impl L {\n"
    "    fn len(&self) -> u32 { self.n }\n"
    "    fn at(&self, i: u32) -> u32 { i }\n"
    "    fn view(&self) -> impl IntoElement { div() }\n"
    "}\n"
)
CHAIN_RS = (
    "fn step1() -> u32 { step2() + 1 }\nfn step2() -> u32 { step3() + 1 }\n"
    "fn step3() -> u32 { step4() + 1 }\nfn step4() -> u32 { step5() + 1 }\n"
    "fn step5() -> u32 { step6() + 1 }\n"
    "fn step6() -> u32 {\n    let a = 1;\n    let b = a + 1;\n    let c = b + 1;\n    c + 1\n}\n"
)
RUST_JOB = """struct Job { n: u32 }

impl Job {
    pub fn run(&self, seed: u32) -> u32 {
        let start = seed + 1;
        let next = start * 2;
        self.load(next)
    }

    fn load(&self, seed: u32) -> u32 {
        let raw = seed + 1;
        let next = raw * 2;
        Self::parse(next)
    }
}

impl Job {
    fn parse(raw: u32) -> u32 {
        let value = raw + 1;
        let next = value * 2;
        Self::check(next)
    }

    fn check(value: u32) -> u32 {
        let checked = value + 1;
        let next = checked * 2;
        Self::store(next)
    }

    fn store(value: u32) -> u32 {
        let saved = value + 1;
        let next = saved * 2;
        let done = next + 1;
        done
    }
}
"""

ROWS: tuple[Row, ...] = (
    # Contracts: extern "C", no_mangle and other attributes.
    Row("extern-c-fn-exempt", "handle.rs", RUST_EXTERN_C_FN, "arity", []),
    Row("bare-extern-fn-exempt", "handle.rs", RUST_BARE_EXTERN_FN, "arity", []),
    Row("no-mangle-fn-exempt", "handle.rs", RUST_NO_MANGLE_FN, "arity", []),
    Row("unsafe-no-mangle-fn-exempt", "handle.rs", RUST_UNSAFE_NO_MANGLE_FN, "arity", []),
    Row("plain-fn-flagged", "handle.rs", RUST_PLAIN_FN, "arity", [1]),
    Row("other-attribute-fn-flagged", "handle.rs", RUST_OTHER_ATTRIBUTE_FN, "arity", [2]),
    # Signatures: a trait impl is imposed by the trait, an inherent impl is not.
    Row("trait-impl-arity-exempt", "widget.rs", RUST_TRAIT_IMPL, "arity", []),
    Row("inherent-impl-arity-flagged", "widget.rs", RUST_INHERENT_IMPL, "arity", [2]),
    Row(
        "serde-value-is-not-an-escape-bag", "debug.rs", RUST_SERDE_VALUE_FUNCTION, "escape-bag", []
    ),
    # Requirements: the trait requirement is judged, the impl stays exempt, and a default
    # method is judged once.
    Row("trait-requirement-arity-flagged", "src/wide.rs", WIDE_RUST, "arity", [2]),
    Row("trait-requirement-escape-flagged", "src/wide.rs", WIDE_RUST, "escape-bag", [2]),
    Row(
        "trait-implementation-stays-exempt",
        "src/wide.rs",
        WIDE_RUST,
        "implementation-lines",
        [2, 2],
    ),
    Row("trait-default-method-arity-flagged-once", "src/wide.rs", DEFAULT_RUST, "arity", [2]),
    Row("trait-default-method-escape-flagged-once", "src/wide.rs", DEFAULT_RUST, "escape-bag", [2]),
    Row("trait-default-body-meets-nesting-rule", "src/deep.rs", DEEP_RUST, "has-nesting-max", True),
    # Callbacks and families.
    Row("register-argument-warns", "k7.rs", RUST_REGISTER_ARGUMENT, "arity/warn", [1]),
    Row("register-argument-does-not-block", "k7.rs", RUST_REGISTER_ARGUMENT, "arity/block", []),
    Row("stub-family-dodge-does-not-block", "mod.rs", RUST_STUB_FAMILY, "arity/block", []),
    Row("stub-family-dodge-warns", "mod.rs", RUST_STUB_FAMILY, "arity/warn-count", 3),
    # Accessor limit: a getter of three code lines is an accessor, four and ten are not.
    Row(
        "three-line-getter-is-accessor",
        "src/bag.rs",
        rust_source(2),
        "accessor",
        True,
        member="total",
    ),
    Row(
        "three-line-getter-has-three-code-lines",
        "src/bag.rs",
        rust_source(2),
        "code-lines",
        3,
        member="total",
    ),
    Row(
        "four-line-body-is-not-accessor",
        "src/bag.rs",
        rust_source(3),
        "accessor",
        False,
        member="total",
    ),
    Row(
        "four-line-body-has-four-code-lines",
        "src/bag.rs",
        rust_source(3),
        "code-lines",
        4,
        member="total",
    ),
    Row(
        "ten-line-body-is-not-accessor",
        "src/bag.rs",
        rust_source(9),
        "accessor",
        False,
        member="total",
    ),
    Row(
        "ten-line-body-has-ten-code-lines",
        "src/bag.rs",
        rust_source(9),
        "code-lines",
        10,
        member="total",
    ),
    Row(
        "reading-three-line-getter-is-no-order-edge",
        "src/bag.rs",
        rust_source(2),
        "order-findings",
        [],
    ),
    Row(
        "reading-four-line-getter-is-an-order-edge", "src/bag.rs", rust_source(3), "order-count", 1
    ),
    Row("reading-ten-line-getter-is-an-order-edge", "src/bag.rs", rust_source(9), "order-count", 1),
    # Accessor shape: interior mutability in a tail expression is a write, not an accessor.
    Row(
        "rust-tail-set-is-not-accessor", "src/b.rs", RUST_TAIL_SET, "accessor", False, member="put"
    ),
    Row(
        "rust-real-getter-len-is-accessor",
        "src/b.rs",
        RUST_REAL_GETTERS,
        "accessor",
        True,
        member="len",
    ),
    Row(
        "rust-real-getter-is-empty-is-accessor",
        "src/b.rs",
        RUST_REAL_GETTERS,
        "accessor",
        True,
        member="is_empty",
    ),
    Row(
        "rust-real-getter-name-is-accessor",
        "src/b.rs",
        RUST_REAL_GETTERS,
        "accessor",
        True,
        member="name",
    ),
    Row(
        "rust-mut-self-method-is-not-accessor",
        "src/bag.rs",
        RUST_CALLS_WRITER,
        "accessor",
        False,
        member="grow",
    ),
    Row("rust-getter-len-is-accessor", "src/bag.rs", RUST_GETTERS, "accessor", True, member="len"),
    Row("rust-real-getters-report-no-call-depth", "src/bag.rs", RUST_GETTERS, "call-depth", []),
    Row(
        "rust-interior-mutability-set-visible",
        "src/pipeline.rs",
        RUST_INTERIOR_CHAIN,
        "has-call-depth",
        True,
        config=RULES_ONLY,
    ),
    Row(
        "rust-stage-one-is-not-accessor",
        "src/pipeline.rs",
        RUST_STAGE_CHAIN,
        "accessor",
        False,
        member="stage_one",
    ),
    Row(
        "rust-stage-two-is-not-accessor",
        "src/pipeline.rs",
        RUST_STAGE_CHAIN,
        "accessor",
        False,
        member="stage_two",
    ),
    Row(
        "rust-stage-three-is-not-accessor",
        "src/pipeline.rs",
        RUST_STAGE_CHAIN,
        "accessor",
        False,
        member="stage_three",
    ),
    Row(
        "rust-stage-four-is-not-accessor",
        "src/pipeline.rs",
        RUST_STAGE_CHAIN,
        "accessor",
        False,
        member="stage_four",
    ),
    Row(
        "rust-stage-five-is-not-accessor",
        "src/pipeline.rs",
        RUST_STAGE_CHAIN,
        "accessor",
        False,
        member="stage_five",
    ),
    Row(
        "rust-six-stage-chain-reports-call-depth",
        "src/pipeline.rs",
        RUST_STAGE_CHAIN,
        "call-depth-present",
        True,
    ),
    Row(
        "rust-gpui-render-has-no-tier-tag",
        "src/v.rs",
        RUST_GPUI_RENDER,
        "has-tier-tag",
        False,
        config=RULES_ONLY,
    ),
    Row(
        "rust-gpui-render-is-tier-exempt",
        "src/v.rs",
        RUST_RENDER_CALLS_HELPER,
        "tier-exempt",
        True,
        member="render",
    ),
    # Roles: receiver-only parameters and a UI-element return.
    Row(
        "rust-len-is-receiver-only", "lib.rs", ROLES_RUST, "role-receiver-only", True, member="len"
    ),
    Row(
        "rust-at-is-not-receiver-only",
        "lib.rs",
        ROLES_RUST,
        "role-receiver-only",
        False,
        member="at",
    ),
    Row("rust-view-is-ui-element", "lib.rs", ROLES_RUST, "role-ui-element", True, member="view"),
    # Tier tags: exempt members need no tag.
    Row("rust-exempt-members-need-no-tag", "src/list.rs", LIST_RUST, "tier-tag", []),
    # Call depth: a chain is counted across impls, and a free chain names its fix.
    Row(
        "free-chain-message-shows-the-fix",
        "src/chain.rs",
        CHAIN_RS,
        "call-depth",
        [
            call_depth_message("step2", 4, "step2 -> step3 -> step4 -> step5 -> step6"),
        ],
    ),
    Row(
        "chain-across-two-inherent-impls",
        "src/job.rs",
        RUST_JOB,
        "call-depth",
        [call_depth_message("run", 4, "run -> load -> parse -> check -> store")],
    ),
)


class RustImpositionTableTests(unittest.TestCase):
    def test_finding_rows(self) -> None:
        check_rows(self, finding_rows(ROWS))

    def test_member_rows(self) -> None:
        check_rows(self, member_rows(ROWS))


if __name__ == "__main__":
    unittest.main()
