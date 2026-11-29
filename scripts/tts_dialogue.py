"""Synthesize an episode from speaker turns with Gemini multi-speaker TTS.

A whole episode in **one request** is the goal: the two voices then respond to
each other across the entire conversation, and there are no joins at all. Every
join is audible, because each request is an independent generation — the voice
names are pinned but pitch, pace and energy are re-decided from scratch, so the
same host can step half a semitone between one request and the next.

What stops us doing that unconditionally is the model's output budget, not
taste: Gemini TTS caps output at 16,384 tokens and bills audio at 25 tokens per
second, so one request holds about 655 seconds of speech. Episodes written to
the current length target predict at roughly 580 seconds, which fits; a long
one does not. So `synthesize` predicts the duration from the script, asks for
one request when the *worst case* fits, and splits only when it must.

A request that overruns the budget does not raise. It comes back `status:
"incomplete"` with audio that stops early, which would publish an episode that
ends mid-sentence. `render()` therefore checks the status, the returned sample
rate and the duration before accepting any audio, and a truncated request
escalates the split instead of being retried — retrying an over-long request
fails identically every time.

Requires GEMINI_API_KEY.
"""
from __future__ import annotations

import base64
import math
import os
import subprocess
import time
import wave
from dataclasses import dataclass
from pathlib import Path

from google import genai
from mutagen.id3 import COMM, ID3

import routine_tools

# Fixed per host so the show stays recognisable episode to episode.
# Kore reads firm and measured (Nadia, who explains); Achird reads friendly and
# conversational (Theo, who questions).
VOICES = {"Nadia": "Kore", "Theo": "Achird"}

MODEL = os.environ.get("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts")
SAMPLE_RATE = 24000
SAMPLE_WIDTH = 2
CHANNELS = 1
MAX_ATTEMPTS = 4

# --------------------------------------------------------------------------- #
# the single-request ceiling
#
# https://docs.cloud.google.com/text-to-speech/docs/gemini-tts gives the output
# cap as 16,384 tokens; https://cloud.google.com/text-to-speech/pricing gives
# audio as 25 tokens per second. Neither is stated as a duration, so treat the
# product as an estimate: every request logs usage.total_output_tokens, and
# measuring that against the audio it returned is how we replace these two
# numbers with observed ones.
# --------------------------------------------------------------------------- #
OUTPUT_TOKEN_BUDGET = 16_384
AUDIO_TOKENS_PER_SECOND = 25
MAX_REQUEST_SECONDS = OUTPUT_TOKEN_BUDGET / AUDIO_TOKENS_PER_SECOND  # ~655.4

# How much of the budget one request may be asked for. The remainder absorbs
# the error in the two constants above and in the rate below.
ONE_SHOT_HEADROOM = 0.94

# Speaking rate in *spoken* characters per second (routine_tools.spoken_chars),
# measured over episodes 82-104. The slowest is what decides how many requests
# to use, because being wrong in that direction truncates: the fastest episode
# read at 20.8 and the median at 17.9, but episode 92 read at 17.25.
SLOWEST_SPOKEN_CHARS_PER_SECOND = 17.25
TYPICAL_SPOKEN_CHARS_PER_SECOND = routine_tools.SPOKEN_CHARS_PER_MINUTE / 60

# A request asked for less than the ceiling that returns audio sitting on the
# ceiling was cut off there, whatever status says.
CEILING_TOLERANCE = 0.98
# Gross shortfall against the expected duration. Loose on purpose: a fast read
# legitimately comes in at 0.86 of the expected duration, and truncation at the
# ceiling only removes the overflow, so this catches collapse, not trimming.
MIN_DURATION_RATIO = 0.75

MAX_PARTS = 6

DIRECTION = """TTS the following conversation between Nadia and Theo, two hosts \
of a podcast for working scientists. Nadia explains the paper: measured, \
precise, unhurried. Theo asks the questions a skeptical colleague would ask: \
curious, direct, a little dry. This is a real conversation between peers, not \
an announcer reading a script. Natural pacing, natural reactions.

"""


class Truncated(RuntimeError):
    """The model ran out of output budget. Retrying changes nothing: split."""


@dataclass
class Rendered:
    """One request's audio, with what the response said about it."""

    pcm: bytes
    sample_rate: int
    channels: int
    output_tokens: int | None

    @property
    def seconds(self) -> float:
        return len(self.pcm) / (self.sample_rate * SAMPLE_WIDTH * self.channels)


# --------------------------------------------------------------------------- #
# predicting the duration
# --------------------------------------------------------------------------- #


def worst_case_seconds(turns: list[dict]) -> float:
    """Longest the script could plausibly run. Decides the number of requests."""
    return routine_tools.spoken_chars(turns) / SLOWEST_SPOKEN_CHARS_PER_SECOND


def expected_seconds(turns: list[dict]) -> float:
    """What the script should run to. Used to sanity-check what came back."""
    return routine_tools.spoken_chars(turns) / TYPICAL_SPOKEN_CHARS_PER_SECOND


def parts_needed(turns: list[dict]) -> int:
    """How many requests the worst case needs. One whenever one will do."""
    allowance = MAX_REQUEST_SECONDS * ONE_SHOT_HEADROOM
    return max(1, min(MAX_PARTS, math.ceil(worst_case_seconds(turns) / allowance)))


# --------------------------------------------------------------------------- #
# splitting, when it cannot be helped
# --------------------------------------------------------------------------- #


def choose_cut(turns: list[dict], sizes: list[int], target: float, allowance: float,
               taken: set[int]) -> int:
    """The least bad turn boundary near `target` characters.

    A join is least noticeable where the speaker was going to change anyway, so
    a boundary between two turns by the *same* speaker is only used when
    nothing else is near. Among the candidates, the one followed by the longest
    turn wins: a long turn is a new explanation starting, where a fresh
    generation reads as a new paragraph rather than a glitch mid-exchange.
    """
    running = 0
    candidates: list[int] = []
    for i, size in enumerate(sizes):
        if i and abs(running - target) <= allowance and i not in taken:
            candidates.append(i)
        running += size
    if not candidates:
        # No boundary near the target at all: take the nearest unused one.
        running, best, best_dist = 0, 1, float("inf")
        for i, size in enumerate(sizes):
            if i and i not in taken and abs(running - target) < best_dist:
                best, best_dist = i, abs(running - target)
            running += size
        return best
    changes = [i for i in candidates if turns[i]["speaker"] != turns[i - 1]["speaker"]]
    # Longest following turn wins; the earliest of equals, for determinism.
    return max(changes or candidates, key=lambda i: (sizes[i], -i))


def split_turns(turns: list[dict], parts: int) -> list[list[dict]]:
    """Split into `parts` runs of whole turns, balanced, at decent boundaries."""
    if parts <= 1 or len(turns) <= parts:
        return [list(turns)]
    sizes = [len(t["text"]) for t in turns]
    total = sum(sizes)
    allowance = total / parts * 0.18
    taken: set[int] = set()
    for p in range(1, parts):
        taken.add(choose_cut(turns, sizes, total * p / parts, allowance, taken))
    bounds = [0, *sorted(taken), len(turns)]
    return [turns[a:b] for a, b in zip(bounds, bounds[1:]) if b > a]


def render_prompt(chunk: list[dict]) -> str:
    return DIRECTION + "\n".join(f"{t['speaker']}: {t['text']}" for t in chunk)


# --------------------------------------------------------------------------- #
# one request
# --------------------------------------------------------------------------- #

TRUNCATED_STATUSES = {"incomplete", "budget_exceeded"}


def _output_tokens(interaction: object) -> int | None:
    usage = getattr(interaction, "usage", None)
    return getattr(usage, "total_output_tokens", None) if usage else None


def render(client: genai.Client, prompt: str, *, label: str = "") -> Rendered:
    """One TTS request, with the response's own account of it checked.

    Transient failures are retried; a truncated request is not, because the
    same prompt will overrun the same budget every time.
    """
    last_error: Exception | None = None
    for attempt in range(MAX_ATTEMPTS):
        try:
            interaction = client.interactions.create(
                model=MODEL,
                input=prompt,
                response_format={"type": "audio"},
                generation_config={
                    "speech_config": [
                        {"speaker": name, "voice": voice}
                        for name, voice in VOICES.items()
                    ]
                },
            )
            status = getattr(interaction, "status", None)
            tokens = _output_tokens(interaction)
            if status in TRUNCATED_STATUSES:
                raise Truncated(
                    f"{label}status={status}"
                    + (f", {tokens} output tokens" if tokens else "")
                    + f" (budget {OUTPUT_TOKEN_BUDGET})"
                )
            audio = getattr(interaction, "output_audio", None)
            if audio is None or not getattr(audio, "data", None):
                errors = getattr(interaction, "errors", None)
                raise RuntimeError(f"no audio in response (status={status}, errors={errors})")
            return Rendered(
                pcm=base64.b64decode(audio.data),
                # The response states these; do not assume them. A chunk
                # written into the wav header at the wrong rate plays at the
                # wrong speed and pitch for exactly its own stretch of the
                # episode, which is indistinguishable from the model drifting.
                sample_rate=int(getattr(audio, "sample_rate", None) or SAMPLE_RATE),
                channels=int(getattr(audio, "channels", None) or CHANNELS),
                output_tokens=tokens,
            )
        except Truncated:
            raise
        except Exception as exc:  # noqa: BLE001 - the API 500s occasionally
            last_error = exc
            print(f"    [tts] attempt {attempt + 1} failed: {type(exc).__name__}: {exc}")
            if attempt + 1 < MAX_ATTEMPTS:
                time.sleep(2 ** attempt)
    raise RuntimeError(f"request failed after {MAX_ATTEMPTS} attempts: {last_error}")


def check_not_truncated(got: Rendered, want_seconds: float, label: str) -> None:
    """Reject audio that was cut off even though the status looked clean."""
    if got.seconds >= MAX_REQUEST_SECONDS * CEILING_TOLERANCE:
        raise Truncated(
            f"{label}{got.seconds:.0f}s of audio sits on the "
            f"{MAX_REQUEST_SECONDS:.0f}s ceiling — treating as cut off"
        )
    if want_seconds and got.seconds < want_seconds * MIN_DURATION_RATIO:
        raise Truncated(
            f"{label}{got.seconds:.0f}s of audio for a script that should run "
            f"{want_seconds:.0f}s"
        )


# --------------------------------------------------------------------------- #
# assembling
# --------------------------------------------------------------------------- #


def resample(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    """Re-rate raw mono s16 PCM with ffmpeg, which this module already needs."""
    proc = subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-f", "s16le", "-ar", str(src_rate), "-ac", "1", "-i", "pipe:0",
         "-f", "s16le", "-ar", str(dst_rate), "-ac", "1", "pipe:1"],
        input=pcm, capture_output=True, check=True,
    )
    return proc.stdout


def join(parts: list[Rendered]) -> tuple[bytes, int]:
    """Concatenate renders, reconciling any disagreement about sample rate."""
    rate = parts[0].sample_rate
    audio = bytearray()
    for i, part in enumerate(parts, 1):
        pcm = part.pcm
        if part.sample_rate != rate:
            print(f"    [tts] part {i} came back at {part.sample_rate} Hz, not "
                  f"{rate} Hz — resampling")
            pcm = resample(pcm, part.sample_rate, rate)
        audio.extend(pcm)
    return bytes(audio), rate


def write_wave(path: Path, pcm: bytes, sample_rate: int = SAMPLE_RATE) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)


def synthesize(turns: list[dict], wav_path: Path, *, client: genai.Client | None = None) -> float:
    """Render all turns to a wav, in as few requests as the budget allows.

    Returns duration in seconds.
    """
    if client is None:
        if not os.environ.get("GEMINI_API_KEY"):
            raise RuntimeError("GEMINI_API_KEY is not set")
        client = genai.Client()

    want = expected_seconds(turns)
    parts = parts_needed(turns)
    print(f"  [tts] {len(turns)} turns, {routine_tools.spoken_chars(turns):,} spoken chars "
          f"-> ~{want / 60:.1f} min expected, {worst_case_seconds(turns) / 60:.1f} min worst "
          f"case [{MODEL}]")

    while True:
        chunks = split_turns(turns, parts)
        if parts == 1:
            print("  [tts] one request — no joins")
        else:
            print(f"  [tts] {len(chunks)} requests, {len(chunks) - 1} join(s):")
            for i, chunk in enumerate(chunks, 1):
                print(f"    [{i}] {len(chunk)} turns, opens on {chunk[0]['speaker']}")
        try:
            rendered: list[Rendered] = []
            for i, chunk in enumerate(chunks, 1):
                label = f"request {i}/{len(chunks)}: "
                got = render(client, render_prompt(chunk), label=label)
                share = want * sum(len(t["text"]) for t in chunk) / max(
                    1, sum(len(t["text"]) for t in turns))
                check_not_truncated(got, share, label)
                rate = (f"{got.output_tokens / got.seconds:.1f}/s"
                        if got.output_tokens and got.seconds else "unreported")
                print(f"    [{i}/{len(chunks)}] {got.seconds:.0f}s audio, "
                      f"{got.sample_rate} Hz, output tokens {rate}")
                rendered.append(got)
            break
        except Truncated as exc:
            if parts >= MAX_PARTS:
                raise RuntimeError(f"still truncating at {parts} requests: {exc}") from exc
            parts += 1
            print(f"  [tts] truncated: {exc}")
            print(f"  [tts] retrying as {parts} requests")

    pcm, rate = join(rendered)
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    write_wave(wav_path, pcm, rate)
    seconds = len(pcm) / (rate * SAMPLE_WIDTH * CHANNELS)
    total_tokens = sum(r.output_tokens or 0 for r in rendered)
    print(f"  [tts] wrote {wav_path.name} — {seconds / 60:.1f} min from "
          f"{len(rendered)} request(s)"
          + (f", {total_tokens:,} output tokens "
             f"({total_tokens / seconds:.1f}/s)" if total_tokens else ""))
    return seconds


def to_mp3(
    wav_path: Path, mp3_path: Path, *, doi: str = "", title: str = "", issue: int | None = None
) -> None:
    """Encode to mp3, stamping the Issue number and the DOI in the comment tag.

    publish_episode.py reads that comment to pair the audio with its Issue and
    to pull canonical metadata from CrossRef, so the tag is what links this
    episode back to its paper. The Issue number is what makes the pairing
    exact: a paper with no DOI — a white paper — used to leave the comment
    empty, and publishing then fell back to the *oldest* open Issue, which
    would have published under the wrong paper's title and closed the wrong
    Issue.
    """
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav_path)]
    if title:
        cmd += ["-metadata", f"title={title}"]
    cmd += ["-b:a", "128k", "-ac", "1", str(mp3_path)]
    subprocess.run(cmd, check=True)
    stamped = [f"Issue: {issue}"] if issue is not None else []
    stamped += [f"DOI: {doi}"] if doi else []
    if stamped:
        # Not via ffmpeg's `-metadata comment=`: for mp3 it writes a TXXX frame,
        # which publish_episode (reading COMM, as media players do) never saw —
        # the episode would have been paired with the oldest pending Issue.
        tags = ID3(mp3_path)
        tags.setall(
            "COMM",
            [COMM(encoding=3, lang="eng", desc="", text=["; ".join(stamped)])],
        )
        tags.save(mp3_path)
    print(f"  [tts] encoded {mp3_path.name} ({mp3_path.stat().st_size / 1e6:.1f} MB)")
