"""Read-only function excerpts from Git snapshots, independent of disk state."""

import unittest

from core.git_changes import _definition_excerpt


class GitDefinitionTests(unittest.TestCase):
    def test_qualified_method_and_async_function_use_normalized_physical_lines(self):
        # A form feed and U+2028 inside a comment do not advance Python lineno.
        text = ("# \f\u2028\r\nraise AssertionError('must not run')\r\n"
                "async def calculate(): return 10\r\n"
                "class Tax:\r\n    @classmethod\r\n    async def calculate(cls):\r\n"
                "        return 42\r\n\r\nclass Other:\r\n    def calculate(self): pass\r\n")
        raw = text.encode("utf-8-sig")
        path = "目录/Tax & 利率.py"
        self.assertEqual(_definition_excerpt(raw, path, "Tax.calculate"), {
            "start_line": 6, "definition_line": 6, "end_line": 7, "truncated": False,
            "lines": ["    async def calculate(cls):", "        return 42"]})
        self.assertEqual(_definition_excerpt(raw, path, "calculate")["lines"],
                         ["async def calculate(): return 10"])
        self.assertEqual(_definition_excerpt(raw, path, "Other.calculate")["start_line"], 10)

    def test_no_fallback_to_nested_duplicate_rebound_or_unavailable_names(self):
        for raw, name in [
            (b"def outer():\n    def f(): pass", "f"),
            (b"class A:\n    def f(self): pass", "f"),
            (b"class A:\n    def f(self): pass\n    f = 1", "A.f"),
            (b"def f(): pass\ndef f(): pass", "f"),
            (b"def f(): pass\nf = 1", "f"),
            (b"from other import *\ndef f(): pass", "f"),
            (b"# def f(): pass", "f"),
            (b"def f(: pass", "f"),
            (b"def f(): pass\n#\xff", "f"),
            (b"def f(): pass\n#" + b"x" * (256 * 1024), "f"),
        ]:
            with self.subTest(source=raw[:50], name=name):
                self.assertIsNone(_definition_excerpt(raw, "src/a.py", name))
        self.assertIsNone(_definition_excerpt(b"def f(): pass", "sample.txt", "f"))

    def test_line_and_character_limits_preserve_true_end_line(self):
        for length in (40, 41):
            raw = b"# header\ndef f():\n" + b"    pass\n" * (length - 1)
            result = _definition_excerpt(raw, "src/a.py", "f")
            self.assertEqual(result["end_line"], length + 1)
            self.assertEqual(len(result["lines"]), 40)
            self.assertEqual(result["truncated"], length > 40)
        for length in (500, 501):
            line = "def f(): pass  #".ljust(length, "猫")
            result = _definition_excerpt(line.encode(), "src/a.py", "f")
            self.assertEqual(result["lines"], [line[:500]])
            self.assertEqual(result["truncated"], length > 500)
