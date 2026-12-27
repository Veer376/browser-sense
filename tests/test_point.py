import contextlib
import io
import json
import unittest

import support

point = support.pw.point


class PointTests(unittest.TestCase):
    def test_config_preserves_label_as_data(self):
        label = '"<b>Total</b>" — before tax\nsecond line'
        options = point.parse_args(["#total", label])
        source = point.code(options)
        encoded = source.split("const config = ", 1)[1].split(";\n", 1)[0]
        self.assertEqual(json.loads(encoded), {"target": "#total", "text": label, "clear": False})

    def test_clear_and_literal_option_like_text(self):
        self.assertTrue(point.parse_args(["--clear"]).clear)
        self.assertEqual(point.parse_args(["--", "#total", "--clear"]).text, "--clear")
        for args in (["#total", "-draft"], ["--json", "#total", "-draft"], ["#total", "-draft", "--json"]):
            self.assertEqual(vars(point.parse_args(args)), {"target": "#total", "text": "-draft", "clear": False})

    def test_args_require_a_target_and_label_or_clear(self):
        for args in ([], ["#total"], ["#total", "  "], ["--clear", "#total", "Label"], ["#total", "--clear"],
                     ["#total", "Label", "more"], ["--unknown", "#total", "Label"]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                point.parse_args(args)
            self.assertEqual(error.exception.code, 2)
