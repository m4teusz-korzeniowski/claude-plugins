"""Checks that the marketplace, plugin manifests, skills and hooks fit together."""
import glob
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8", newline="") as handle:
        return handle.read()


def frontmatter(text):
    match = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    if not match:
        return None
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


class LayoutTest(unittest.TestCase):
    def setUp(self):
        self.marketplace = json.loads(read(".claude-plugin/marketplace.json"))
        self.plugins = self.marketplace["plugins"]

    def test_every_json_file_parses(self):
        for path in glob.glob(os.path.join(ROOT, "**", "*.json"), recursive=True) + glob.glob(
            os.path.join(ROOT, ".claude-plugin", "*.json")
        ):
            with self.subTest(path=os.path.relpath(path, ROOT)):
                with open(path, encoding="utf-8") as handle:
                    json.load(handle)

    def test_marketplace_lists_every_plugin_directory(self):
        listed = {os.path.normpath(plugin["source"]) for plugin in self.plugins}
        present = {os.path.normpath(os.path.join("plugins", name)) for name in os.listdir(os.path.join(ROOT, "plugins"))}
        self.assertEqual(listed, present)

    def test_plugin_manifests_match_the_marketplace(self):
        for plugin in self.plugins:
            with self.subTest(plugin=plugin["name"]):
                manifest = json.loads(read(os.path.join(plugin["source"], ".claude-plugin", "plugin.json")))
                self.assertEqual(manifest["name"], plugin["name"])
                self.assertNotIn("version", manifest, "without a version, every commit is an update")

    def test_skills_have_matching_names_and_descriptions(self):
        for path in glob.glob(os.path.join(ROOT, "plugins", "*", "skills", "*", "SKILL.md")):
            with self.subTest(skill=os.path.relpath(path, ROOT)):
                fields = frontmatter(read(path))
                self.assertIsNotNone(fields, "missing frontmatter")
                self.assertEqual(fields.get("name"), os.path.basename(os.path.dirname(path)))
                self.assertGreater(len(fields.get("description", "")), 40)

    def test_skills_have_no_positional_placeholders(self):
        # Claude Code replaces $0, $1, ... in a skill with its arguments, which breaks shell snippets
        # such as awk '$1 == "x"'. Only $ARGUMENTS is meant to be substituted.
        for path in glob.glob(os.path.join(ROOT, "plugins", "*", "skills", "**", "*.md"), recursive=True):
            with self.subTest(skill=os.path.relpath(path, ROOT)):
                self.assertIsNone(re.search(r"\$[0-9]", read(path)))

    def test_agents_have_matching_names_and_descriptions(self):
        for path in glob.glob(os.path.join(ROOT, "plugins", "*", "agents", "*.md")):
            with self.subTest(agent=os.path.relpath(path, ROOT)):
                fields = frontmatter(read(path))
                self.assertIsNotNone(fields, "missing frontmatter")
                self.assertEqual(fields.get("name"), os.path.splitext(os.path.basename(path))[0])
                self.assertTrue(fields.get("description", "").startswith("Use this agent"))
                self.assertIn("model", fields)

    def test_plugin_root_references_exist(self):
        for path in glob.glob(os.path.join(ROOT, "plugins", "*", "**", "*.md"), recursive=True):
            plugin_root = os.path.join(ROOT, "plugins", os.path.relpath(path, os.path.join(ROOT, "plugins")).split(os.sep)[0])
            for reference in re.findall(r"\$\{CLAUDE_PLUGIN_ROOT\}/([\w./-]+)", read(path)):
                with self.subTest(file=os.path.relpath(path, ROOT), reference=reference):
                    self.assertTrue(os.path.exists(os.path.join(plugin_root, reference)))

    def test_hook_commands_point_to_existing_scripts(self):
        for path in glob.glob(os.path.join(ROOT, "plugins", "*", "hooks", "hooks.json")):
            plugin_root = os.path.dirname(os.path.dirname(path))
            hooks = json.loads(read(path))["hooks"]
            for groups in hooks.values():
                for group in groups:
                    for hook in group["hooks"]:
                        for script in re.findall(r"[\w./-]+\.(?:sh|py)", hook["command"]):
                            script = script.lstrip("/")
                            candidates = [os.path.join(plugin_root, script), os.path.join(plugin_root, "scripts", script)]
                            with self.subTest(hook=hook["command"], script=script):
                                self.assertTrue(any(os.path.isfile(c) for c in candidates))

    def test_text_files_use_lf(self):
        for path in glob.glob(os.path.join(ROOT, "plugins", "**", "*.*"), recursive=True):
            if os.path.isfile(path) and path.endswith((".md", ".json", ".py", ".sh")):
                with self.subTest(path=os.path.relpath(path, ROOT)):
                    with open(path, "rb") as handle:
                        self.assertNotIn(b"\r\n", handle.read())


if __name__ == "__main__":
    unittest.main()
