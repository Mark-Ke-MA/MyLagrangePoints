import unittest
import tomllib
from lagrange_runtime.mcp_config import merge

SNIPPET = '[mcp_servers.mqelite]\ncommand="python"\n[mcp_servers.mqelite.env]\nPYTHONPATH="new-release"\n'

class MergeTests(unittest.TestCase):
    def test_add_replace_and_repeat_preserve_other_settings(self):
        original = 'model="test"\n[mcp_servers.other]\ncommand="retained"\n'
        first = merge(original, SNIPPET.replace('new-release', 'old-release'))
        second = merge(first + '\n[projects.test]\ntrust_level="trusted"\n', SNIPPET)
        parsed = tomllib.loads(second)
        self.assertEqual(parsed['mcp_servers']['mqelite']['env']['PYTHONPATH'], 'new-release')
        self.assertEqual(parsed['mcp_servers']['other']['command'], 'retained')
        self.assertEqual(parsed['projects']['test']['trust_level'], 'trusted')
        self.assertEqual(merge(second, SNIPPET), second)

    def test_inline_representation_refused(self):
        with self.assertRaises(ValueError):
            merge('[mcp_servers]\nmqelite={command="custom"}\n', SNIPPET)

    def test_snippet_cannot_modify_other_servers(self):
        with self.assertRaises(ValueError):
            merge('', SNIPPET + '\n[mcp_servers.other]\ncommand="unrelated"\n')
