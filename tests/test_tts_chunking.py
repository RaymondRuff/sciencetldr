"""Tests for scripts/tts_dialogue.py — one request when one will do.

Run: uv run python -m unittest discover tests

No test here reaches the API. The fake client below returns silence of a
plausible length, so the money is never spent and the plumbing is still
exercised end to end.
"""
from __future__ import annotations

import base64
import sys
import unittest
import wave
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import routine_tools as rt  # noqa: E402
import tts_dialogue as tts  # noqa: E402


# --------------------------------------------------------------------------- #
# fakes
# --------------------------------------------------------------------------- #


# Real durations with small buffers: a ten-minute episode at 24 kHz is 28 MB of
# base64 per request, which makes the suite crawl for no extra coverage.
FAKE_RATE = 4000


@dataclass
class FakeAudio:
    data: str
    sample_rate: int = FAKE_RATE
    channels: int = 1


@dataclass
class FakeUsage:
    total_output_tokens: int | None = None


@dataclass
class FakeInteraction:
    status: str = "completed"
    output_audio: FakeAudio | None = None
    usage: FakeUsage | None = None
    errors: list | None = None


def silence(seconds: float, sample_rate: int = FAKE_RATE) -> str:
    frames = int(seconds * sample_rate) * tts.SAMPLE_WIDTH
    return base64.b64encode(b"\x00" * frames).decode()


@dataclass
class FakeClient:
    """Returns audio proportional to the prompt it was given.

    `truncate_above` mimics the real failure: a request whose audio would run
    past the budget comes back `incomplete`, with the audio it managed.
    """

    truncate_above: float | None = None
    sample_rates: list[int] | None = None
    prompts: list[str] = field(default_factory=list)
    chars_per_second: float = 17.9

    def __post_init__(self) -> None:
        self.interactions = self

    def create(self, **kwargs):  # noqa: ANN003 - mimicking the SDK
        prompt = kwargs["input"]
        self.prompts.append(prompt)
        spoken = len(prompt) - len(tts.DIRECTION)
        seconds = spoken / self.chars_per_second
        rate = FAKE_RATE
        if self.sample_rates:
            rate = self.sample_rates[(len(self.prompts) - 1) % len(self.sample_rates)]
        status = "completed"
        if self.truncate_above is not None and seconds > self.truncate_above:
            status = "incomplete"
            seconds = self.truncate_above
        return FakeInteraction(
            status=status,
            output_audio=FakeAudio(silence(seconds, rate), sample_rate=rate),
            usage=FakeUsage(total_output_tokens=int(seconds * 25)),
        )


# Nadia, Nadia, Theo, Nadia, Theo, Theo, ... — the hosts do not strictly
# alternate, so some boundaries are between two turns by the same speaker and
# choose_cut has a real preference to express.
_PATTERN = ("Nadia", "Nadia", "Theo", "Nadia", "Theo", "Theo", "Nadia", "Theo")
_LONG = ("The authors measured the outcome in every cohort they had and "
         "reported the uncertainty beside it, which is more than most papers "
         "manage, and the effect held in each one. ")
_SHORT = "And in vivo? "


def script(spoken_chars: int) -> list[dict]:
    """Turns adding up to `spoken_chars` spoken characters without going over.

    Never overshoot: a fixture that sails past TARGET_MAX_CHARS would make the
    budget tests pass or fail on the size of its last turn.
    """
    turns: list[dict] = []
    running = 0
    while True:
        i = len(turns)
        text = (_SHORT if i % 5 == 2 else _LONG).strip()
        turn = {"speaker": _PATTERN[i % len(_PATTERN)], "text": text}
        cost = rt.spoken_chars([turn])
        if running + cost > spoken_chars:
            if len(turns) < 4:   # tiny targets still need something to split
                return turns + [turn]
            return turns
        turns.append(turn)
        running += cost


def wav_rate(path: Path) -> int:
    with wave.open(str(path), "rb") as wf:
        return wf.getframerate()


# --------------------------------------------------------------------------- #


class BudgetTests(unittest.TestCase):
    def test_a_script_at_the_top_of_the_window_is_one_request(self):
        """The validator's ceiling and the one-shot budget must agree.

        This is the invariant that keeps the two apart from drifting: raising
        TARGET_MAX_CHARS without re-checking the budget would silently put
        joins back into every episode.
        """
        turns = script(rt.TARGET_MAX_CHARS)
        self.assertGreater(rt.spoken_chars(turns), rt.TARGET_MAX_CHARS - 200,
                           "fixture should sit just under the validator ceiling")
        self.assertEqual(tts.parts_needed(turns), 1)

    def test_the_window_is_not_flush_with_the_one_shot_limit(self):
        """A script the validator accepts must not be one clause from a join."""
        limit = (tts.MAX_REQUEST_SECONDS * tts.ONE_SHOT_HEADROOM
                 * tts.SLOWEST_SPOKEN_CHARS_PER_SECOND)
        self.assertGreater(limit - rt.TARGET_MAX_CHARS, 150,
                           "widen the gap or lower TARGET_MAX_CHARS")

    def test_worst_case_at_the_top_of_the_window_fits_the_budget(self):
        seconds = rt.TARGET_MAX_CHARS / tts.SLOWEST_SPOKEN_CHARS_PER_SECOND
        tokens = seconds * tts.AUDIO_TOKENS_PER_SECOND
        self.assertLess(tokens, tts.OUTPUT_TOKEN_BUDGET)

    def test_an_over_long_script_is_split(self):
        turns = script(int(rt.TARGET_MAX_CHARS * 1.8))
        self.assertGreater(tts.parts_needed(turns), 1)

    def test_parts_needed_never_exceeds_the_cap(self):
        turns = script(rt.TARGET_MAX_CHARS * 20)
        self.assertLessEqual(tts.parts_needed(turns), tts.MAX_PARTS)


class OneShotTests(unittest.TestCase):
    def test_a_normal_episode_is_a_single_request(self):
        turns = script(rt.TARGET_MIN_CHARS)
        client = FakeClient()
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "ep.wav"
            seconds = tts.synthesize(turns, out, client=client)
        self.assertEqual(len(client.prompts), 1, "should be one request, so no joins")
        self.assertGreater(seconds, 0)

    def test_the_whole_script_reaches_the_model(self):
        turns = script(rt.TARGET_MIN_CHARS)
        client = FakeClient()
        with TemporaryDirectory() as tmp:
            tts.synthesize(turns, Path(tmp) / "ep.wav", client=client)
        sent = "".join(client.prompts)
        for turn in turns:
            self.assertIn(turn["text"], sent)

    def test_the_returned_sample_rate_is_what_lands_in_the_wav(self):
        """A rate written into the header wrong plays the audio at the wrong pitch."""
        turns = script(2_000)
        client = FakeClient(sample_rates=[22050])
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "ep.wav"
            tts.synthesize(turns, out, client=client)
            self.assertEqual(wav_rate(out), 22050)


class TruncationTests(unittest.TestCase):
    def test_an_incomplete_status_escalates_instead_of_retrying(self):
        """A too-long request fails identically every time; splitting is the fix."""
        turns = script(rt.TARGET_MIN_CHARS)
        self.assertEqual(tts.parts_needed(turns), 1, "must start as a one-shot")
        # Budget tight enough that one request cannot hold the episode.
        client = FakeClient(truncate_above=tts.MAX_REQUEST_SECONDS * 0.55)
        with TemporaryDirectory() as tmp:
            tts.synthesize(turns, Path(tmp) / "ep.wav", client=client)
        self.assertEqual(len(set(client.prompts)), len(client.prompts),
                         "a truncated prompt was sent again instead of being split")
        self.assertEqual(client.prompts[0], tts.render_prompt(turns),
                         "the first attempt should be the whole episode")

    def test_audio_sitting_on_the_ceiling_is_treated_as_cut_off(self):
        got = tts.Rendered(
            pcm=b"\x00" * int(tts.MAX_REQUEST_SECONDS * FAKE_RATE * tts.SAMPLE_WIDTH),
            sample_rate=FAKE_RATE,
            channels=1,
            output_tokens=tts.OUTPUT_TOKEN_BUDGET,
        )
        with self.assertRaises(tts.Truncated):
            tts.check_not_truncated(got, want_seconds=700, label="")

    def test_a_gross_shortfall_is_treated_as_cut_off(self):
        got = tts.Rendered(pcm=b"\x00" * (FAKE_RATE * tts.SAMPLE_WIDTH * 60),
                           sample_rate=FAKE_RATE, channels=1, output_tokens=1500)
        with self.assertRaises(tts.Truncated):
            tts.check_not_truncated(got, want_seconds=600, label="")

    def test_a_fast_read_is_not_mistaken_for_truncation(self):
        """The fastest episode measured came in at 0.86 of its expected length."""
        seconds = 600 * 0.86
        got = tts.Rendered(
            pcm=b"\x00" * int(seconds * FAKE_RATE * tts.SAMPLE_WIDTH),
            sample_rate=FAKE_RATE, channels=1, output_tokens=int(seconds * 25))
        tts.check_not_truncated(got, want_seconds=600, label="")  # must not raise

    def test_a_transient_error_is_retried(self):
        calls = {"n": 0}

        class Flaky:
            def __init__(self):
                self.interactions = self

            def create(self, **kwargs):  # noqa: ANN003
                calls["n"] += 1
                if calls["n"] < 3:
                    raise RuntimeError("500 backend error")
                return FakeInteraction(output_audio=FakeAudio(silence(60)),
                                       usage=FakeUsage(1500))

        tts.time.sleep = lambda _s: None  # don't actually wait in tests
        got = tts.render(Flaky(), "prompt")
        self.assertEqual(calls["n"], 3)
        self.assertGreater(got.seconds, 0)

    def test_no_audio_in_the_response_is_an_error(self):
        class Empty:
            def __init__(self):
                self.interactions = self

            def create(self, **kwargs):  # noqa: ANN003
                return FakeInteraction(status="completed", output_audio=None)

        tts.time.sleep = lambda _s: None
        with self.assertRaises(RuntimeError):
            tts.render(Empty(), "prompt")


class SplitQualityTests(unittest.TestCase):
    def test_a_split_falls_where_the_speaker_changes(self):
        turns = script(rt.TARGET_MAX_CHARS)
        parts = tts.split_turns(turns, 2)
        self.assertEqual(len(parts), 2)
        last, first = parts[0][-1]["speaker"], parts[1][0]["speaker"]
        self.assertNotEqual(last, first, "a join between two turns by one host is the worst place")

    def test_a_split_keeps_every_turn_exactly_once(self):
        turns = script(rt.TARGET_MAX_CHARS)
        for parts in (2, 3, 4):
            flat = [t for part in tts.split_turns(turns, parts) for t in part]
            self.assertEqual(flat, turns, f"turns lost or duplicated at {parts} parts")

    def test_no_part_is_empty(self):
        turns = script(rt.TARGET_MAX_CHARS)
        for parts in (2, 3, 4):
            for part in tts.split_turns(turns, parts):
                self.assertTrue(part)

    def test_parts_are_roughly_balanced(self):
        turns = script(rt.TARGET_MAX_CHARS)
        sizes = [sum(len(t["text"]) for t in p) for p in tts.split_turns(turns, 2)]
        self.assertLess(max(sizes) / min(sizes), 1.5)

    def test_one_part_is_the_whole_script_untouched(self):
        turns = script(rt.TARGET_MIN_CHARS)
        self.assertEqual(tts.split_turns(turns, 1), [turns])


class JoinTests(unittest.TestCase):
    def test_matching_rates_are_concatenated_as_is(self):
        a = tts.Rendered(b"\x01\x02", tts.SAMPLE_RATE, 1, 10)
        b = tts.Rendered(b"\x03\x04", tts.SAMPLE_RATE, 1, 10)
        pcm, rate = tts.join([a, b])
        self.assertEqual(pcm, b"\x01\x02\x03\x04")
        self.assertEqual(rate, tts.SAMPLE_RATE)
        self.assertEqual(a.seconds, 1 / tts.SAMPLE_RATE)

    def test_a_mismatched_rate_is_resampled_not_silently_appended(self):
        seen = {}

        def fake_resample(pcm, src, dst):
            seen["call"] = (src, dst)
            return b"\xff\xff"

        original, tts.resample = tts.resample, fake_resample
        try:
            a = tts.Rendered(b"\x01\x02", 24000, 1, 10)
            b = tts.Rendered(b"\x03\x04", 22050, 1, 10)
            pcm, rate = tts.join([a, b])
        finally:
            tts.resample = original
        self.assertEqual(seen["call"], (22050, 24000))
        self.assertEqual(rate, 24000)
        self.assertEqual(pcm, b"\x01\x02\xff\xff")


if __name__ == "__main__":
    unittest.main()
