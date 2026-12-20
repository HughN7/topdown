import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))


def parse_yaml_frontmatter(markdown_text: str) -> dict[str, str]:
    lines = markdown_text.splitlines()
    if len(lines) < 3 or lines[0].strip() != "---":
        return {}
    fields: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return fields
        if ":" in line:
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip().strip('"').strip("'")
    return {}


class TestAssetsAndRules(unittest.TestCase):
    def test_resolve_assets_root_from_checkout_and_wheel_bundle(self) -> None:
        from topdown.shell import assets

        checkout_root = assets.resolve_assets_root()
        self.assertEqual(checkout_root.resolve(), ROOT_DIR.resolve())
        base_text = assets.read_asset_text("core/base.md")
        self.assertIn("Topdown Core Specification", base_text)

        with tempfile.TemporaryDirectory() as tmp_dir:
            package_dir = Path(tmp_dir) / "topdown"
            fake_assets = package_dir / "_assets"
            (fake_assets / "core").mkdir(parents=True)
            (fake_assets / "core" / "base.md").write_text("# Bundled Base\n", encoding="utf-8")
            fake_module_file = package_dir / "shell" / "assets.py"

            with mock.patch.object(assets, "__file__", str(fake_module_file)):
                resolved = assets.resolve_assets_root()
                self.assertEqual(resolved.resolve(), fake_assets.resolve())
                self.assertEqual(assets.read_asset_text("core/base.md"), "# Bundled Base\n")

    def test_read_asset_text_rejects_path_traversal(self) -> None:
        from topdown.shell import assets

        bad_paths = (
            "",
            "../pyproject.toml",
            "..\\LICENSE",
            "/etc/passwd",
            "core/../../pyproject.toml",
            "C:\\Windows\\System32\\drivers\\etc\\hosts",
        )
        for bad_path in bad_paths:
            with self.assertRaises(ValueError, msg=f"Expected ValueError for {bad_path!r}"):
                assets.read_asset_text(bad_path)
        with self.assertRaises(ValueError):
            assets.list_asset_files("../")

    def test_rules_cli_list_default_pack_and_errors(self) -> None:
        default_proc = subprocess.run(
            [sys.executable, "-m", "topdown", "rules"],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(default_proc.returncode, 0, msg=default_proc.stderr + default_proc.stdout)
        self.assertIn("Topdown Core Specification", default_proc.stdout)

        list_proc = subprocess.run(
            [sys.executable, "-m", "topdown", "rules", "--list"],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(list_proc.returncode, 0, msg=list_proc.stderr + list_proc.stdout)
        listed_lines = set(list_proc.stdout.splitlines())
        for expected_pack in (
            "core/base.md",
            "languages/python.md",
            "zones/svelte-state.md",
            "guides/refactor-preflight.md",
            "guides/full-refactor.md",
        ):
            self.assertIn(expected_pack, listed_lines)

        full_refactor_proc = subprocess.run(
            [sys.executable, "-m", "topdown", "rules", "full-refactor"],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(
            full_refactor_proc.returncode,
            0,
            msg=full_refactor_proc.stderr + full_refactor_proc.stdout,
        )
        self.assertIn("--refactor-plan", full_refactor_proc.stdout)

        combo_proc = subprocess.run(
            [sys.executable, "-m", "topdown", "rules", "python", "svelte-state"],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(combo_proc.returncode, 0, msg=combo_proc.stderr + combo_proc.stdout)
        self.assertIn("\n---\n", combo_proc.stdout)
        self.assertIn("Python", combo_proc.stdout)
        self.assertIn("Svelte", combo_proc.stdout)

        full_path_proc = subprocess.run(
            [sys.executable, "-m", "topdown", "rules", "languages/rust.md"],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(
            full_path_proc.returncode, 0, msg=full_path_proc.stderr + full_path_proc.stdout
        )
        self.assertIn("Rust", full_path_proc.stdout)

        for bad_args in (["../LICENSE"], ["..\\pyproject.toml"], ["unknown-pack"], ["--bogus"]):
            bad_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "rules", *bad_args],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(
                bad_proc.returncode, 2, msg=f"args={bad_args!r} stdout={bad_proc.stdout!r}"
            )
            self.assertTrue(bad_proc.stderr.strip(), msg=f"Expected stderr for {bad_args!r}")

    def test_rules_table_cli(self) -> None:
        from topdown.core.rule_table import RULE_TABLE, format_rule_line

        def run_rules(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, "-m", "topdown", "rules", *args],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )

        table_proc = run_rules("--table")
        self.assertEqual(table_proc.returncode, 0, msg=table_proc.stderr + table_proc.stdout)
        rows_by_key = {row.key: row for row in RULE_TABLE}
        self.assertIn(format_rule_line(rows_by_key["CANON-01/fn-lines"]), table_proc.stdout)
        self.assertIn(format_rule_line(rows_by_key["CANON-04"]), table_proc.stdout)
        self.assertIn(format_rule_line(rows_by_key["LLM-01"]), table_proc.stdout)
        self.assertEqual(len(table_proc.stdout.splitlines()), len(RULE_TABLE))

        json_proc = run_rules("--table", "--json")
        self.assertEqual(json_proc.returncode, 0, msg=json_proc.stderr + json_proc.stdout)
        payload = json.loads(json_proc.stdout)
        self.assertEqual(payload["schema_version"], 1)
        rows = {row["key"]: row for row in payload["rules"]}
        self.assertEqual(set(rows), {row.key for row in RULE_TABLE})
        self.assertFalse(rows["CANON-04"]["checker"])
        self.assertTrue(rows["CANON-01/fn-lines"]["checker"])

        for bad_args in (("--table", "python"), ("--json",)):
            with self.subTest(args=bad_args):
                self.assertEqual(run_rules(*bad_args).returncode, 2)

    def test_copy_skill_bundle_and_frontmatter(self) -> None:
        from topdown.shell import assets

        self.assertEqual(assets.SKILL_NAMES, ("topdown", "topdown-review", "topdown-refactor"))

        for skill_name in assets.SKILL_NAMES:
            skill_text = assets.read_asset_text(f"skills/{skill_name}/SKILL.md")
            fm = parse_yaml_frontmatter(skill_text)
            self.assertEqual(
                fm.get("name"), skill_name, msg=f"Invalid frontmatter name for {skill_name}"
            )
            self.assertTrue(
                fm.get("description"), msg=f"Missing frontmatter description for {skill_name}"
            )

        refactor_skill_text = assets.read_asset_text("skills/topdown-refactor/SKILL.md")
        self.assertIn("topdown rules full-refactor", refactor_skill_text)
        self.assertIn("topdown rules refactor-preflight", refactor_skill_text)

        with tempfile.TemporaryDirectory() as tmp_dir:
            skills_parent = Path(tmp_dir) / "skills"

            self.assertEqual(
                assets.copy_skill_bundle("topdown", skills_parent, dry_run=True), "would_install"
            )
            self.assertFalse((skills_parent / "topdown").exists())

            self.assertEqual(assets.copy_skill_bundle("topdown", skills_parent), "installed")
            self.assertTrue((skills_parent / "topdown" / "SKILL.md").is_file())
            self.assertTrue(
                (skills_parent / "topdown" / "references" / "core" / "base.md").is_file()
            )
            self.assertTrue(
                (skills_parent / "topdown" / "references" / "languages" / "python.md").is_file()
            )
            self.assertTrue(
                (skills_parent / "topdown" / "references" / "zones" / "prototype.md").is_file()
            )
            self.assertTrue(
                (
                    skills_parent / "topdown" / "references" / "guides" / "refactor-preflight.md"
                ).is_file()
            )

            self.assertEqual(assets.copy_skill_bundle("topdown", skills_parent), "unchanged")

            skill_md = skills_parent / "topdown" / "SKILL.md"
            skill_md.write_text("stale content\n", encoding="utf-8")
            self.assertEqual(
                assets.copy_skill_bundle("topdown", skills_parent, dry_run=True), "would_update"
            )
            self.assertEqual(assets.copy_skill_bundle("topdown", skills_parent), "updated")
            self.assertEqual(
                skill_md.read_text(encoding="utf-8"),
                assets.read_asset_text("skills/topdown/SKILL.md"),
            )

            self.assertEqual(assets.copy_skill_bundle("topdown-review", skills_parent), "installed")
            self.assertTrue((skills_parent / "topdown-review" / "SKILL.md").is_file())
            self.assertFalse((skills_parent / "topdown-review" / "references").exists())
            self.assertEqual(assets.copy_skill_bundle("topdown-review", skills_parent), "unchanged")

            self.assertEqual(
                assets.copy_skill_bundle("topdown-refactor", skills_parent), "installed"
            )
            self.assertTrue((skills_parent / "topdown-refactor" / "SKILL.md").is_file())
            self.assertFalse((skills_parent / "topdown-refactor" / "references").exists())
            self.assertEqual(
                assets.copy_skill_bundle("topdown-refactor", skills_parent), "unchanged"
            )

            with self.assertRaises(ValueError):
                assets.copy_skill_bundle("unknown-skill", skills_parent)

    def test_topdown_audit_skill_is_human_only_where_a_harness_can_hide_it(self) -> None:
        from topdown.shell import assets

        self.assertNotIn("topdown-audit", assets.SKILL_NAMES)
        skill_text = assets.read_asset_text("skills/topdown-audit/SKILL.md")
        fm = parse_yaml_frontmatter(skill_text)
        self.assertEqual(fm.get("name"), "topdown-audit")
        self.assertTrue(fm.get("description"), msg="Missing frontmatter description")
        self.assertEqual(fm.get("disable-model-invocation"), "true")

        for agent in ("claude", "opencode"):
            self.assertIn("topdown-audit", assets.skill_names_for_agent(agent), msg=agent)
        for agent in ("antigravity", "cursor", "generic"):
            self.assertNotIn("topdown-audit", assets.skill_names_for_agent(agent), msg=agent)
            self.assertEqual(assets.skill_names_for_agent(agent), assets.SKILL_NAMES, msg=agent)

        with tempfile.TemporaryDirectory() as tmp_dir:
            skills_parent = Path(tmp_dir) / "skills"
            self.assertEqual(assets.copy_skill_bundle("topdown-audit", skills_parent), "installed")
            installed = (skills_parent / "topdown-audit" / "SKILL.md").read_text(encoding="utf-8")
            self.assertEqual(installed, skill_text)
            self.assertFalse((skills_parent / "topdown-audit" / "references").exists())

    def test_every_bundled_skill_folder_is_known_to_setup(self) -> None:
        from topdown.shell import assets

        bundled = {path.parent.name for path in (ROOT_DIR / "skills").glob("*/SKILL.md")}
        known = set(assets.SKILL_NAMES) | set(assets.HUMAN_ONLY_SKILL_AGENTS)
        self.assertEqual(bundled, known)

    def test_pyproject_packaging_and_rule_doc_clauses(self) -> None:
        pyproject_data = tomllib.loads((ROOT_DIR / "pyproject.toml").read_text(encoding="utf-8"))
        build_system = pyproject_data["build-system"]
        self.assertEqual(build_system["build-backend"], "hatchling.build")
        self.assertIn("hatchling>=1.25", build_system["requires"])

        project = pyproject_data["project"]
        self.assertEqual(project["version"], "0.13.0")
        self.assertIn("questionary>=2.0.0", project["dependencies"])

        wheel_cfg = pyproject_data["tool"]["hatch"]["build"]["targets"]["wheel"]
        self.assertEqual(wheel_cfg["packages"], ["topdown"])
        self.assertEqual(
            wheel_cfg["force-include"],
            {
                "core": "topdown/_assets/core",
                "languages": "topdown/_assets/languages",
                "zones": "topdown/_assets/zones",
                "guides": "topdown/_assets/guides",
                "skills": "topdown/_assets/skills",
            },
        )

        base_text = (ROOT_DIR / "core" / "base.md").read_text(encoding="utf-8")
        self.assertIn("Pre-Code Gate", base_text)
        self.assertIn("smallest complete change", base_text)
        self.assertIn("Load-Calibrated Flat Code", base_text)

        proto_text = (ROOT_DIR / "zones" / "prototype.md").read_text(encoding="utf-8")
        self.assertIn("load-calibrated", proto_text.lower())

        review_skill_text = (ROOT_DIR / "skills" / "topdown-review" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("Review-Loop Circuit Breaker", review_skill_text)
        self.assertIn("LLM-06", review_skill_text)
        self.assertIn("no one-way doors", review_skill_text.lower())


if __name__ == "__main__":
    unittest.main()
