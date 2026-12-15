"""A paper's title as a listener should see it.

Publishers deposit titles with typesetting in them. Science sends gene names
in italics, pretty-printed over three lines:

    A tumor-to-brainstem circuit drives sympathetic outflow and myelopoiesis in
                        <i>BAP1</i>
                        -deficient cancers

Crossref passes that through untouched, and podcast apps show it untouched:
episode 111 reached listeners as five centred lines with "BAP1" on its own,
and episode 91 had the same fault. `clean_title` removes the markup, decodes
entities and puts the words back on one line, closing up the gaps that the
pretty-printing left inside hyphenated words.

It is applied where titles come in (crossref_lookup), where an episode is made
(publish_episode) and where the feed is written (feed_builder), so a title
from any other source is still clean by the time anyone sees it.
"""
from __future__ import annotations

import html
import re

# A real tag starts with a letter: "<i>", "</sub>", "<mml:mi>". A bare "<"
# in a title ("p<0.05", "<5 nm") is text and stays.
TAG = re.compile(r"</?[A-Za-z][\w:.-]*(?:\s[^<>]*)?/?>")


def clean_title(raw: str | None) -> str:
    """One line, no markup, no entities, no gaps the typesetting left."""
    text = TAG.sub("", raw or "")
    text = html.unescape(text)
    # Layout whitespace becomes one space. A no-break space is the
    # publisher's typography ("5 T4", "T cell") and stays as it is.
    text = re.sub(r"[^\S   ]+", " ", text).strip()
    # "BAP1 -deficient", from the line break after </i>: the hyphen joins the
    # next word, so the space before it was layout. A spaced " - " is kept.
    text = re.sub(r"(?<=\S) -(?=\w)", "-", text)
    # Likewise a space left before closing punctuation or after an opening one.
    text = re.sub(r"\s+([,.;:!?)\]])", r"\1", text)
    text = re.sub(r"([(\[])\s+", r"\1", text)
    return text
