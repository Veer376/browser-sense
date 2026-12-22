"""The picture at the end of the README: one boat for each star."""
import re
import sys
import unittest
import xml.etree.ElementTree as ElementTree
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import harbor


class HarborTests(unittest.TestCase):
    def boats(self, picture):
        return picture.count('<g class="boat"')

    def test_every_star_is_a_boat(self):
        for stars in (0, 1, 4, 30):
            self.assertEqual(stars, self.boats(harbor.harbor(stars)))

    def test_one_more_boat_is_always_waiting(self):
        for stars in (0, 4, 300):
            self.assertEqual(1, harbor.harbor(stars).count('<g class="next"'))

    def test_a_big_fleet_still_fits_and_says_the_real_number(self):
        picture = harbor.harbor(12345)
        self.assertEqual(harbor.MOST, self.boats(picture))
        self.assertIn("12,345 boats have", picture)
        self.assertIn("1 boat has", harbor.harbor(1))

    def test_github_can_show_it(self):
        picture = harbor.harbor(4)
        ElementTree.fromstring(picture)
        self.assertNotIn("<script", picture)
        self.assertNotRegex(picture, r'(href|src)="(?!#|data:image/png)|url\((?!#)', "GitHub loads nothing from outside a picture")
        names = re.findall(r'\bid="([^"]+)"', picture)
        self.assertEqual(len(names), len(set(names)), "the land and the sea must not share a name")

    def test_a_click_on_the_picture_opens_the_live_harbor(self):
        site = "https://veer376.github.io/browser-sense"
        self.assertIn(f'<a href="{site}/harbor/"><img src="{site}/harbor.svg"', (ROOT / "README.md").read_text(encoding="utf-8"))
        page = ROOT / "website/harbor/index.html"
        for target in re.findall(r'(?:src|href)="(?!https:)([^"#]+)', page.read_text(encoding="utf-8")):
            self.assertTrue((page.parent / target).exists(), f"missing: {target}")

    def test_a_star_never_sends_its_owner_a_failure(self):
        text = (ROOT / ".github/workflows/star.yml").read_text(encoding="utf-8")
        self.assertIn("continue-on-error: true", text)
        self.assertNotIn("concurrency", text, "a cancelled run is reported too")
        self.assertNotIn("uses:", text, "a stranger starts this, so it runs nothing but one command")

    def test_the_same_stars_draw_the_same_picture(self):
        self.assertEqual(harbor.harbor(7), harbor.harbor(7))


if __name__ == "__main__":
    unittest.main()
