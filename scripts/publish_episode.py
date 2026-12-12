"""Pair audio files in inbox/ with metadata, publish episodes, update feed.

Triggered by .github/workflows/publish.yml on push to inbox/**.{mp3,m4a,mp4a,wav}.
ffmpeg transcodes any accepted input format to a normalized mp3 episode file
and stamps it with canonical ID3 tags.

Metadata resolution order for each audio file:
  1. DOI embedded in the audio file's Comment tag → CrossRef canonical metadata.
  2. Plain URL embedded in the Comment tag (e.g. a white paper) → skip CrossRef,
     use filename for title, transcript-driven show notes.
  3. Oldest open Issue with the `podcast-pending` label → digest flow.
  4. Filename fallback: derive title from filename; optional PubMed DOI lookup.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import anthropic
import requests
from mutagen import File as MutagenFile
from mutagen.id3 import ID3, ID3NoHeaderError
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from slugify import slugify

import audio_store
import feed_builder
import github_issue

ROOT = Path(__file__).resolve().parent.parent
INBOX = ROOT / "inbox"
EPISODES_DIR = ROOT / "episodes"
PROMPTS_DIR = ROOT / "prompts"

# Show notes are written by the routine with the paper in front of it, and
# arrive beside the audio as <stem>.notes.md. Without them the notes are built
# from metadata alone. The Sonnet path below is kept, but runs only when
# SHOW_NOTES_VIA_API=true: like the scripts, the notes stay on the subscription.
SHOW_NOTES_MODEL = "claude-sonnet-5"
# Sonnet 5 thinks by default (Sonnet 4.6 didn't), and thinking counts against
# max_tokens — the old 1,500 cap would truncate the notes. Summarising a
# verified transcript isn't reasoning-heavy, so medium effort; Anthropic rates
# Sonnet 5 at medium comparable to Sonnet 4.6 at its default.
SHOW_NOTES_MAX_TOKENS = 16000
SHOW_NOTES_EFFORT = "medium"

INBOX_AUDIO_EXTS = (".mp3", ".m4a", ".mp4a", ".wav")
DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.IGNORECASE)
# generate_episode stamps "Issue: 112; DOI: 10.x/y" into the mp3's comment.
ISSUE_TAG_RE = re.compile(r"\bIssue:\s*(\d+)")
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
DATE_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-")
NCBI_KEY = os.environ.get("NCBI_API_KEY")
CROSSREF_UA = "sciencetldr/1.0 (mailto:sciencetldrpod@gmail.com)"

WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "small")
WHISPER_COMPUTE_TYPE = os.environ.get("WHISPER_COMPUTE_TYPE", "int8")

# Recurring-series branding. Keyed by the `source` field set by the
# select_*_paper.py scripts in the issue's METADATA block.
SERIES = {
    "friday-reddit": {
        "title_prefix": "Reddit Trending — ",
        "description_header": (
            "**Top Trending Friday** — our weekly pick of the "
            "top-trending paper on r/science this week."
        ),
    },
    "friday-trending": {
        "title_prefix": "Trending — ",
        "description_header": (
            "**Top Trending Friday** — our weekly pick of the "
            "most-discussed paper on PubMed this week."
        ),
    },
    "monday-digest": {
        "title_prefix": "",
        "description_header": (
            "**Monday Immune Engager** — our weekly pick from the "
            "latest immune-engager digest."
        ),
    },
}

# Every episode's notes end with this. Monday's cold open tells the listener
# the paper is the digest's top pick, which means nothing to somebody who has
# never seen the digest and has no way to ask for it. It is appended in code
# rather than asked of the model because the subject line has to be exact:
# pdf_mailbox.SUBSCRIBE_RE only matches a subject that *starts* with
# "subscribe", so a paraphrase ("please subscribe me") is silently ignored.
# tests/test_publish_notes.py feeds this text's own instruction back through
# list_request(), so the notes cannot drift from what the mailbox accepts.
DIGEST_FOOTER = (
    "---\n\n"
    "**Not getting the weekly digest?** Monday's episode is the top paper from "
    "our literature digest, emailed free every Monday morning. To subscribe, "
    "email [sciencetldrpod@gmail.com]"
    "(mailto:sciencetldrpod@gmail.com?subject=Subscribe) with **Subscribe** as "
    "the subject — just that one word. Every digest carries a one-click "
    "unsubscribe link, and the address is never shared."
)


def decorate_notes(notes: str, source: str | None) -> str:
    """The series header, the generated notes, and the standing footer.

    One function because publishing and `regenerate_notes.py` both need the
    identical wrapper, and when each built its own, only one of them knew
    about the footer.
    """
    series = SERIES.get(source or "")
    if series and series.get("description_header"):
        notes = f"{series['description_header']}\n\n{notes}"
    return f"{notes}\n\n{DIGEST_FOOTER}"


def list_inbox_audio() -> list[Path]:
    files = [p for p in INBOX.iterdir() if p.is_file() and p.suffix.lower() in INBOX_AUDIO_EXTS]
    return sorted(files, key=lambda p: p.stat().st_mtime)


def next_episode_number() -> int:
    existing = [
        json.loads(p.read_text(encoding="utf-8"))["episode_number"]
        for p in EPISODES_DIR.glob("*.json")
    ]
    return (max(existing) + 1) if existing else 1


def extract_comment(audio_path: Path) -> str | None:
    """Return the Comment field from the audio file's tags, if present."""
    suffix = audio_path.suffix.lower()
    try:
        if suffix == ".mp3":
            try:
                tags = ID3(audio_path)
            except ID3NoHeaderError:
                return None
            for key in list(tags.keys()):
                if key.startswith("COMM"):
                    text = tags[key].text
                    if text:
                        return str(text[0])
            # ffmpeg's `-metadata comment=` lands in a user-defined text frame
            # rather than COMM; read it too, or such a file silently falls
            # through to pairing with the oldest pending Issue.
            for key in ("TXXX:comment", "TXXX:COMMENT"):
                if key in tags and tags[key].text:
                    return str(tags[key].text[0])
        elif suffix in (".m4a", ".mp4a"):
            mp4 = MP4(audio_path)
            if not mp4.tags:
                return None
            comments = mp4.tags.get("\xa9cmt")
            if comments:
                return str(comments[0])
        else:
            f = MutagenFile(audio_path)
            if f and getattr(f, "tags", None):
                for key in ("comment", "COMM", "\xa9cmt"):
                    if key in f.tags:
                        v = f.tags[key]
                        return str(v[0] if isinstance(v, list) else v)
    except Exception as exc:
        print(f"  [metadata] tag read failed: {exc}")
    return None


def extract_doi(text: str) -> str | None:
    match = DOI_RE.search(text)
    if not match:
        return None
    return match.group(0).rstrip(".,);")


def extract_issue(text: str) -> int | None:
    match = ISSUE_TAG_RE.search(text)
    return int(match.group(1)) if match else None


def issue_metadata(issue: dict) -> dict:
    """An Issue's own metadata, with CrossRef's canonical record over the top.

    The Issue holds which strand picked the paper and, for a white paper, the
    URL that identifies it. CrossRef holds the better title and the authors —
    a digest-derived title arrives as "1. Shared alpha-helix..." — so where
    there is a DOI it wins, except on the fields only the Issue knows.
    """
    meta = github_issue.parse_metadata(issue["body"]) or {}
    source, source_url = meta.get("source"), meta.get("source_url")
    doi = (meta.get("doi") or "").strip()
    if doi:
        try:
            canonical = crossref_metadata(doi)
            if canonical.get("title"):
                meta = {**meta, **canonical}
                print(f"  [metadata] CrossRef title: {canonical['title'][:60]}")
        except Exception as exc:  # noqa: BLE001 - the Issue alone is enough to publish
            print(f"  [metadata] CrossRef lookup failed: {exc}")
        if not meta.get("abstract"):
            abstract = pubmed_abstract_for_doi(doi)
            if abstract:
                meta["abstract"] = abstract
        meta["source_url"] = source_url or f"https://doi.org/{doi}"
    elif source_url:
        meta["source_url"] = source_url
    if source:
        meta["source"] = source  # CrossRef sets source="crossref"; the strand wins
    return meta


def extract_url(text: str) -> str | None:
    match = URL_RE.search(text)
    if not match:
        return None
    return match.group(0).rstrip(".,);")


def crossref_metadata(doi: str) -> dict:
    """Fetch canonical paper metadata from CrossRef for a given DOI."""
    resp = requests.get(
        f"https://api.crossref.org/works/{doi}",
        headers={"User-Agent": CROSSREF_UA},
        timeout=15,
    )
    resp.raise_for_status()
    msg = resp.json().get("message", {})
    title = (msg.get("title") or [""])[0].strip()
    authors = [
        f"{a.get('given', '')} {a.get('family', '')}".strip()
        for a in msg.get("author", [])
        if a.get("family")
    ]
    journal = (msg.get("container-title") or [""])[0]
    raw_abstract = msg.get("abstract", "") or ""
    abstract = re.sub(r"<[^>]+>", "", raw_abstract).strip()
    return {
        "title": title,
        "doi": doi,
        "authors": authors,
        "journal": journal,
        "abstract": abstract,
        "source": "crossref",
    }


def pubmed_abstract_for_doi(doi: str) -> str | None:
    """Fetch the abstract from PubMed for a given DOI.

    CrossRef frequently returns no abstract (many publishers don't deposit one),
    so we fall back to PubMed's efetch to fill the gap before the LLM sees the
    metadata. Returns None on any failure.
    """
    try:
        es_params = {"db": "pubmed", "term": f"{doi}[aid]", "retmode": "json", "retmax": 1}
        if NCBI_KEY:
            es_params["api_key"] = NCBI_KEY
        es = requests.get(
            "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
            params=es_params, timeout=15,
        )
        es.raise_for_status()
        ids = es.json().get("esearchresult", {}).get("idlist", [])
        if not ids:
            return None
        ef_params = {"db": "pubmed", "id": ids[0], "rettype": "abstract", "retmode": "xml"}
        if NCBI_KEY:
            ef_params["api_key"] = NCBI_KEY
        ef = requests.get(
            "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi",
            params=ef_params, timeout=15,
        )
        ef.raise_for_status()
        root = ET.fromstring(ef.content)
        parts: list[str] = []
        for el in root.iter("AbstractText"):
            text = "".join(el.itertext()).strip()
            if not text:
                continue
            label = el.get("Label")
            parts.append(f"{label}: {text}" if label else text)
        return "\n\n".join(parts) or None
    except Exception as exc:
        print(f"  [metadata] PubMed abstract lookup failed: {exc}")
        return None


def pubmed_doi_from_title(title: str) -> str | None:
    """Best-effort DOI lookup via PubMed title search. Returns None on any error."""
    try:
        params = {"db": "pubmed", "term": f'"{title}"[ti]', "retmode": "json", "retmax": 1}
        if NCBI_KEY:
            params["api_key"] = NCBI_KEY
        es = requests.get(
            "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
            params=params, timeout=15,
        )
        es.raise_for_status()
        ids = es.json().get("esearchresult", {}).get("idlist", [])
        if not ids:
            return None
        sm_params = {"db": "pubmed", "id": ids[0], "retmode": "json"}
        if NCBI_KEY:
            sm_params["api_key"] = NCBI_KEY
        sm = requests.get(
            "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
            params=sm_params, timeout=15,
        )
        sm.raise_for_status()
        result = sm.json().get("result", {}).get(ids[0], {})
        for aid in result.get("articleids", []):
            if aid.get("idtype") == "doi":
                return aid.get("value")
    except Exception as exc:
        print(f"  [metadata] PubMed lookup failed: {exc}")
    return None


def metadata_from_filename(audio_path: Path, *, lookup_pubmed: bool = True) -> dict:
    stem = DATE_PREFIX_RE.sub("", audio_path.stem)
    title = stem.replace("_", " ").replace("-", " ").strip()
    title = (title[:1].upper() + title[1:]) if title else "Untitled"
    meta = {"title": title, "source": "filename-fallback"}
    if not lookup_pubmed:
        return meta
    doi = pubmed_doi_from_title(title)
    if doi:
        meta["doi"] = doi
        print(f"  [metadata] PubMed matched DOI: {doi}")
        try:
            cr = crossref_metadata(doi)
            if cr.get("title"):
                meta.update(cr)
                print(f"  [metadata] CrossRef title: {cr['title'][:60]}")
        except Exception as exc:
            print(f"  [metadata] CrossRef lookup failed: {exc}")
    return meta


def resolve_metadata(audio_path: Path, pending: list[dict]) -> tuple[dict, dict | None]:
    """Return (metadata, paired_issue_or_none)."""
    comment = extract_comment(audio_path)
    if comment:
        number = extract_issue(comment)
        if number is not None:
            paired = next((i for i in pending if i["number"] == number), None)
            if paired is not None:
                print(f"  [metadata] paired with Issue #{number} from the audio tag")
                meta = issue_metadata(paired)
                print(f"  [metadata] source={meta.get('source')}")
                return meta, paired
            print(
                f"  [metadata] the audio names Issue #{number}, which is not open; "
                "falling through"
            )
        doi = extract_doi(comment)
        if doi:
            print(f"  [metadata] DOI from tag: {doi}")
            try:
                meta = crossref_metadata(doi)
                if meta.get("title"):
                    print(f"  [metadata] CrossRef title: {meta['title'][:60]}")
                    if not meta.get("abstract"):
                        pm_abstract = pubmed_abstract_for_doi(doi)
                        if pm_abstract:
                            meta["abstract"] = pm_abstract
                            print(f"  [metadata] abstract from PubMed ({len(pm_abstract)} chars)")
                        else:
                            print("  [metadata] no abstract available from CrossRef or PubMed")
                    meta["source_url"] = f"https://doi.org/{doi}"
                    matched_issue = None
                    doi_key = doi.lower().rstrip(".,;)")
                    for candidate in pending:
                        cm = github_issue.parse_metadata(candidate["body"]) or {}
                        cdoi = (cm.get("doi") or "").lower().rstrip(".,;)")
                        if cdoi and cdoi == doi_key:
                            matched_issue = candidate
                            if cm.get("source"):
                                meta["source"] = cm["source"]
                            print(f"  [metadata] paired with Issue #{matched_issue['number']} (source={meta.get('source')})")
                            break
                    return meta, matched_issue
                print("  [metadata] CrossRef returned no title; falling through")
            except Exception as exc:
                print(f"  [metadata] CrossRef lookup failed: {exc}; falling through")

        url = extract_url(comment)
        if url:
            print(f"  [metadata] URL from tag (not a DOI): {url}")
            meta = metadata_from_filename(audio_path, lookup_pubmed=False)
            meta["source_url"] = url
            meta["source"] = "url-tag"
            return meta, None

    if pending:
        issue = pending[0]
        meta = github_issue.parse_metadata(issue["body"])
        if meta:
            print(f"  [metadata] pairing with Issue #{issue['number']}")
            if meta.get("doi") and not meta.get("source_url"):
                meta["source_url"] = f"https://doi.org/{meta['doi']}"
            return meta, issue

    print("  [metadata] filename fallback")
    meta = metadata_from_filename(audio_path)
    if meta.get("doi") and not meta.get("source_url"):
        meta["source_url"] = f"https://doi.org/{meta['doi']}"
    return meta, None


def source_sample_rate(src: Path) -> int | None:
    """The input's sample rate, so normalizing does not change it.

    `loudnorm` runs internally at 192 kHz, so ffmpeg inserts a resampler on
    both sides of it and then picks the highest rate the mp3 encoder takes —
    48 kHz — whatever came in. Pipeline audio is 24 kHz mono speech with
    nothing above 12 kHz, so that doubled the encoded bandwidth and spent half
    the (96k) bitrate on silence. Hand-made audio from the NotebookLM route can
    legitimately be 44.1 kHz, so carry the input's rate across rather than
    pinning one.
    """
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a:0",
             "-show_entries", "stream=sample_rate", "-of", "csv=p=0:nk=1", str(src)],
            capture_output=True, check=True, text=True,
        ).stdout.strip()
        return int(out) or None
    except Exception as exc:  # noqa: BLE001 - never block publishing on a probe
        print(f"  [audio] could not read sample rate ({exc}); letting ffmpeg choose")
        return None


def normalize_audio(src: Path, dest: Path, metadata: dict, episode_number: int) -> None:
    """EBU R128 loudness normalization to -16 LUFS + canonical ID3 tags."""
    title = metadata.get("title", "Untitled")
    authors = metadata.get("authors") or []
    author_str = ", ".join(authors) if isinstance(authors, list) else str(authors)
    doi = metadata.get("doi", "")
    journal = metadata.get("journal", "")
    cmd = [
        "ffmpeg", "-y",
        "-i", str(src),
        "-af", "loudnorm=I=-16:LRA=11:TP=-1.5",
        "-b:a", "96k",
        "-ac", "1",
        *(["-ar", str(rate)] if (rate := source_sample_rate(src)) else []),
        "-metadata", f"title={title}",
        "-metadata", "artist=Science TLDR",
        "-metadata", f"album=Episode {episode_number:03d}",
        "-metadata", "genre=Science",
    ]
    if author_str:
        cmd.extend(["-metadata", f"composer={author_str}"])
    source_url = metadata.get("source_url", "")
    comment_bits = []
    if doi:
        comment_bits.append(f"DOI: {doi}")
    elif source_url:
        comment_bits.append(f"Source: {source_url}")
    if journal:
        comment_bits.append(f"Journal: {journal}")
    if comment_bits:
        cmd.extend(["-metadata", f"comment={' | '.join(comment_bits)}"])
    cmd.append(str(dest))
    subprocess.run(cmd, check=True, capture_output=True)


def mp3_duration_seconds(path: Path) -> int:
    return int(MP3(path).info.length)


def transcribe_audio(audio_path: Path) -> str | None:
    """Transcribe an audio file with faster-whisper. Returns None on failure.

    Uses the `small` int8 CPU model by default (~240 MB, ~2-4x realtime).
    Override via WHISPER_MODEL / WHISPER_COMPUTE_TYPE env vars if needed.
    A transcription failure is non-fatal — we fall back to abstract-only notes.
    """
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        print(f"  [transcribe] faster-whisper unavailable, skipping: {exc}")
        return None
    try:
        print(f"  [transcribe] loading whisper {WHISPER_MODEL} ({WHISPER_COMPUTE_TYPE})")
        model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type=WHISPER_COMPUTE_TYPE)
        segments, info = model.transcribe(str(audio_path), vad_filter=True)
        parts = [seg.text.strip() for seg in segments]
        transcript = " ".join(p for p in parts if p).strip()
        print(f"  [transcribe] {len(transcript)} chars, language={info.language}")
        return transcript or None
    except Exception as exc:
        print(f"  [transcribe] failed: {exc}")
        return None


def generate_show_notes(metadata: dict, transcript: str | None = None) -> str:
    template = (PROMPTS_DIR / "show_notes.md").read_text(encoding="utf-8")
    client = anthropic.Anthropic()
    parts = [f"Paper metadata (JSON):\n{json.dumps(metadata, indent=2, ensure_ascii=False)}"]
    if transcript:
        parts.append(
            "Episode transcript (Whisper ASR — may contain minor errors in "
            "specialized terminology; reconcile against the paper metadata):\n"
            f"{transcript}"
        )
    parts.append("Write the show notes following the template in the system prompt.")
    resp = client.messages.create(
        model=SHOW_NOTES_MODEL,
        max_tokens=SHOW_NOTES_MAX_TOKENS,
        output_config={"effort": SHOW_NOTES_EFFORT},
        system=template,
        messages=[{"role": "user", "content": "\n\n".join(parts)}],
    )
    if resp.stop_reason == "max_tokens":
        raise RuntimeError(f"show notes hit max_tokens ({SHOW_NOTES_MAX_TOKENS})")
    # With thinking on, content[0] is a thinking block, not the notes.
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    if not text:
        raise RuntimeError(f"show notes came back empty (stop_reason={resp.stop_reason})")
    return text


def metadata_show_notes(metadata: dict) -> str:
    """Show notes from metadata alone, for an episode that arrived without any.

    Plain and true rather than eloquent: the title, journal and DOI lines of
    prompts/show_notes.md, and nothing a model would have had to infer.
    """
    title = metadata.get("title") or "Untitled"
    doi = (metadata.get("doi") or "").strip()
    url = metadata.get("source_url") or (f"https://doi.org/{doi}" if doi else "")
    lines = [f"**[{title}]({url})**" if url else f"**{title}**", ""]
    if metadata.get("journal"):
        lines += [f"*{metadata['journal']}*", ""]
    if doi:
        lines.append(f"DOI: [{doi}](https://doi.org/{doi})")
    elif url:
        lines.append(f"Source: [{url}]({url})")
    return "\n".join(lines).strip()


def show_notes_for(src: Path, metadata: dict, transcript: str | None) -> str:
    """The routine's checked notes if they came with the audio; never a paid call by default."""
    sidecar = src.with_suffix(".notes.md")
    if sidecar.exists():
        print("  • using the routine's show notes from inbox")
        notes = sidecar.read_text(encoding="utf-8").strip()
        sidecar.unlink()
        if notes:
            return notes
    if os.environ.get("SHOW_NOTES_VIA_API") == "true":
        print("  • generating show notes (Sonnet, SHOW_NOTES_VIA_API=true)")
        return generate_show_notes(metadata, transcript=transcript)
    print("  • no show notes came with the audio; building them from metadata")
    return metadata_show_notes(metadata)


_FROM_CHANNEL = object()


def publish_one(src: Path, metadata: dict, issue: dict | None, store=_FROM_CHANNEL) -> dict:
    """Publish one inbox file as the next episode.

    `store` is where the audio goes: the AudioStore channel.json names, or
    None while the audio still lives in the repository. Left out, it is read
    from channel.json, so no caller can forget it and commit an mp3 that the
    feed says is in R2.
    """
    if store is _FROM_CHANNEL:
        store = audio_store.from_channel()
    episode_number = next_episode_number()
    paper_title = metadata.get("title", "Untitled")
    series = SERIES.get(metadata.get("source") or "")
    display_title = f"{series['title_prefix']}{paper_title}" if series else paper_title
    slug = slugify(paper_title, max_length=60, word_boundary=True, save_order=True)
    base_name = f"{episode_number:03d}-{slug}"
    final_mp3 = EPISODES_DIR / f"{base_name}.mp3"
    json_path = EPISODES_DIR / f"{base_name}.json"

    print(f"[publish] Episode {episode_number}: {paper_title[:60]} (source: {src.suffix})")
    EPISODES_DIR.mkdir(parents=True, exist_ok=True)

    print("  • normalizing audio + stamping tags")
    normalize_audio(src, final_mp3, metadata, episode_number)
    duration = mp3_duration_seconds(final_mp3)
    length_bytes = final_mp3.stat().st_size

    if store is not None:
        # Before the episode's JSON exists: if this raises, there is no feed
        # entry, the inbox file stays, and the workflow commits nothing.
        print(f"  • uploading audio to R2 ({length_bytes / 1e6:.1f} MB)")
        url = store.publish(final_mp3)
        print(f"  ✓ {url} serves all {length_bytes:,} bytes")
        final_mp3.unlink()

    sidecar = src.with_suffix(".transcript.txt")
    if sidecar.exists():
        # Generated episodes ship the verified script as an exact transcript,
        # so there is nothing for ASR to add — and nothing for it to get wrong.
        print("  • using script transcript from inbox (skipping Whisper)")
        transcript = sidecar.read_text(encoding="utf-8")
        sidecar.unlink()
    else:
        print("  • transcribing episode")
        transcript = transcribe_audio(src)
    if transcript:
        (EPISODES_DIR / f"{base_name}.transcript.txt").write_text(
            transcript, encoding="utf-8"
        )

    show_notes = decorate_notes(show_notes_for(src, metadata, transcript),
                                metadata.get("source"))

    pub_date = format_datetime(datetime.now(tz=timezone.utc))
    episode_meta = {
        "guid": str(uuid.uuid4()),
        "title": f"Episode {episode_number}: {display_title}",
        "itunes_title": display_title,
        "description": show_notes,
        "pub_date": pub_date,
        "duration_seconds": duration,
        "episode_number": episode_number,
        "episode_type": "full",
        "explicit": "false",
        "enclosure_filename": final_mp3.name,
        "enclosure_length_bytes": length_bytes,
        "source_metadata": metadata,
        "source_issue": issue["number"] if issue else None,
    }
    json_path.write_text(
        json.dumps(episode_meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    src.unlink()
    print(f"  ✓ published {final_mp3.name}")
    return episode_meta


def main() -> None:
    audio_files = list_inbox_audio()
    if not audio_files:
        print("No audio files in inbox/, nothing to publish.")
        return

    # Before anything is transcoded: a store channel.json names but this run
    # cannot reach fails here, with every inbox file untouched.
    store = audio_store.from_channel()

    try:
        pending = github_issue.list_pending_issues()
    except subprocess.CalledProcessError as exc:
        print(f"[warn] could not list pending issues: {exc}")
        pending = []

    published: list[tuple[dict, dict | None]] = []
    for src in audio_files:
        metadata, issue = resolve_metadata(src, pending)
        if issue is not None:
            pending.remove(issue)
        meta = publish_one(src, metadata, issue, store=store)
        published.append((meta, issue))

    print("\n[feed] regenerating feed.xml")
    feed_builder.main()

    repo = os.environ.get("GITHUB_REPOSITORY", "RaymondRuff/sciencetldr")
    base_url = f"https://{repo.split('/')[0].lower()}.github.io/{repo.split('/')[1]}/"
    channel = json.loads(feed_builder.CHANNEL_PATH.read_text(encoding="utf-8"))

    for meta, issue in published:
        if issue is None:
            continue
        permalink = f"{base_url}#episode-{meta['episode_number']:03d}"
        github_issue.comment(
            issue["number"],
            f"Published as **Episode {meta['episode_number']}** — feed will update within ~2 minutes.\n\n"
            f"- Permalink: {permalink}\n"
            f"- Direct MP3: {feed_builder.enclosure_url(channel, meta['enclosure_filename'], base_url)}\n"
            f"- GUID: `{meta['guid']}`",
        )
        github_issue.close(issue["number"])
        print(f"  ✓ closed issue #{issue['number']}")
        discard_bundle(issue["number"])


def discard_bundle(issue_number: int) -> None:
    """Delete the paper bundle now the episode is out.

    The papers repository is a staging area, not an archive: it holds other
    people's copyrighted papers, so nothing stays in it longer than the
    episode takes to make.
    """
    try:
        import paper_bundle

        if paper_bundle.discard(issue_number):
            print(f"  ✓ discarded paper bundle for #{issue_number}")
    except Exception as exc:  # noqa: BLE001 - publishing already succeeded
        print(f"  [warn] could not discard paper bundle for #{issue_number}: {exc}")


if __name__ == "__main__":
    main()
