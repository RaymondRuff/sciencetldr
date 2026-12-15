"""A paper's title reaches listeners on one line, without the typesetting.

Science deposits titles in Crossref with gene names in italics, pretty-printed
over three lines. Episode 111 went out with that title as it came, so podcast
apps showed "BAP1" stranded on a line of its own, and the one-off reply email
read "<i>BAP1</i>". Episode 91 had the same fault months earlier.

Run: uv run python -m unittest discover tests
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import crossref_lookup  # noqa: E402
import feed_builder  # noqa: E402
from titles import clean_title  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
PAGES = "https://raymondruff.github.io/sciencetldr/"

# Exactly as Crossref returned it for 10.1126/science.aed1271.
BAP1 = ("A tumor-to-brainstem circuit drives sympathetic outflow and myelopoiesis in\n"
        "                    <i>BAP1</i>\n"
        "                    -deficient cancers")
BAP1_CLEAN = ("A tumor-to-brainstem circuit drives sympathetic outflow and "
              "myelopoiesis in BAP1-deficient cancers")


class CleanTitleTests(unittest.TestCase):
    def test_the_title_that_started_this(self):
        self.assertEqual(clean_title(BAP1), BAP1_CLEAN)

    def test_episode_ninety_one(self):
        raw = ("“It’s Like You’re Trying to Defuse a Bomb”:\n"
               "                    <i>Fear, Responsibility, and Shame in Young Men’s Sexual Lives</i>")
        self.assertEqual(
            clean_title(raw),
            "“It’s Like You’re Trying to Defuse a Bomb”: Fear, Responsibility, "
            "and Shame in Young Men’s Sexual Lives")

    def test_other_typesetting_and_entities(self):
        self.assertEqual(clean_title("CO<sub>2</sub> &amp; O<sub>2</sub> in <i>E. coli</i>"),
                         "CO2 & O2 in E. coli")

    def test_a_bare_angle_bracket_is_text(self):
        self.assertEqual(clean_title("Effects at p<0.05 and sizes <5 nm"),
                         "Effects at p<0.05 and sizes <5 nm")

    def test_no_break_spaces_are_typography_and_stay(self):
        # Episode 60's "5T4" antigen and episode 37's "T cell".
        for title in ("A 5 T4-specific engager", "tumour-specific T cell immunity"):
            with self.subTest(title=title):
                self.assertEqual(clean_title(title), title)

    def test_double_spaces_and_padded_brackets_close_up(self):
        self.assertEqual(clean_title("Deep learning  enhances ( in vivo ) prediction ."),
                         "Deep learning enhances (in vivo) prediction.")

    def test_a_spaced_hyphen_is_a_dash_and_stays(self):
        self.assertEqual(clean_title("Before - after"), "Before - after")

    def test_nothing_becomes_empty(self):
        self.assertEqual(clean_title(None), "")
        self.assertEqual(clean_title("  \n "), "")

    def test_a_clean_title_is_left_alone(self):
        self.assertEqual(clean_title(BAP1_CLEAN), BAP1_CLEAN)
        self.assertEqual(clean_title(clean_title(BAP1)), clean_title(BAP1))


class WhereTitlesComeInTests(unittest.TestCase):
    def test_crossref_titles_arrive_clean(self):
        response = mock.Mock(status_code=200)
        response.json.return_value = {"message": {"title": [BAP1], "container-title": ["Science"]}}
        with mock.patch.object(crossref_lookup.requests, "get", return_value=response):
            meta = crossref_lookup.crossref_metadata("10.1126/science.aed1271")
        self.assertEqual(meta["title"], BAP1_CLEAN)


class WhereTitlesGoOutTests(unittest.TestCase):
    def test_the_feed_writes_a_stored_dirty_title_clean(self):
        channel = json.loads((REPO / "channel.json").read_text(encoding="utf-8"))
        ep = {
            "guid": "g", "title": f"Episode 111: {BAP1}", "itunes_title": BAP1,
            "description": "notes", "pub_date": "Tue, 15 Dec 2026 11:19:00 +0000",
            "duration_seconds": 60, "episode_number": 111, "episode_type": "full",
            "explicit": "false", "enclosure_filename": "111-x.mp3", "enclosure_length_bytes": 10,
        }
        xml = feed_builder.build_feed(channel, [ep], PAGES).decode()
        self.assertIn(f"<title><![CDATA[Episode 111: {BAP1_CLEAN}]]></title>", xml)
        self.assertIn(f"<itunes:title><![CDATA[{BAP1_CLEAN}]]></itunes:title>", xml)
        self.assertNotIn("<i>", xml)

    def test_every_stored_episode_title_is_already_clean(self):
        for path in sorted((REPO / "episodes").glob("*.json")):
            episode = json.loads(path.read_text(encoding="utf-8"))
            for key in ("title", "itunes_title"):
                value = episode.get(key)
                if value:
                    with self.subTest(episode=path.name[:3], key=key):
                        self.assertEqual(value, clean_title(value))


if __name__ == "__main__":
    unittest.main()
