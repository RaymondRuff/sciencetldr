"""The feed is the same whatever order the disk lists the episodes in.

feed_builder once took lastBuildDate from the last file of an unsorted
directory listing: on 2026-12-11 the live feed claimed it was last built on
16 Oct 2025, though an episode had gone out that morning. And two episode
numbers (46, 52) each came over from rss.com twice, so their order followed
the disk.

Run: uv run python -m unittest discover tests
"""
from __future__ import annotations

import json
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import feed_builder  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
PAGES = "https://raymondruff.github.io/sciencetldr/"


def ep(n, date, name):
    return {
        "guid": name, "title": name, "description": "notes", "pub_date": date,
        "duration_seconds": 60, "episode_number": n, "episode_type": "full", "explicit": "false",
        "enclosure_filename": f"{name}.mp3", "enclosure_length_bytes": 10,
    }


EPISODES = [
    ep(46, "Wed, 30 Jul 2025 23:28:55 GMT", "046-navigating"),
    ep(46, "Wed, 30 Jul 2025 13:01:50 GMT", "046-sliding"),
    ep(108, "Mon, 07 Dec 2026 11:23:25 +0000", "108-engagers"),
    ep(109, "Fri, 11 Dec 2026 11:20:02 +0000", "109-glyphosate"),
    ep(1, "Thu, 16 Oct 2025 00:19:35 GMT", "001-first"),
]


class DeterminismTests(unittest.TestCase):
    channel = json.loads((REPO / "channel.json").read_text(encoding="utf-8"))

    def build(self, episodes):
        return feed_builder.build_feed(self.channel, episodes, PAGES).decode()

    def test_last_build_date_is_the_newest_episode_whatever_the_order(self):
        for _ in range(5):
            shuffled = random.sample(EPISODES, len(EPISODES))
            self.assertIn("<lastBuildDate>Fri, 11 Dec 2026 11:20:02 +0000</lastBuildDate>", self.build(shuffled))

    def test_the_whole_feed_is_the_same_whatever_the_order(self):
        reference = self.build(EPISODES)
        for _ in range(10):
            self.assertEqual(self.build(random.sample(EPISODES, len(EPISODES))), reference)

    def test_a_shared_episode_number_is_ordered_by_date(self):
        xml = self.build(list(reversed(EPISODES)))
        self.assertLess(xml.index("046-sliding.mp3"), xml.index("046-navigating.mp3"))

    def test_the_real_episodes_build_the_same_whatever_the_order(self):
        real = [json.loads(p.read_text(encoding="utf-8")) for p in (REPO / "episodes").glob("*.json")]
        self.assertEqual(self.build(real), self.build(random.sample(real, len(real))))


if __name__ == "__main__":
    unittest.main()
