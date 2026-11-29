"""Tools for writing an episode script from a Claude Code routine.

A routine writes the script on the Claude subscription instead of the API, so
it has none of the API pipeline's guarantees: no enforced output schema, no
token accounting. These commands supply the mechanical parts instead. Two
routines use them: a writer (prompts/routine_writer.md) and, in a separate
session, a checker (prompts/routine_checker.md).

  context   Gather what the writer needs for one Issue into a scratch folder
            outside the repo: the paper's full text (never committed — it may
            be paywalled), the Issue metadata, and an index of past episodes.
  validate  Check a finished script against the rules that can be checked
            without judgment, including its estimated *spoken* length and
            that it is written for the ear (no digits, bare acronyms or
            symbols). Exits non-zero, listing every problem.
  render    Write a readable .script.md beside the JSON.
  queue     List the Issues the writer may take today, best first, with the
            reason for every Issue it may not. Selection is mechanical, so it
            lives here rather than in a prompt.
  park      Label an Issue (needs-pdf, generation-failed) and optionally
            comment on it. The label is the routines' memory: whatever they
            have already reported, they skip, so nothing is reported twice.

Needs no API key. GitHub is read and written over REST with `gh api` when it
is available, and read over the unauthenticated REST API otherwise. Never
GraphQL: a routine's sandbox refuses it, which rules out gh's own
issue and pr subcommands.

Usage:
  python scripts/routine_tools.py queue
  python scripts/routine_tools.py context --issue 41 --out /tmp/episode
  python scripts/routine_tools.py validate --stage draft /tmp/episode/draft.script.json
  python scripts/routine_tools.py park --issue 41 --label needs-pdf --note /tmp/episode/note.md
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
CARDS_DIR = ROOT / "memory" / "cards"
REPO = "RaymondRuff/sciencetldr"

METADATA_RE = re.compile(
    r"<!-- METADATA -->\s*```json\s*(.*?)```\s*<!-- /METADATA -->", re.DOTALL
)

# Length is measured in *spoken* characters (see spoken_form). Fitted on the
# twelve API-written episodes with audio (episodes 82-93): 1,075 spoken
# characters per minute of published audio, against which written characters
# correlated with runtime at r=0.31 and spoken ones at r=0.69.
SPOKEN_CHARS_PER_MINUTE = 1075

# !! These are SPOKEN characters. Do not read them as the written-character
# !! window of 10,200-10,800 that stood until 2026-11-17 — the numbers are
# !! adjacent by coincidence and that one was a units error (10.2-10.8
# !! *minutes* written down as characters), which made every script fail
# !! validation for being short and then get stretched.
#
# The ceiling is now the TTS model's, not taste. Gemini TTS caps one request at
# 16,384 output tokens, ~655 s of audio, and every join between requests is
# audible because each one is an independent generation. tts_dialogue asks for
# at most 94% of that budget in one request, and the slowest episode ever
# measured read at 17.25 spoken characters per second, so one request holds
# about 10,626 spoken characters. A longer script gets split, and seams.
#
# TARGET_MAX_CHARS stays a few hundred characters under that, not flush with
# it: at 10,600 the two numbers were 26 characters apart, so one extra clause
# anywhere would have put joins back into an episode that passed validation.
# tests/test_tts_chunking.py asserts the gap is still there.
#
# Episodes 82-104 averaged 10.5 minutes against a window whose top was 103% of
# the budget: 8 of those 23 would have overrun a single request. This window
# costs about a minute of episode and buys seamless audio every week.
TARGET_MIN_CHARS = 9_900
TARGET_MAX_CHARS = 10_400
MAX_TURN_CHARS = 900  # written characters: the TTS chunker counts these
MAX_CALLBACKS = 3
SPEAKERS = ("Nadia", "Theo")

# The register rules of prompts/host_dialogue.md that a regex can enforce.
HYPE = [
    r"revolution(?:ary|i[sz]es?|i[sz]ing)", r"game[- ]chang", r"paradigm shift",
    r"breakthrough", r"landmark", r"holy grail", r"transformative", r"groundbreaking",
    r"changes everything", r"a new era", r"mind[- ]blowing", r"\bstunning\b",
]
SHOW_FRAMING = [
    r"our usual (?:beat|territory|lane)", r"usual beat", r"outside our (?:lane|field|wheelhouse)",
    r"not our (?:normal|usual)", r"(?:protein|immunology|antibody)[a-z ]* podcast",
    r"far from our",
]

# Numbers in the dialogue (prompts/host_dialogue.md, "Numbers — few, and
# chosen"). A listener hears a figure once, with no page to look back at, so
# the show speaks few of them and says what the rest amount to. The budget is
# the warning; the ceiling is what a recital looks like. Measured: episode 95
# spoke about nine figures a minute with eight in one turn, against under one
# and a half a minute for the episode this register is modelled on.
NUMBER_BUDGET = 25
NUMBER_CEILING = 40
PER_TURN_BUDGET = 2
PER_TURN_CEILING = 5
DECIMAL_BUDGET = 6
DECIMAL_CEILING = 12

# Statistical apparatus nobody can hold in their head while listening. The
# hosts say what it implies instead; talking about spread and overlap in words
# is fine, which is why "error bars" is not here.
APPARATUS_RE = re.compile(
    r"confidence interval|\bp[ -]values?\b|standard deviations?|standard errors?"
    r"|plus or minus|\binterquartile\b",
    re.IGNORECASE,
)

_UNITS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}
_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}
_NUMBER_WORD = "|".join(list(_TENS) + list(_UNITS) + ["hundred", "and", "a"])
EPISODE_REF_RE = re.compile(
    rf"\bepisodes?\s+((?:\d+|{_NUMBER_WORD})(?:[\s-]+(?:\d+|{_NUMBER_WORD}))*)",
    re.IGNORECASE,
)


def spoken_number(phrase: str) -> int | None:
    """'seventy-four' -> 74, 'one hundred and two' -> 102, '74' -> 74."""
    phrase = phrase.strip().lower()
    if phrase.isdigit():
        return int(phrase)
    total = 0
    seen = False
    for word in re.split(r"[\s-]+", phrase):
        if word in ("and", "a"):
            continue
        if word == "hundred":
            total = (total or 1) * 100
        elif word in _TENS:
            total += _TENS[word]
        elif word in _UNITS:
            total += _UNITS[word]
        else:
            return None
        seen = True
    return total if seen else None


# --------------------------------------------------------------------------- #
# spoken form
#
# Runtime depends on what the voices say, not on what the text looks like:
# "12,779" is six characters but forty spoken ones. Counting written characters
# let the prototype hit the window by switching to digits. Length is therefore
# measured on the text as it would be read aloud.
# --------------------------------------------------------------------------- #

_ONES = [
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
    "seventeen", "eighteen", "nineteen",
]
_TENS_WORDS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_SCALES = [(10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (1000, "thousand")]
LETTER_NAMES = {
    "A": "ay", "B": "bee", "C": "see", "D": "dee", "E": "ee", "F": "ef", "G": "gee",
    "H": "aitch", "I": "eye", "J": "jay", "K": "kay", "L": "el", "M": "em", "N": "en",
    "O": "oh", "P": "pee", "Q": "cue", "R": "ar", "S": "ess", "T": "tee", "U": "you",
    "V": "vee", "W": "double-you", "X": "ex", "Y": "why", "Z": "zee",
}
SYMBOL_WORDS = {
    "%": " percent", "&": " and ", "+": " plus ", "=": " equals ", "<": " less than ",
    ">": " greater than ", "±": " plus or minus ", "×": " times ", "~": " about ",
    "°": " degrees", "/": " slash ", "µ": "micro", "μ": "micro",
}
GREEK = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "ζ": "zeta",
    "η": "eta", "θ": "theta", "κ": "kappa", "λ": "lambda", "ν": "nu", "ξ": "xi",
    "π": "pi", "ρ": "rho", "σ": "sigma", "τ": "tau", "φ": "phi", "χ": "chi",
    "ψ": "psi", "ω": "omega", "Δ": "delta", "Σ": "sigma", "Ω": "omega",
}
# Bracketed delivery directions such as [thoughtful] are performed, not spoken.
AUDIO_TAG_RE = re.compile(r"\[[a-z][a-z ,'-]*\]", re.IGNORECASE)
DOI_RE = re.compile(r"\b10\.\d{4,9}/\S+[^\s.,;:!?)\"'”’]")
NUMBER_RE = re.compile(r"\d+(?:,\d{3})+(?:\.\d+)?|\d*\.\d+|\d+")
# Two or more capitals together: CD4, HLA, CRISPR, mTORC1. Hyphenated spellings
# (C-D-four) and single capitals are fine.
ACRONYM_RE = re.compile(r"\b[A-Za-z]*[A-Z]{2,}[A-Za-z0-9]*\b")
SPELLED_LETTERS_RE = re.compile(r"\b[A-Z](?:-[A-Z])+\b")
ACRONYM_ALLOWED = {"TLDR"}  # the show's name, required verbatim in the cold open
SYMBOL_RE = re.compile("[" + re.escape("".join(SYMBOL_WORDS) + "".join(GREEK)) + "]")


def number_words(n: int) -> str:
    """12779 -> 'twelve thousand seven hundred seventy-nine'."""
    if n < 20:
        return _ONES[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return _TENS_WORDS[tens] + (f"-{_ONES[ones]}" if ones else "")
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        return f"{_ONES[hundreds]} hundred" + (f" {number_words(rest)}" if rest else "")
    for value, name in _SCALES:
        if n >= value:
            head, rest = divmod(n, value)
            return f"{number_words(head)} {name}" + (f" {number_words(rest)}" if rest else "")
    raise ValueError(n)


def _speak_number(token: str) -> str:
    whole, _, frac = token.replace(",", "").partition(".")
    if not frac and "," not in token and len(whole) == 4 and 1100 <= int(whole) <= 2099:
        # A bare four-digit number in this range is almost always a year.
        head, tail = divmod(int(whole), 100)
        if tail == 0:
            return f"{number_words(head)} hundred"
        if head == 20 and tail < 10:
            return f"two thousand {number_words(tail)}"
        return f"{number_words(head)} {'oh ' if tail < 10 else ''}{number_words(tail)}"
    words = number_words(int(whole)) if whole else "zero"
    if frac:
        words += " point " + " ".join(_ONES[int(d)] for d in frac)
    return words


def _speak_doi(match: re.Match) -> str:
    out = []
    for ch in match.group(0):
        if ch.isdigit():
            out.append(_ONES[int(ch)])
        elif ch == ".":
            out.append("dot")
        elif ch == "/":
            out.append("slash")
        elif ch.isalpha():
            out.append(ch)
    return " ".join(out)


def _speak_letters(letters: str) -> str:
    return " ".join(LETTER_NAMES.get(c.upper(), c) for c in letters)


def _speak_acronym(match: re.Match) -> str:
    token = match.group(0)
    if token in ACRONYM_ALLOWED:
        return _speak_letters(token)
    # Capitals are read as letters, digits as numbers, lowercase as written.
    parts = re.findall(r"[A-Z]+|[a-z]+|\d+", token)
    return " ".join(
        _speak_letters(p) if p.isupper() else _speak_number(p) if p.isdigit() else p
        for p in parts
    )


def spoken_form(text: str) -> str:
    """The text roughly as the voices will say it."""
    text = AUDIO_TAG_RE.sub("", text)
    text = DOI_RE.sub(_speak_doi, text)
    text = SPELLED_LETTERS_RE.sub(lambda m: _speak_letters(m.group(0).replace("-", "")), text)
    text = ACRONYM_RE.sub(_speak_acronym, text)
    text = NUMBER_RE.sub(lambda m: f" {_speak_number(m.group(0))} ", text)
    text = SYMBOL_RE.sub(lambda m: f" {SYMBOL_WORDS.get(m.group(0)) or GREEK[m.group(0)]} ", text)
    return re.sub(r"\s+", " ", text).strip()


def spoken_chars(turns: list[dict]) -> int:
    return sum(len(spoken_form(t["text"])) for t in turns)


# --------------------------------------------------------------------------- #
# numbers against the paper
#
# Spelling numbers for the voices costs the one check a machine can do on a
# science script: whether a figure is in the paper at all. "13/26" could be
# grepped; "thirteen of twenty-six" cannot. So render the paper's numbers into
# the same spoken words and compare there. A miss is a warning, not an error —
# a spoken figure can be a legitimate rounding ("about two million" for
# 2,035,311) — but it tells the checker which numbers to look up rather than
# leaving it to read every one.
# --------------------------------------------------------------------------- #

_NUMBER_VOCAB = (
    set(_ONES)
    | {w for w in _TENS_WORDS if w}
    | {name for _, name in _SCALES}
    | {"hundred", "point", "oh", "negative", "minus"}
)
# Longest runs of number words: "zero point three six six", "twenty twenty-six".
SPOKEN_NUMBER_RE = re.compile(
    r"\b(?:" + "|".join(sorted(_NUMBER_VOCAB, key=len, reverse=True)) + r")"
    r"(?:[ -](?:" + "|".join(sorted(_NUMBER_VOCAB, key=len, reverse=True)) + r"))*\b",
    re.IGNORECASE,
)


SCALE_WORDS = {name for _, name in _SCALES}
# "22 million" in the paper is one figure written two ways; the digits alone
# speak as "twenty-two", so the scale word has to be carried across too.
PAPER_NUMBER_RE = re.compile(
    # NUMBER_RE is an alternation; group it before appending the suffix, or
    # the suffix binds to its last branch only. The lookahead keeps "5kb"
    # from reading as five thousand.
    r"(?:" + NUMBER_RE.pattern + r")\s*"
    r"(?:%|percent|million|billion|trillion|thousand|M|K|bn)?(?![A-Za-z])",
    re.IGNORECASE,
)
_SUFFIX_WORDS = {"m": "million", "k": "thousand", "bn": "billion", "%": "percent"}


TWO_THOUSANDS_RE = re.compile(r"two thousand(?: and)?(?: [a-z-]+){0,2}", re.IGNORECASE)


def looks_like_year(phrase: str) -> bool:
    """Whether a spoken phrase is a date rather than a finding.

    A spoken year runs "nineteen ninety-six", "twenty twenty-four", "twenty oh
    nine" or "two thousand nine": after the century the next word is always a
    tens word or "oh". That is what keeps a real figure — "twenty three
    percent", "twenty five thousand cells" — from being mistaken for a year.
    """
    if TWO_THOUSANDS_RE.fullmatch(phrase):
        return True
    words = phrase.lower().split()
    return (
        len(words) > 1
        and words[0] in ("nineteen", "twenty")
        and (words[1] == "oh" or words[1] in _TENS)
    )


def _normalise_spoken(phrase: str) -> str:
    phrase = re.sub(r"[\s-]+", " ", phrase.strip().lower())
    # The hosts drop the leading zero of a decimal: "point three nine".
    return re.sub(r"^zero point", "point", phrase)


def paper_spoken_numbers(paper_text: str) -> set[str]:
    """Every number in the paper, in the words the voices would say.

    Each figure is recorded with and without its scale word, since the script
    may say either "twenty-two million" or "twenty-two".
    """
    spoken = set()
    for match in PAPER_NUMBER_RE.finditer(paper_text):
        digits = NUMBER_RE.match(match.group(0))
        if not digits:
            continue
        words = _speak_number(digits.group(0))
        spoken.add(_normalise_spoken(words))
        suffix = match.group(0)[digits.end():].strip().lower()
        suffix = _SUFFIX_WORDS.get(suffix, suffix)
        if suffix in SCALE_WORDS:
            spoken.add(_normalise_spoken(f"{words} {suffix}"))
    return spoken


def figure_phrases(turns: list[dict]) -> list[tuple[int, str]]:
    """Every spoken figure in the dialogue, as (turn index, spoken phrase).

    A "figure" is a quantity a listener would hear as data. Single small words
    are skipped: "one line", "two guides" and "the third act" are prose, not
    findings. The DOI in the sign-off and episode callbacks are not findings
    either, and years are dates.
    """
    found: list[tuple[int, str]] = []
    for index, turn in enumerate(turns):
        text = AUDIO_TAG_RE.sub("", str(turn.get("text", "")))
        if "D-O-I" in text:
            text = text.split("D-O-I")[0]
        text = EPISODE_REF_RE.sub(" ", text)
        for match in SPOKEN_NUMBER_RE.finditer(text):
            phrase = _normalise_spoken(match.group(0))
            if len(phrase.split()) == 1:
                value = spoken_number(phrase)
                if value is None or value < 20:
                    continue  # prose, not a figure
            if looks_like_year(phrase):
                continue  # "twenty twenty-six" is a date, not a result
            found.append((index, phrase))
    return found


def check_number_register(turns: list[dict]) -> tuple[list[str], list[str]]:
    """(errors, warnings) on how many figures the dialogue speaks, and how dense.

    Over budget is a warning: the writer should cut, but one figure too many
    does not break an episode. Past the ceiling it is a table being read
    aloud, and the validator refuses it. Judgment — whether each figure earns
    the reaction it gets — stays with the checker; only the counting is here.
    """
    errors: list[str] = []
    warnings: list[str] = []
    figures = figure_phrases(turns)
    decimals = [phrase for _, phrase in figures if "point" in phrase.split()]
    per_turn = Counter(index for index, _ in figures)
    crowded = sorted(i for i, n in per_turn.items() if n > PER_TURN_BUDGET)

    def judge(count: int, budget: int, ceiling: int, message: str) -> None:
        if count > ceiling:
            errors.append(message)
        elif count > budget:
            warnings.append(message)

    judge(
        len(figures), NUMBER_BUDGET, NUMBER_CEILING,
        f"{len(figures)} spoken figures, against a budget of {NUMBER_BUDGET} "
        "for the episode: say what the rest amount to instead — a comparison "
        "('about twice as fast'), a scale ('low picomolar') or a movement "
        "('barely moved')",
    )
    judge(
        len(decimals), DECIMAL_BUDGET, DECIMAL_CEILING,
        f"{len(decimals)} decimals spoken ({', '.join(repr(d) for d in decimals[:6])}"
        f"{' …' if len(decimals) > 6 else ''}), against a budget of "
        f"{DECIMAL_BUDGET}: a decimal place cannot be held by ear, so round it "
        "or give the comparison",
    )
    worst = max(per_turn.values(), default=0)
    if crowded:
        judge(
            worst, PER_TURN_BUDGET, PER_TURN_CEILING,
            f"turn(s) {', '.join(str(i) for i in crowded)} carry more than "
            f"{PER_TURN_BUDGET} figures (worst: {worst}); a turn that stacks "
            "values is a table read aloud",
        )
    spoken = "\n".join(AUDIO_TAG_RE.sub("", str(t.get("text", ""))) for t in turns)
    apparatus = sorted({m.group(0).lower() for m in APPARATUS_RE.finditer(spoken)})
    if apparatus:
        errors.append(
            f"statistical apparatus read aloud ({', '.join(apparatus)}): say what "
            "it implies — 'the range is wide enough that no effect is still on "
            "the table', 'that one's well clear of chance'"
        )
    return errors, warnings


def numbers_not_in_paper(turns: list[dict], paper_text: str) -> list[str]:
    """Spoken figures with no matching number in the paper, in order, deduped."""
    known = paper_spoken_numbers(paper_text)
    missing: list[str] = []
    for _, phrase in figure_phrases(turns):
        if phrase not in known and phrase not in missing:
            missing.append(phrase)
    return missing


def unspoken_forms(text: str) -> list[str]:
    """Written forms the voices could read more than one way."""
    found = [m.group(0).rstrip(".,;:!?)\"'”’") for m in re.finditer(r"\S*\d\S*", text)]
    found += [
        m.group(0) for m in ACRONYM_RE.finditer(text) if m.group(0) not in ACRONYM_ALLOWED
        and not any(m.group(0) in f for f in found)
    ]
    found += [m.group(0) for m in SYMBOL_RE.finditer(AUDIO_TAG_RE.sub("", text))
              if not any(m.group(0) in f for f in found)]
    return found


def load_cards() -> list[dict]:
    cards = []
    for path in sorted(CARDS_DIR.glob("*.json")):
        try:
            cards.append(json.loads(path.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            continue
    return sorted(cards, key=lambda c: c.get("episode_number", 0))


# --------------------------------------------------------------------------- #
# context
# --------------------------------------------------------------------------- #


def fetch_issue(number: int) -> dict:
    import requests

    resp = requests.get(
        f"https://api.github.com/repos/{REPO}/issues/{number}",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "sciencetldr"},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


STRANDS = {
    "monday-digest": "Monday episode — paired with the weekly digest; this was its top-scoring paper",
    # No longer produced: r/science stopped being a source on 2026-11-29.
    # Kept because twenty-eight published episodes carry this label and their
    # show notes and feed entries are rendered from it.
    "friday-reddit": "Friday episode — the week's top paper on r/science",
    "friday-trending": "Friday episode — the week's most-discussed paper on PubMed",
    "one-off": "no strand — queued by hand; do not frame it as a weekly slot",
}


def describe_strand(source: str | None) -> str:
    """What the cold open should say about where this paper came from."""
    known = STRANDS.get(source or "")
    if known:
        return f"{known} (source={source})"
    return (
        f"unrecognised source={source!r}; treat it as a one-off and give it no "
        "strand framing"
        if source
        else "no source recorded; treat it as a one-off and give it no strand framing"
    )


def cmd_context(issue_number: int, out_dir: Path) -> int:
    import paper_text

    out_dir.mkdir(parents=True, exist_ok=True)
    issue = fetch_issue(issue_number)
    match = METADATA_RE.search(issue.get("body") or "")
    metadata = json.loads(match.group(1)) if match else {}
    metadata.setdefault("title", issue.get("title", ""))
    (out_dir / "metadata.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(f"[context] strand: {describe_strand(metadata.get('source'))}")

    cards = load_cards()
    index = "\n".join(
        f"{c.get('episode_number')}: {c.get('title', '')} — {c.get('one_line', '')} "
        f"[tags: {', '.join(c.get('tags', []))}]"
        for c in cards
    )
    (out_dir / "episode_index.txt").write_text(index + "\n", encoding="utf-8")
    print(f"[context] metadata.json, episode_index.txt ({len(cards)} episodes) -> {out_dir}")

    # A bundle is the best text there is — body prose with the figure and
    # table captions collected at the end, beside the figure images, which
    # hold values that exist nowhere in any extraction. Try it first, and
    # fall back to fetching the paper over HTTP.
    import paper_bundle

    meta = paper_bundle.fetch(issue_number, out_dir)
    if meta:
        text = (out_dir / "paper.txt").read_text(encoding="utf-8")
        figures = [f for f in meta.get("figures", []) if f.get("file")]
        print(f"[context] paper.txt: {len(text):,} chars via bundle")
        if figures:
            print(
                f"[context] {len(figures)} figure image(s) in {out_dir / 'figures'} — "
                "read any figure whose numbers the script cites"
            )
        return 0

    try:
        resolved = paper_text.resolve(
            doi=metadata.get("doi") or "",
            pdf_url=metadata.get("pdf_url") or "",
            issue_number=issue_number,
        )
    except paper_text.TransientFetchError as exc:
        resolved = None
        if "proxy" in str(exc).lower():
            print("[context] (the direct sources are refused from this sandbox, as expected)")
        else:
            print(f"[context] a direct source failed: {str(exc)[:300]}")
    if not resolved:
        print(
            "[context] PAPER NOT FETCHED: it is not staged in the papers repository, "
            "and nothing open was reachable from here. Try the PubMed and bioRxiv "
            "connectors; do not retry the direct sources."
        )
        return 2
    text, source = resolved
    text = paper_text.prepare_paper_text(text)
    (out_dir / "paper.txt").write_text(text, encoding="utf-8")
    print(f"[context] paper.txt: {len(text):,} chars via {source}")
    print("[context] no figure images: this paper came as text only")
    return 0


# --------------------------------------------------------------------------- #
# queue and park
# --------------------------------------------------------------------------- #

LABEL_PENDING = "podcast-pending"
LABEL_IN_REVIEW = "episode-in-review"
LABEL_NEEDS_PDF = "needs-pdf"
LABEL_FAILED = "generation-failed"
LABEL_AWAITING = "awaiting-pdf"
PARK_LABELS = (LABEL_NEEDS_PDF, LABEL_FAILED)


def _gh_api(path: str, *extra: str) -> str | None:
    """`gh api` over REST, or None when gh is missing or the call fails."""
    import shutil
    import subprocess

    if not shutil.which("gh"):
        return None
    result = subprocess.run(
        ["gh", "api", path, *extra], capture_output=True, text=True, encoding="utf-8"
    )
    if result.returncode != 0:
        print(f"[gh] {path}: {(result.stderr or result.stdout).strip()[:300]}")
        return None
    return result.stdout


def _rest_get(path: str) -> list | dict:
    """GET a REST path, authenticated through gh if possible."""
    out = _gh_api(path)
    if out is not None:
        return json.loads(out)
    import requests

    resp = requests.get(
        f"https://api.github.com/{path}",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "sciencetldr"},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


def mentions_issue(name: str, number: int) -> bool:
    """Whether a branch name carries `issue-<number>` — and not issue-<number>0."""
    return re.search(rf"(?<![0-9])issue-{number}(?![0-9])", name) is not None


def rank_queue(
    issues: list[dict],
    *,
    scripts_on_main: set[int],
    branches: list[str],
    bundled: set[int],
) -> tuple[list[int], list[tuple[int, str]]]:
    """(Issues to try, best first; every other Issue with the reason).

    An Issue whose paper is already staged comes first, oldest first: the
    writer is certain to have its text. Then Issues nobody has asked a PDF
    for yet, which the writer can try through its connectors. An Issue
    waiting on a PDF is skipped silently: it was asked for once, by email,
    and asking again every morning is what this replaces.
    """
    ready, maybe, skipped = [], [], []
    for issue in sorted(issues, key=lambda i: (i.get("created_at") or "", i["number"])):
        if "pull_request" in issue:
            continue
        number = issue["number"]
        labels = {l["name"] if isinstance(l, dict) else l for l in issue.get("labels", [])}
        if LABEL_PENDING not in labels:
            continue
        in_flight = [b for b in branches if mentions_issue(b, number)]
        if LABEL_IN_REVIEW in labels:
            skipped.append((number, "an episode is already waiting to publish"))
        elif LABEL_FAILED in labels:
            skipped.append((number, "parked as generation-failed; it needs Ray"))
        elif number in scripts_on_main:
            skipped.append((number, "a checked script is already on main"))
        elif in_flight:
            skipped.append((number, f"a script is already in flight on {in_flight[0]}"))
        elif number in bundled:
            ready.append(number)
        elif LABEL_AWAITING in labels:
            skipped.append((number, "its PDF window is open; Actions decides at the deadline"))
        elif LABEL_NEEDS_PDF in labels:
            skipped.append((number, "waiting for its PDF (already asked for once)"))
        else:
            maybe.append(number)
    return ready + maybe, skipped


def _git_lines(*args: str) -> list[str]:
    import subprocess

    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    return result.stdout.splitlines() if result.returncode == 0 else []


def cmd_queue() -> int:
    import subprocess

    import paper_bundle

    subprocess.run(["git", "fetch", "-q", "origin", "main"], cwd=ROOT)
    issues = _rest_get(f"repos/{REPO}/issues?labels={LABEL_PENDING}&state=open&per_page=100")
    scripts = set()
    for path in _git_lines("ls-tree", "-r", "--name-only", "origin/main", "generated/routine/"):
        found = re.search(r"issue-(\d+)\.script\.json$", path)
        if found:
            scripts.add(int(found.group(1)))
    branches = [line.split("refs/heads/", 1)[-1] for line in _git_lines("ls-remote", "--heads", "origin")]
    branches += [pr["head"]["ref"] for pr in _rest_get(f"repos/{REPO}/pulls?state=open&per_page=100")]
    try:
        bundled = paper_bundle.bundled_issues()
    except Exception as exc:  # noqa: BLE001 - say so, and rank without bundles
        print(f"[queue] papers repository unreadable ({exc}); no Issue counts as staged")
        bundled = set()

    order, skipped = rank_queue(issues, scripts_on_main=scripts, branches=branches, bundled=bundled)
    for number in order:
        state = "paper staged" if number in bundled else "no paper staged; try the connectors"
        print(f"[queue] #{number}: eligible ({state})")
    for number, reason in skipped:
        print(f"[queue] #{number}: skip, {reason}")
    print("NEXT: " + (" ".join(str(n) for n in order) if order else "none"))
    return 0


def cmd_park(issue_number: int, label: str, note: Path | None) -> int:
    """Label an Issue and, given a note file, comment on it. REST only."""
    if _gh_api(
        f"repos/{REPO}/issues/{issue_number}/labels", "-X", "POST", "-f", f"labels[]={label}"
    ) is None:
        print(f"[park] could not label #{issue_number} {label}")
        return 1
    print(f"[park] #{issue_number} labelled {label}")
    if note is not None:
        if _gh_api(
            f"repos/{REPO}/issues/{issue_number}/comments", "-X", "POST", "-F", f"body=@{note}"
        ) is None:
            print(f"[park] labelled, but could not comment on #{issue_number}")
            return 1
        print(f"[park] commented on #{issue_number}")
    return 0


# --------------------------------------------------------------------------- #
# validate
# --------------------------------------------------------------------------- #


TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def validate_provenance(script: dict, stage: str) -> list[str]:
    """The record each routine leaves: where the paper came from, and its runs.

    There is no token accounting on the subscription, so wall-clock time and
    safeguard stops per run are the only cost signals.
    """
    errors: list[str] = []
    if not str(script.get("paper_source") or "").strip():
        errors.append("`paper_source` must say where the full text came from")
    runs = script.get("runs")
    if not isinstance(runs, list) or not runs:
        return errors + ["`runs` must list each routine run that worked on this script"]
    for i, run in enumerate(runs):
        if not isinstance(run, dict):
            errors.append(f"runs[{i}]: must be an object")
            continue
        if run.get("role") not in ("writer", "checker"):
            errors.append(f"runs[{i}]: `role` must be writer or checker")
        for key in ("started", "finished"):
            if not TIMESTAMP_RE.match(str(run.get(key, ""))):
                errors.append(f"runs[{i}]: `{key}` must be a UTC time like 2026-11-06T14:03:00Z")
        if not isinstance(run.get("safeguard_stops"), int):
            errors.append(f"runs[{i}]: `safeguard_stops` must be a whole number")
    roles = [r.get("role") for r in runs if isinstance(r, dict)]
    checked = script.get("checked")
    if stage == "draft":
        if checked is not False:
            errors.append("a draft must have `checked: false`; only the checker sets it")
        if script.get("verification_changes"):
            errors.append("a draft must have empty `verification_changes`; the checker fills it")
        if roles != ["writer"]:
            errors.append(f"a draft's `runs` must be exactly one writer run, not {roles}")
    else:
        if checked is not True:
            errors.append("a checked script must have `checked: true`")
        if roles[:1] != ["writer"] or "checker" not in roles:
            errors.append(f"a checked script's `runs` must be the writer run then a checker run, not {roles}")
        if not isinstance(script.get("verification_changes"), list):
            errors.append("`verification_changes` must be a list (empty if nothing changed)")
    return errors


# prompts/show_notes.md: the Question, Answer and three takeaways together are
# "about 110 words, never more than 130".
SHOW_NOTES_MAX_WORDS = 130
SHOW_NOTES_PARTS = ("**Question:**", "**Answer:**", "**Three takeaways**")


# Theo sat at twenty-seven per cent of the spoken words on 2026-11-16, across
# thirty-four turns with a median of eleven words: an interviewer working down a
# list rather than the second half of a conversation. The prompt now asks for a
# third to two fifths across about twenty turns. This is a warning, not an
# error — the exact share is not something a writer can dial precisely, and a
# good episode should never be blocked over it.
THEO_SHARE_FLOOR = 0.28

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
SIGN_OFF_TURNS = 2


def check_balance(turns: list[dict]) -> list[str]:
    """Warn when Theo has shrunk back to prompting rather than reasoning."""
    words: dict[str, int] = {}
    for turn in turns:
        words[turn["speaker"]] = words.get(turn["speaker"], 0) + len(turn["text"].split())
    total = sum(words.values())
    if not total:
        return []
    said = words.get("Theo", 0)
    if said / total >= THEO_SHARE_FLOOR:
        return []
    theo_turns = [t for t in turns if t["speaker"] == "Theo"]
    median = 0
    if theo_turns:
        lengths = sorted(len(t["text"].split()) for t in theo_turns)
        median = lengths[len(lengths) // 2]
    return [
        f"Theo has {said / total:.0%} of the spoken words across {len(theo_turns)} turns "
        f"(median {median} words). The prompt asks for a third to two fifths across about "
        "twenty turns: fewer, longer interventions, with the difference taken out of the "
        "setup rather than the limitations"
    ]


# "D-O-I", however it is hyphenated for the ear, and a raw DOI if one slips
# through unspelled. The spoken form is the one that actually occurred.
SPOKEN_DOI_RE = re.compile(r"\bD[-\s]?O[-\s]?I\b", re.IGNORECASE)


def check_no_spoken_doi(turns: list[dict]) -> list[str]:
    """The hosts never read a DOI aloud; it is a link in the show notes.

    Episode ninety-nine closed with forty seconds of digits — "D-O-I ten dot
    one one seven two slash j c i dot insight dot two zero five nine eight
    four" — which nobody listening writes down. Matching the *spoken* spelling
    matters: by the time a script is written the DOI has been expanded for the
    ear, so DOI_RE alone would never see it.
    """
    errors: list[str] = []
    for i, turn in enumerate(turns):
        if SPOKEN_DOI_RE.search(turn["text"]) or DOI_RE.search(turn["text"]):
            errors.append(
                f"turn {i}: reads the DOI aloud — name the journal and the year; "
                "the DOI is a link in the show notes"
            )
    return errors


def check_sign_off(turns: list[dict]) -> list[str]:
    """The close may not name a day, because an episode cannot know what is next.

    Episode ninety-nine signed off with "See you Friday." It is a good line and
    it was a promise the pipeline had not made: a one-off can land on any day,
    and the Friday crawl sometimes finds nothing usable. Nothing in the prompt
    asked for a day — the model inferred it from the weekly rhythm in the cold
    open, which is exactly the kind of gap a mechanical check closes for good.

    Scoped to the closing turns on purpose. "As we do on Fridays, we turn to the
    science subreddit" is required framing in the cold open, and a paper whose
    methods sampled on Tuesdays must still be describable.
    """
    errors: list[str] = []
    for turn in turns[-SIGN_OFF_TURNS:]:
        for day in WEEKDAYS:
            if re.search(rf"\b{day}s?\b", turn["text"], re.IGNORECASE):
                errors.append(
                    f"sign-off names a day ({day.title()}): the close cannot promise the "
                    "next episode — a one-off can land on any day"
                )
    return sorted(set(errors))


def validate_show_notes(notes) -> list[str]:
    """The show notes a routine writes for the episode page, per prompts/show_notes.md.

    Read on a screen, so digits are right here, unlike the dialogue.
    """
    if not isinstance(notes, str) or not notes.strip():
        return ["`show_notes` must hold the episode's show notes (see prompts/show_notes.md)"]
    errors = []
    for part in SHOW_NOTES_PARTS:
        if part not in notes:
            errors.append(f"show notes: missing {part}")
    if "DOI:" not in notes and "Source:" not in notes:
        errors.append("show notes: missing the DOI line (or Source: for a white paper)")
    body = notes.split("**Question:**", 1)[-1]
    if len(re.findall(r"^\s*\d\.\s+\S", body, re.MULTILINE)) != 3:
        errors.append("show notes: need exactly three numbered takeaways")
    words = len(re.findall(r"[A-Za-z0-9][\w'’.,%*:/+-]*", re.sub(r"\*\*[^*]+\*\*", "", body)))
    if words > SHOW_NOTES_MAX_WORDS:
        errors.append(
            f"show notes: question, answer and takeaways run to {words} words; "
            f"at most {SHOW_NOTES_MAX_WORDS}"
        )
    for pattern in HYPE:
        for hit in re.finditer(pattern, notes, re.IGNORECASE):
            errors.append(f"show notes: hype vocabulary {hit.group(0)!r}")
    return errors


def validate(
    script: dict, stage: str | None = None, paper_text: str | None = None
) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) for a script document.

    `stage` is "draft" (the writer's output) or "checked" (the checker's); None
    skips the provenance checks, for scripts the API pipeline wrote.
    """
    errors: list[str] = []
    warnings: list[str] = []
    if stage is not None:
        errors += validate_provenance(script, stage)
        errors += validate_show_notes(script.get("show_notes"))

    turns = script.get("turns")
    if not isinstance(turns, list) or not turns:
        return errors + ["`turns` must be a non-empty list"], warnings
    malformed = False
    for i, turn in enumerate(turns):
        if not isinstance(turn, dict) or set(turn) != {"speaker", "text"}:
            errors.append(f"turn {i}: must have exactly `speaker` and `text`")
            malformed = True
            continue
        if turn["speaker"] not in SPEAKERS:
            errors.append(f"turn {i}: speaker {turn['speaker']!r} is not Nadia or Theo")
        if not isinstance(turn["text"], str) or not turn["text"].strip():
            errors.append(f"turn {i}: empty text")
            malformed = True
        elif len(turn["text"]) > MAX_TURN_CHARS:
            errors.append(
                f"turn {i}: {len(turn['text'])} chars (max {MAX_TURN_CHARS}; split it)"
            )
    if malformed:
        return errors, warnings

    for i, turn in enumerate(turns):
        forms = unspoken_forms(turn["text"])
        if forms:
            errors.append(
                f"turn {i}: write for the ear, not the page: {', '.join(repr(f) for f in forms)}"
            )
    if any(e.startswith("turn ") and "for the ear" in e for e in errors):
        errors.append(
            "numbers in words ('twelve thousand seven hundred seventy-nine', or 'nearly "
            "thirteen thousand' if rounding keeps the meaning); letters hyphenated "
            "('C-D-four', 'H-L-A-A-two'); acronyms said as words in ordinary case "
            "('Crispr', 'Covid'); symbols and Greek letters spelled ('percent', 'alpha')"
        )

    if paper_text:
        unmatched = numbers_not_in_paper(turns, paper_text)
        if unmatched:
            warnings.append(
                f"{len(unmatched)} spoken figure(s) with no matching number in the paper — "
                "check each against the source, or confirm it is a stated rounding: "
                + ", ".join(repr(p) for p in unmatched[:12])
                + (" …" if len(unmatched) > 12 else "")
            )

    number_errors, number_warnings = check_number_register(turns)
    errors += number_errors
    warnings += number_warnings

    total = spoken_chars(turns)
    if not TARGET_MIN_CHARS <= total <= TARGET_MAX_CHARS:
        errors.append(
            f"spoken length is {total:,} chars (~{total / SPOKEN_CHARS_PER_MINUTE:.1f} min); "
            f"must be {TARGET_MIN_CHARS:,}-{TARGET_MAX_CHARS:,}"
        )

    opening = " ".join(t["text"] for t in turns[:3])
    if "Science TLDR" not in opening:
        errors.append('cold open: "Science TLDR" must appear in the first three turns')
    for name in SPEAKERS:
        if name not in opening:
            errors.append(f"cold open: {name} must be named in the first three turns")

    errors += check_sign_off(turns)
    errors += check_no_spoken_doi(turns)
    warnings += check_balance(turns)

    full = "\n".join(t["text"] for t in turns)
    for pattern in HYPE:
        for hit in re.finditer(pattern, full, re.IGNORECASE):
            errors.append(f"hype vocabulary: {hit.group(0)!r}")
    for pattern in SHOW_FRAMING:
        for hit in re.finditer(pattern, full, re.IGNORECASE):
            errors.append(f"frames the show by field: {hit.group(0)!r}")

    known = {c.get("episode_number") for c in load_cards()}
    declared = script.get("callbacks")
    if not isinstance(declared, list) or not all(isinstance(n, int) for n in declared):
        errors.append("`callbacks` must be a list of the episode numbers the hosts cite")
        declared = []
    spoken: set[int] = set()
    for hit in EPISODE_REF_RE.finditer(full):
        number = spoken_number(hit.group(1))
        if number is not None:
            spoken.add(number)
    for number in sorted(spoken - known):
        errors.append(f"hosts cite episode {number}, which is not in memory/cards")
    for number in sorted(set(declared) - known):
        errors.append(f"`callbacks` lists episode {number}, which is not in memory/cards")
    if spoken != set(declared):
        errors.append(
            f"episodes cited in the dialogue {sorted(spoken)} != `callbacks` {sorted(declared)}"
        )
    if len(spoken) > MAX_CALLBACKS:
        errors.append(f"{len(spoken)} episode callbacks; at most {MAX_CALLBACKS}")

    for i, turn in enumerate(turns):
        if 700 < len(turn["text"]) <= MAX_TURN_CHARS:
            warnings.append(f"turn {i}: {len(turn['text'])} chars (aim for under 700)")
    nadia = spoken_chars([t for t in turns if t["speaker"] == "Nadia"])
    if not 0.45 <= nadia / total <= 0.75:
        warnings.append(f"Nadia speaks {nadia / total:.0%} of the text (usual 60-65%)")
    return errors, warnings


def cmd_validate(path: Path, stage: str, paper: Path | None = None) -> int:
    script = json.loads(path.read_text(encoding="utf-8-sig"))
    paper_text = paper.read_text(encoding="utf-8", errors="replace") if paper else None
    errors, warnings = validate(script, stage, paper_text)
    turns = [t for t in script.get("turns") or [] if isinstance(t, dict)]
    total = sum(len(spoken_form(str(t.get("text", "")))) for t in turns)
    print(
        f"[validate] {path.name}: {len(turns)} turns, {total:,} spoken chars "
        f"(~{total / SPOKEN_CHARS_PER_MINUTE:.1f} min)"
    )
    for w in warnings:
        print(f"  warning: {w}")
    for e in errors:
        print(f"  ERROR: {e}")
    print("[validate] " + ("FAILED" if errors else "passed"))
    return 1 if errors else 0


def cmd_render(path: Path) -> int:
    """Write a readable .script.md next to the JSON, for reviewing in GitHub."""
    script = json.loads(path.read_text(encoding="utf-8-sig"))
    turns = script["turns"]
    total = spoken_chars(turns)
    lines = [
        f"# Issue #{script.get('issue', '?')} — script ({script.get('writer', 'unknown')} writer)",
        "",
        f"**Length:** {total:,} spoken chars (~{total / SPOKEN_CHARS_PER_MINUTE:.1f} min)  ",
        f"**Episodes cited:** {script.get('callbacks') or 'none'}  ",
        f"**Paper text from:** {script.get('paper_source') or 'not recorded'}",
        "",
    ]
    runs = script.get("runs") or []
    if runs:
        lines += ["| Run | Started (UTC) | Finished (UTC) | Safeguard stops |", "|---|---|---|---|"]
        lines += [
            f"| {r.get('role', '?')} | {r.get('started', '')} | {r.get('finished', '')} "
            f"| {r.get('safeguard_stops', '')} |"
            for r in runs
        ]
        lines.append("")
    changes = script.get("verification_changes") or []
    if changes:
        lines += ["## Corrections made by the fact-check pass", ""]
        lines += [f"- {c}" for c in changes] + [""]
    if script.get("show_notes"):
        lines += ["## Show notes", "", script["show_notes"].strip(), ""]
    lines += ["---", ""]
    for turn in turns:
        lines += [f"**{turn['speaker']}:** {turn['text']}", ""]
    out = path.with_name(path.name.replace(".script.json", ".script.md"))
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"[render] wrote {out.name}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    ctx = sub.add_parser("context")
    ctx.add_argument("--issue", type=int, required=True)
    ctx.add_argument("--out", type=Path, required=True)
    val = sub.add_parser("validate")
    val.add_argument("script", type=Path)
    val.add_argument(
        "--stage", choices=("draft", "checked"), required=True,
        help="draft: the writer's output; checked: after the checker's pass",
    )
    val.add_argument(
        "--paper", type=Path, default=None,
        help="the paper's full text; warns about spoken figures not found in it",
    )
    ren = sub.add_parser("render")
    ren.add_argument("script", type=Path)
    sub.add_parser("queue")
    park = sub.add_parser("park")
    park.add_argument("--issue", type=int, required=True)
    park.add_argument("--label", choices=PARK_LABELS, required=True)
    park.add_argument("--note", type=Path, default=None, help="a file whose text becomes a comment")
    args = parser.parse_args()
    if args.command == "queue":
        sys.exit(cmd_queue())
    if args.command == "park":
        sys.exit(cmd_park(args.issue, args.label, args.note))
    if args.command == "context":
        sys.exit(cmd_context(args.issue, args.out))
    if args.command == "render":
        sys.exit(cmd_render(args.script))
    sys.exit(cmd_validate(args.script, args.stage, args.paper))


if __name__ == "__main__":
    main()
