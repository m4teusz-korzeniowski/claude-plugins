"""Tests for plugins/gitlab-to-github/scripts/variable_names.py."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "plugins", "gitlab-to-github", "scripts"))

import variable_names  # noqa: E402

PAGE_ONE = '[{"key": "TOKEN", "value": "secret-1", "protected": true, "masked": true, "environment_scope": "*"}]'
PAGE_TWO = '[{"key": "URL", "value": "secret-2", "protected": false, "masked": false, "environment_scope": "prod"}]'


class VariableNamesTest(unittest.TestCase):
    def test_concatenated_pages_lose_their_values(self):
        items = variable_names.strip_values(variable_names.parse_pages(PAGE_ONE + "\n" + PAGE_TWO))
        self.assertEqual([item["key"] for item in items], ["TOKEN", "URL"])
        self.assertNotIn("secret", repr(items))
        self.assertEqual(items[1], {"key": "URL", "protected": False, "masked": False, "environment_scope": "prod"})

    def test_single_page_and_empty_input(self):
        self.assertEqual(len(variable_names.parse_pages(PAGE_ONE)), 1)
        self.assertEqual(variable_names.parse_pages("  \n"), [])


if __name__ == "__main__":
    unittest.main()
