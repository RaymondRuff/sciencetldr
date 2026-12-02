"""Collect paper PDFs by email, so paywalled PDFs never enter this public repo.

When no full text is reachable for a pending Issue, the generator emails a
request to PDF_REQUEST_TO with a subject tagged `[Science TLDR #NN]`. Replying
with the PDF attached is the whole hand-off: this module finds those replies in
the podcast's Gmail inbox over IMAP, saves the PDF to a scratch directory on the
runner, and labels the message once it has been used.

The mailbox doubles as the PDF store. A reply is labelled `tldr-processed` only
after its episode is attempted, so a run that dies midway leaves the reply to be
picked up again by the next poll.

Only PDFs from allow-listed senders are accepted, and only when Gmail's own
Authentication-Results show the sender was not spoofed — otherwise anyone who
knows the podcast address could have a document narrated and published.

Deliberately standard-library only: the workflow runs `check` before installing
dependencies, so a poll that finds nothing costs seconds.

A third pass handles the **mailing list**: a message whose subject is
"subscribe" or "unsubscribe" adds or removes its own sender from the weekly
digest's list (see mailing_list.py). Anyone may join — that is the point — but
only the address Gmail's own DKIM or DMARC verdict vouches for, never one typed
in a body, so nobody can sign up or cut off somebody else.

Leaving gets a short note back. **Subscribing gets the most recent digest**,
which proves the subscription works and is worth reading. Rendering it needs
the markdown package, so this pass only records the request and the `welcome`
command sends it in a later step, once dependencies are installed.

It makes a second pass for **one-off requests**: an email from the owner whose
subject starts with "one-off", carrying a DOI in the body or a PDF attached, or
both. Those become their own `podcast-pending` Issue (see add_paper.py) and get
one reply saying so. Only the owner's own address may commission an episode —
replying to a request supplies a paper the show already chose, while a one-off
chooses the paper, so PDF_SENDER_ALLOWLIST does not grant it.

Usage:
  python scripts/pdf_mailbox.py check    # save waiting PDFs to $RUNNER_TEMP/tldr-pdfs
                                         # (or $PDF_DROP_DIR); writes found=true|false
                                         # and welcome=true|false to $GITHUB_OUTPUT
  python scripts/pdf_mailbox.py list     # the subscribe/unsubscribe pass alone,
                                         # on its own schedule; writes welcome=
  python scripts/pdf_mailbox.py welcome  # send the latest digest to whoever just
                                         # subscribed, and label their mail
"""
from __future__ import annotations

import email
import email.policy
import imaplib
import json
import os
import re
import sys
from email.message import EmailMessage
from email.utils import parseaddr
from html import unescape
from pathlib import Path

import mailing_list
import send_email

ACCOUNT = send_email.SENDER
IMAP_HOST = "imap.gmail.com"
SUBJECT_TAG = "Science TLDR #"
SUBJECT_RE = re.compile(r"\[Science TLDR #(\d+)\]")
LABEL_PROCESSED = "tldr-processed"
LABEL_REJECTED = "tldr-rejected"
MANIFEST = "manifest.json"
MAX_AGE_DAYS = 60

# A one-off request: a paper the owner wants an episode on, emailed in rather
# than picked by the Monday digest or the Friday crawl. The subject starts with
# "one-off"; everything after it is a note. A request older than this is stale.
ONEOFF_MANIFEST = "one-offs.json"
ONEOFF_MAX_AGE_DAYS = 14
ONEOFF_RE = re.compile(
    r"^(?:(?:re|fwd?|fw)\s*:\s*)*\s*one[-\s]?off\b[\s:.\-\u2013\u2014]*(?P<note>.*)",
    re.IGNORECASE | re.DOTALL,
)
DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.IGNORECASE)

# Joining or leaving the digest list. The subject carries the whole request.
#
# The two patterns are deliberately not symmetrical. "unsubscribe" is honoured
# anywhere in the subject, because someone leaving may well hit reply and type
# it after the digest's own subject, and ignoring that would be the one failure
# worth avoiding. "subscribe" has to start the subject, so an unrelated mail
# that happens to mention subscribing never adds anyone.
LIST_MANIFEST = "list-requests.json"
WELCOME_MANIFEST = "welcomes.json"
LIST_MAX_AGE_DAYS = 14
UNSUBSCRIBE_RE = re.compile(r"\bunsubscribe\b", re.IGNORECASE)
SUBSCRIBE_RE = re.compile(r"^(?:(?:re|fwd?|fw)\s*:\s*)*\s*subscribe\b", re.IGNORECASE)

# Headers that mark a message as machine-generated. Answering one of these can
# start a loop between two robots, so they are never treated as requests.
AUTOMATED_HEADERS = ("List-Id", "List-Unsubscribe", "X-Auto-Response-Suppress")


def drop_dir() -> Path:
    base = os.environ.get("PDF_DROP_DIR") or os.path.join(
        os.environ.get("RUNNER_TEMP", "/tmp"), "tldr-pdfs"
    )
    return Path(base)


def owner_address() -> str:
    """The one address that may commission an episode.

    Deliberately narrower than `allowed_senders()`. Replying to a request only
    supplies a paper the show already chose; a one-off *chooses the paper*, so
    PDF_SENDER_ALLOWLIST does not grant it.
    """
    raw = os.environ.get("PDF_REQUEST_TO", "").split(",")[0]
    return parseaddr(raw)[1].strip().lower()


def one_off_note(subject: str) -> str | None:
    """The note after "one-off" in a subject, or None if it is not a request."""
    match = ONEOFF_RE.match(subject.strip())
    if match is None:
        return None
    return re.sub(r"\s+", " ", match.group("note")).strip()


# Addresses named in a subject line, for the owner adding somebody who asked
# him rather than the mailbox. Subject only, never the body: a forwarded
# request is full of addresses nobody meant to subscribe — signatures, quoted
# headers, list footers.
SUBJECT_ADDRESS_RE = re.compile(r"[^\s,;:<>()\[\]]+@[^\s,;:<>()\[\]]+\.[^\s,;:<>()\[\]]+")


def addresses_in(subject: str) -> list[str]:
    """Every usable address named in a subject, in order, without duplicates."""
    seen: set[str] = set()
    found: list[str] = []
    for hit in SUBJECT_ADDRESS_RE.finditer(subject or ""):
        address = mailing_list.normalise(hit.group(0).strip(".,;:"))
        if mailing_list.valid(address) and address not in seen:
            seen.add(address)
            found.append(address)
    return found


def on_behalf_targets(subject: str, sender: str) -> list[str]:
    """Addresses this sender is allowed to name in a subject.

    Only the owner may: the original complaint was colleagues asking *him* to
    join, and self-service only helps somebody who writes to the mailbox
    themselves. Anyone else naming an address is simply subscribing their own,
    which is what the rest of the pass does with them.
    """
    owner = owner_address()
    if not owner or mailing_list.normalise(sender) != owner:
        return []
    return addresses_in(subject)


def list_request(subject: str) -> str | None:
    """"subscribe", "unsubscribe", or None if this subject asks for neither."""
    subject = (subject or "").strip()
    if UNSUBSCRIBE_RE.search(subject):
        return "unsubscribe"
    if SUBSCRIBE_RE.match(subject):
        return "subscribe"
    return None


def automated(msg: EmailMessage) -> bool:
    """Whether this looks machine-generated, and so must not be replied to."""
    auto = str(msg.get("Auto-Submitted", "")).strip().lower()
    if auto and auto != "no":
        return True
    if str(msg.get("Precedence", "")).strip().lower() in {"bulk", "list", "junk"}:
        return True
    return any(msg.get(header) for header in AUTOMATED_HEADERS)


# A DOI printed in a journal PDF is routinely broken across two lines,
# because it is set as a URL in a narrow column and wraps. The Lancet prints
# it in the masthead sidebar, which pypdf extracts as:
#
#     https://doi.org/10.1016/
#     S0140-6736(25)01186-9
#
# DOI_RE needs at least one DOI character after the slash, so it matched
# nothing at all there — the one-off request was refused for a paper whose DOI
# was on page one. (Matching nothing is the right failure of the two: a
# truncated "10.1016/" would have gone to Crossref as a different paper.)
#
# Joining is deliberately narrow. The break has to fall inside something
# already shaped like a DOI, immediately after the slash or a hyphen — the two
# places a URL wraps — and the next line has to resume with a DOI character.
# So "...01186-9 / See Comment page 209" is left alone: that line ends in a
# digit, and swallowing the prose after a complete DOI is the failure that
# would actually publish the wrong paper.
DOI_WRAP_RE = re.compile(
    r"(10\.\d{4,9}/(?:[-._;()/:A-Z0-9]*[-/])?)[ \t]*\n[ \t]*(?=[-._;()/:A-Z0-9])",
    re.IGNORECASE,
)
MAX_DOI_UNWRAPS = 3


def unwrap_dois(text: str) -> str:
    """Rejoin DOIs that a PDF or a mail client broke across a line."""
    text = text or ""
    for _ in range(MAX_DOI_UNWRAPS):  # a DOI can wrap more than once in a sidebar
        joined = DOI_WRAP_RE.sub(r"\1", text)
        if joined == text:
            break
        text = joined
    return text


def dois_in(text: str) -> list[str]:
    """Every distinct DOI in some text, in the order they appear."""
    seen: set[str] = set()
    found: list[str] = []
    for match in DOI_RE.finditer(unwrap_dois(text)):
        doi = match.group(0).rstrip(".,;:)>]}\"'")
        if doi.lower() not in seen:
            seen.add(doi.lower())
            found.append(doi)
    return found


URL_RE = re.compile(r"https?://[^\s<>\"')\]]+", re.IGNORECASE)
FIELD_RE = re.compile(
    r"^\s*(title|url|link|publisher|organisation|organization|org)\s*:\s*(\S.*?)\s*$",
    re.IGNORECASE | re.MULTILINE,
)


def urls_in(text: str) -> list[str]:
    """Every distinct link in some text, in the order they appear."""
    seen: set[str] = set()
    found: list[str] = []
    for match in URL_RE.finditer(text or ""):
        url = match.group(0).rstrip(".,;:)>]}\"'")
        if url.lower() not in seen:
            seen.add(url.lower())
            found.append(url)
    return found


def fields_in(text: str) -> dict[str, str]:
    """"Title: ...", "URL: ...", "Publisher: ..." lines, for a paper with no DOI.

    The first of each wins, so a quoted reply underneath cannot override what
    the writer typed at the top.
    """
    fields: dict[str, str] = {}
    for match in FIELD_RE.finditer(text or ""):
        key = match.group(1).lower()
        fields.setdefault(key, match.group(2).strip())
    return fields


def allowed_senders() -> set[str]:
    raw = ",".join(
        filter(
            None,
            [
                os.environ.get("PDF_REQUEST_TO", ""),
                os.environ.get("PDF_SENDER_ALLOWLIST", ""),
                ACCOUNT,
            ],
        )
    )
    return {a.strip().lower() for a in raw.split(",") if a.strip()}


# --------------------------------------------------------------------------- #
# Sending the request
# --------------------------------------------------------------------------- #


def request(
    issue_number: int,
    *,
    title: str,
    doi: str,
    journal: str = "",
    deadline: str = "",
    runner_up: str = "",
) -> bool:
    """Email a request for the PDF. Returns False if no recipient is configured.

    With `deadline` this is a PDF window (see pdf_window.py): the email says
    when the window closes and what stands in if nothing arrives, so the
    answer can be "the runner-up is fine" without opening anything.

    Two routes, because a reply from a phone is the easiest thing in the world
    until the paper is bigger than Gmail's 25 MB attachment limit. The upload
    link is no larger a ceiling — GitHub's browser upload stops at 25 MiB too
    — but it suits a desktop, and the shrink note covers the rare paper that
    clears both.
    """
    to = os.environ.get("PDF_REQUEST_TO", "").strip()
    if not to or not os.environ.get("GMAIL_APP_PASSWORD"):
        print("  [mailbox] PDF_REQUEST_TO or GMAIL_APP_PASSWORD unset; not emailing")
        return False
    link = f"https://doi.org/{doi}" if doi else "(no DOI on the Issue)"
    repo = os.environ.get("GITHUB_REPOSITORY", "RaymondRuff/sciencetldr")
    papers_repo = os.environ.get("PAPERS_REPO", "RaymondRuff/sciencetldr-papers")
    upload = f"https://github.com/{papers_repo}/upload/main/papers"
    if deadline:
        fallback = (
            f"If it hasn't arrived by then, this runner-up takes the slot instead — its full\n"
            f"text is open, so if it is good enough there is nothing to do:\n\n  {runner_up}\n"
            if runner_up
            else "If it hasn't arrived by then, the slot is skipped: no paper of the same\n"
            "standard is open, and a weaker one is not used instead.\n"
        )
        opening = (
            f"This week's top pick has no open-access full text. It is wanted by\n"
            f"{deadline}.\n\n"
            f"  {title}\n  {journal}\n  {link}\n\n{fallback}\n"
            "Either way the Issue stays open, and a PDF sent later still becomes an episode.\n"
        )
    else:
        opening = (
            "No open-access full text could be found for this paper, so its episode is "
            f"waiting on a PDF.\n\n  {title}\n  {journal}\n  {link}\n"
        )
    body = f"""{opening}
Either route works — whichever is to hand:

  1. Reply to this email with the PDF attached.

  2. Drop it here, which opens straight into the right folder:
     {upload}
     Name it issue-{issue_number}.pdf if that's easy; a filename containing
     the DOI is recognised too.

The next sweep stages it for the writer, which writes the script the
following morning; once the checker has been through it, it publishes the same
day without needing anything more from you. This is the only email you will
get about this paper.

Over 25 MB? Both routes stop there. Shrink it first — this downsamples the
figures, which stay legible, and usually cuts a figure-heavy paper by most of
its size:

  python scripts/paper_bundle.py shrink --pdf big.pdf --out small.pdf

The PDF is never committed to the public repository. Whichever route it
arrives by, it is reduced to text plus downsampled figures in the private
papers repository, and the original is deleted.

Issue: https://github.com/{repo}/issues/{issue_number}
"""
    send_email.send(
        subject=(
            f"[{SUBJECT_TAG}{issue_number}] PDF wanted by "
            f"{deadline.split(' on ')[0] if deadline else ''}: {title[:80]}"
            if deadline
            else f"[{SUBJECT_TAG}{issue_number}] PDF needed: {title[:90]}"
        ),
        body_text=body,
        recipients=[to],
    )
    print(f"  [mailbox] emailed PDF request for #{issue_number}")
    return True


# --------------------------------------------------------------------------- #
# Collecting replies
# --------------------------------------------------------------------------- #


def _all_mail(imap: imaplib.IMAP4_SSL) -> str:
    """The All Mail folder, whatever this account's locale calls it."""
    status, boxes = imap.list()
    if status == "OK":
        for raw in boxes or []:
            line = raw.decode(errors="replace")
            if "\\All" in line:
                return line.rsplit(' "/" ', 1)[-1].strip()
    return "INBOX"


# Gmail's own authserv-id. It is the only one worth reading: Gmail strips an
# incoming Authentication-Results header that claims this id and stamps its
# own, so anything else in a message was written by whoever sent it.
GMAIL_AUTHSERV = "mx.google.com"
COMMENT_RE = re.compile(r"\([^()]*\)")


def _verdicts(msg: EmailMessage) -> list[list[str]] | None:
    """Gmail's own Authentication-Results, as one token list per method.

    None means Gmail stamped no verdict on this message. Comments are stripped
    first — `dmarc=fail (dmarc=pass header.from=victim.com)` is a fail — and
    only the first header carrying Gmail's authserv-id is read, because a
    sender may have supplied the others.
    """
    for header in msg.get_all("Authentication-Results", []):
        raw = str(header)
        while True:
            stripped = COMMENT_RE.sub(" ", raw)
            if stripped == raw:
                break
            raw = stripped
        stanzas = raw.lower().split(";")
        if stanzas[0].strip() != GMAIL_AUTHSERV:
            continue
        return [stanza.split() for stanza in stanzas[1:] if stanza.split()]
    return None


def _domain_of(value: str) -> str:
    """The domain in an Authentication-Results property value.

    `header.i=@example.com`, `header.i=user@example.com` and
    `header.from=example.com` all answer example.com. Taking the part after
    the last `@` is what anchors the match: the old substring test let
    `header.i=@victim.com.attacker.net` satisfy victim.com.
    """
    return value.strip().strip('"<>').rsplit("@", 1)[-1].strip()


def _authenticated(msg: EmailMessage, sender: str) -> bool:
    """Trust Gmail's own verdict on whether the From address was spoofed.

    This is the only gate on commissioning an episode, supplying a PDF and
    joining or leaving the digest list, and it used to be forgeable three
    ways: it ORed every copy of the header, including ones the sender wrote;
    it read `dmarc=pass` without checking which domain passed; and its DKIM
    domain test was a substring match. So a verdict now has to be Gmail's own,
    name a method that passed, and name the sender's domain in that same
    method's own properties.
    """
    domain = sender.rsplit("@", 1)[-1].strip().lower()
    if not domain or "@" not in sender:
        return False
    stanzas = _verdicts(msg)
    if stanzas is None:
        # Mail arriving from outside always carries Gmail's stamp, so a
        # message with no verdict of Gmail's can only have been sent by the
        # account itself — and if somebody else's header is in there instead,
        # that is not a message Gmail received from outside unexamined.
        return sender == ACCOUNT and not msg.get_all("Authentication-Results")
    for tokens in stanzas:
        method, _, result = tokens[0].partition("=")
        if result != "pass":
            continue
        properties = dict(
            token.split("=", 1) for token in tokens[1:] if "=" in token
        )
        if method == "dmarc" and _domain_of(properties.get("header.from", "")) == domain:
            return True
        if method == "dkim" and domain in {
            _domain_of(properties.get("header.i", "")),
            _domain_of(properties.get("header.d", "")),
        }:
            return True
    return False


def _first_pdf(msg: EmailMessage) -> bytes | None:
    for part in msg.iter_attachments():
        name = (part.get_filename() or "").lower()
        if part.get_content_type() == "application/pdf" or name.endswith(".pdf"):
            data = part.get_content()
            if isinstance(data, bytes) and data[:5] == b"%PDF-":
                return data
    return None


def _label(imap: imaplib.IMAP4_SSL, uid: bytes, label: str) -> bool:
    """Add a Gmail label. Returns whether the server actually took it.

    imaplib *returns* a "NO" response for a command the server declines — it
    raises only on "BAD" — so a call whose status is not read cannot tell a
    stored label from a refused one. An unlabelled message is found again by
    every later poll, which is how one welcome became a fortnight of them.
    """
    status, _ = imap.uid("STORE", uid, "+X-GM-LABELS", f"({label})")
    return status == "OK"


def _reject(imap: imaplib.IMAP4_SSL, uid: bytes) -> None:
    """Label a message rejected, and say so when the label does not take.

    Nothing is sent to a rejected message, so a refused label costs only
    another look at it, and another rejection, on the next poll.
    """
    if not _label(imap, uid, LABEL_REJECTED):
        print("[mailbox] the rejection label was refused; this mail will be looked at again")


def _search(imap: imaplib.IMAP4_SSL, query: str) -> list[bytes]:
    """Gmail search syntax, sent as one IMAP quoted string — so no inner quotes."""
    status, data = imap.uid("SEARCH", "X-GM-RAW", f'"{query}"')
    return data[0].split() if status == "OK" and data and data[0] else []


def _fetch(imap: imaplib.IMAP4_SSL, uid: bytes, what: str) -> EmailMessage | None:
    status, fetched = imap.uid("FETCH", uid, what)
    if status != "OK" or not fetched or not isinstance(fetched[0], tuple):
        return None
    return email.message_from_bytes(fetched[0][1], policy=email.policy.default)


def _body_text(msg: EmailMessage) -> str:
    """The message body as plain text, for finding a DOI in it."""
    try:
        part = msg.get_body(preferencelist=("plain", "html"))
        if part is None:
            return ""
        text = part.get_content()
    except Exception:  # noqa: BLE001 - an odd body is not worth failing over
        return ""
    if not isinstance(text, str):
        return ""
    if part.get_content_type() == "text/html":
        text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.S | re.I)
        text = re.sub(r"<[^>]+>", " ", text)
    return unescape(text)


def collect() -> tuple[dict[int, dict], list[dict], list[dict]]:
    """Read the mailbox once. Returns (replies, one-offs, list requests).

    Three passes, one session: PDFs replied to a numbered request, one-off
    requests from the owner, then subscribe and unsubscribe mails. Each writes
    a manifest acted on later, so this stays standard-library only and a quiet
    poll costs seconds.
    """
    password = os.environ.get("GMAIL_APP_PASSWORD")
    if not password:
        print("[mailbox] GMAIL_APP_PASSWORD unset; skipping mailbox")
        return {}, [], []
    allowed = allowed_senders()
    out_dir = drop_dir()
    out_dir.mkdir(parents=True, exist_ok=True)

    found: dict[int, dict] = {}
    one_offs: list[dict] = []
    list_requests: list[dict] = []
    imap = imaplib.IMAP4_SSL(IMAP_HOST)
    try:
        imap.login(ACCOUNT, password)
        folder = _all_mail(imap)
        imap.select(folder)
        # Gmail search syntax, sent as one IMAP quoted string — so no inner
        # quotes. It narrows candidates; SUBJECT_RE below does exact matching.
        query = (
            "subject:(Science TLDR) has:attachment filename:pdf "
            f"-label:{LABEL_PROCESSED} -label:{LABEL_REJECTED} "
            f"newer_than:{MAX_AGE_DAYS}d"
        )
        uids = _search(imap, query)
        print(f"[mailbox] {len(uids)} candidate repl(ies) in {folder}")

        for uid in uids:
            msg = _fetch(imap, uid, "(BODY.PEEK[])")
            if msg is None:
                continue
            subject = str(msg.get("Subject", ""))
            sender = parseaddr(str(msg.get("From", "")))[1].lower()
            match = SUBJECT_RE.search(subject)
            if not match:
                continue
            issue = int(match.group(1))

            if sender not in allowed:
                print(f"[mailbox] #{issue}: rejecting PDF from non-allow-listed sender")
                _reject(imap, uid)
                continue
            if not _authenticated(msg, sender):
                print(f"[mailbox] #{issue}: rejecting — sender failed authentication")
                _reject(imap, uid)
                continue
            pdf = _first_pdf(msg)
            if pdf is None:
                print(f"[mailbox] #{issue}: reply has no readable PDF attachment")
                _reject(imap, uid)
                continue

            # A later reply for the same Issue supersedes an earlier one.
            path = out_dir / f"issue-{issue}.pdf"
            path.write_bytes(pdf)
            found[issue] = {"uid": uid.decode(), "path": str(path)}
            print(f"[mailbox] #{issue}: PDF received ({len(pdf) / 1e6:.1f} MB)")

        one_offs = _collect_one_offs(imap, out_dir)
        list_requests = _collect_list_requests(imap)
    finally:
        try:
            imap.logout()
        except Exception:  # noqa: BLE001 - logout failure is irrelevant
            pass

    (out_dir / MANIFEST).write_text(json.dumps(found), encoding="utf-8")
    (out_dir / ONEOFF_MANIFEST).write_text(json.dumps(one_offs), encoding="utf-8")
    (out_dir / LIST_MANIFEST).write_text(json.dumps(list_requests), encoding="utf-8")
    return found, one_offs, list_requests


def _collect_one_offs(imap: imaplib.IMAP4_SSL, out_dir: Path) -> list[dict]:
    """One-off requests from the owner: {uid, subject, note, dois, pdf}.

    The search is by sender and freshness only, because Gmail's query parser
    reads the hyphen in "one-off" as an exclusion. Subjects are matched here
    instead, on headers alone, so the body of an unrelated message is never
    fetched.
    """
    owner = owner_address()
    if not owner:
        print("[mailbox] PDF_REQUEST_TO unset; not accepting one-off requests")
        return []
    query = (
        f"from:{owner} -label:{LABEL_PROCESSED} -label:{LABEL_REJECTED} "
        f"newer_than:{ONEOFF_MAX_AGE_DAYS}d"
    )
    found: list[dict] = []
    for uid in _search(imap, query):
        header = _fetch(imap, uid, "(BODY.PEEK[HEADER])")
        if header is None:
            continue
        subject = str(header.get("Subject", ""))
        if SUBJECT_RE.search(subject):
            continue  # a reply to a numbered request; the first pass owns it
        note = one_off_note(subject)
        if note is None:
            continue
        msg = _fetch(imap, uid, "(BODY.PEEK[])")
        if msg is None:
            continue
        sender = parseaddr(str(msg.get("From", "")))[1].lower()
        # A From line can be forged; Gmail's own verdict on it cannot.
        if sender != owner or not _authenticated(msg, sender):
            print("[mailbox] one-off: rejecting — not the owner, or failed authentication")
            _reject(imap, uid)
            continue
        body = _body_text(msg)
        entry = {
            "uid": uid.decode(),
            "subject": subject,
            "note": note,
            "dois": dois_in(body),
            "urls": urls_in(body),
            "fields": fields_in(body),
            "pdf": None,
        }
        pdf = _first_pdf(msg)
        if pdf is not None:
            path = out_dir / f"one-off-{uid.decode()}.pdf"
            path.write_bytes(pdf)
            entry["pdf"] = str(path)
        found.append(entry)
        print(
            f"[mailbox] one-off request {subject[:60]!r}: "
            f"{len(entry['dois'])} DOI(s) in the body, "
            f"{'PDF attached' if pdf else 'no PDF'}"
        )
    return found


def collect_list() -> list[dict]:
    """One IMAP session for the subscribe and unsubscribe pass alone.

    The episode workflow's poll does this as its third pass, but that workflow
    is scheduled for episodes, not for people joining a mailing list. This is
    the same work on its own schedule, so a subscription no longer waits on an
    episode sweep happening — and it can be run by hand, which the episode
    workflow cannot be without taking a publish slot with it.
    """
    password = os.environ.get("GMAIL_APP_PASSWORD")
    if not password:
        print("[mailbox] GMAIL_APP_PASSWORD unset; skipping mailbox")
        return []
    imap = imaplib.IMAP4_SSL(IMAP_HOST)
    try:
        imap.login(ACCOUNT, password)
        imap.select(_all_mail(imap))
        return _collect_list_requests(imap)
    finally:
        try:
            imap.logout()
        except Exception:  # noqa: BLE001 - logout failure is irrelevant
            pass


def _collect_list_requests(imap: imaplib.IMAP4_SSL) -> list[dict]:
    """Subscribe and unsubscribe mails: {uid, address, wants, subject, message_id}.

    Headers only — the body is never fetched, because the subject carries the
    whole request and the address can only be the verified sender. A message
    the first two passes own (a numbered reply, a one-off) is left to them.
    """
    query = (
        "subject:(subscribe OR unsubscribe) "
        f"-label:{LABEL_PROCESSED} -label:{LABEL_REJECTED} "
        f"newer_than:{LIST_MAX_AGE_DAYS}d"
    )
    found: list[dict] = []
    for uid in _search(imap, query):
        header = _fetch(imap, uid, "(BODY.PEEK[HEADER])")
        if header is None:
            continue
        subject = str(header.get("Subject", ""))
        if SUBJECT_RE.search(subject) or one_off_note(subject) is not None:
            continue
        wants = list_request(subject)
        if wants is None:
            continue
        sender = parseaddr(str(header.get("From", "")))[1].lower()
        if not sender or sender == ACCOUNT:
            continue  # our own digest, bounced or forwarded back to us
        if automated(header):
            print(f"[list] ignoring an automated {wants} message")
            _reject(imap, uid)
            continue
        # A From line can be forged; Gmail's own verdict on it cannot. Without
        # this, one message could sign up — or cut off — anybody.
        if not mailing_list.valid(sender) or not _authenticated(header, sender):
            print(f"[list] rejecting a {wants}: the sender could not be verified")
            _reject(imap, uid)
            continue
        entry = {
            "uid": uid.decode(),
            "address": sender,
            "wants": wants,
            "subject": subject,
            # Carried through the manifest so the answer threads under
            # the request instead of arriving as a loose message.
            "message_id": str(header.get("Message-ID", "")),
        }
        # The owner may name who to add: "subscribe alice@example.com". The
        # original complaint was people asking *him* to join, and self-service
        # only helps someone who writes to the mailbox themselves. Restricted
        # to the owner's own verified address, exactly as a one-off request is
        # — anyone else naming an address simply gets subscribed themselves.
        targets = on_behalf_targets(subject, sender)
        if targets:
            print(f"[list] {wants} from the owner for {len(targets)} address(es)")
            found += [
                dict(entry, address=target, on_behalf=True, notify=sender)
                for target in targets
            ]
            continue
        found.append(entry)
        print(f"[list] {wants} request received")
    return found


def list_requests_received() -> list[dict]:
    """The list manifest written by collect() earlier in this run."""
    manifest = drop_dir() / LIST_MANIFEST
    if not manifest.exists():
        return []
    return json.loads(manifest.read_text())


def handle_list_requests(requests: list[dict] | None = None) -> tuple[int, int]:
    """Act on subscribe and unsubscribe mails. Returns (recorded, to welcome).

    The change is stored first, the message labelled next, and only then is
    anything sent. A request whose change could not be stored is left
    unlabelled and picked up by the next poll, so nobody is ever told they are
    off a list they are still on.

    Someone who has just joined is left for `send_welcomes()`, which runs once
    the markdown package is installed and can send them the digest itself.
    Their mail stays unlabelled until it goes, so a run that dies in between
    simply sends it on the next poll.
    """
    requests = list_requests_received() if requests is None else requests
    if not requests:
        return 0, 0
    answers = mailing_list.apply_requests(requests)
    pending: list[dict] = []
    recorded = len(answers)

    # What the owner asked for on somebody else's behalf: one note naming
    # every address, not one note per address. Labelled here, as soon as the
    # change is stored and he has been told — the welcome digests below are
    # best-effort after that, and a missed one costs a new subscriber this
    # week's digest rather than re-adding everybody on the next poll.
    on_behalf = [a for a in answers if a.get("on_behalf")]
    for uid in dict.fromkeys(a["uid"] for a in on_behalf):
        group = [a for a in on_behalf if a["uid"] == uid]
        if not mark_uid(uid):
            print("[list] an owner's change could not be labelled; it may be answered twice")
        subject, body = mailing_list.on_behalf_note(group)
        reply_to(group[0]["notify"], subject, body, in_reply_to=group[0].get("message_id"))
    pending += [a for a in on_behalf if a["outcome"] in mailing_list.WELCOME_OUTCOMES]

    for answered in answers:
        if answered.get("on_behalf"):
            continue
        if answered["outcome"] in mailing_list.WELCOME_OUTCOMES:
            pending.append(answered)
            continue
        if not mark_uid(answered["uid"]):
            # The change is stored, so the list is right; the next poll reads
            # the same mail and sends the same one-line note again.
            print("[list] a recorded change could not be labelled; it may be answered twice")
        reply_to(
            answered["address"],
            answered["subject"],
            answered["body"],
            in_reply_to=answered.get("message_id"),
        )
    drop_dir().mkdir(parents=True, exist_ok=True)
    (drop_dir() / WELCOME_MANIFEST).write_text(json.dumps(pending), encoding="utf-8")
    return recorded, len(pending)


def welcomes_pending() -> list[dict]:
    """New subscribers recorded by this run's mailbox check."""
    manifest = drop_dir() / WELCOME_MANIFEST
    if not manifest.exists():
        return []
    return json.loads(manifest.read_text())


def send_welcomes(pending: list[dict] | None = None) -> int:
    """Send the most recent digest to whoever just subscribed.

    The mail is labelled first and the digest sent second; the comment on that
    line is the trade it makes.
    """
    pending = welcomes_pending() if pending is None else pending
    if not pending:
        return 0
    digest = mailing_list.latest_digest()
    if digest is None:
        print("[list] no digest to send as a welcome; sending the short note")
    sent = 0
    for entry in pending:
        try:
            outcome = "added-on-behalf" if entry.get("on_behalf") else entry["outcome"]
            subject, text, html = mailing_list.welcome_message(
                digest, outcome, send_email.SENDER
            )
        except Exception as exc:  # noqa: BLE001 - never leave a subscriber silent
            print(f"[list] could not build the welcome ({exc}); sending the short note")
            subject, text, html = entry["subject"], entry["body"], None
        # Labelled *before* sending, deliberately. The welcome is the whole
        # digest, about 100 KB, and an unlabelled request is found again by
        # every poll for a fortnight: sending first made one refused label
        # cost seventy copies. Labelling first costs at worst one welcome to
        # somebody who is on the list either way and gets Sunday's digest.
        if not mark_uid(entry["uid"]):
            print("[list] could not label a welcome request; not sending, to avoid repeating it")
            continue
        if reply_to(
            entry["address"],
            subject,
            text,
            html,
            unsubscribe=send_email.SENDER,
            in_reply_to=entry.get("message_id"),
        ):
            sent += 1
            print(f"[list] welcomed a new subscriber with the {digest[0] if digest else 'short'} digest")
        else:
            print("[list] a welcome could not be sent; they are subscribed and get the next digest")
    return sent


def reply_to(
    address: str,
    subject: str,
    body: str,
    html: str | None = None,
    *,
    unsubscribe: str | None = None,
    in_reply_to: str | None = None,
) -> bool:
    """One message to someone who wrote in. Never raises.

    `in_reply_to` threads it under what they sent, so the answer arrives in
    the conversation rather than beside it. `unsubscribe` is for the welcome,
    which is the digest itself and so wants the list headers with it.
    """
    if not address or not os.environ.get("GMAIL_APP_PASSWORD"):
        print("[list] no mail password; not answering")
        return False
    try:
        send_email.send(
            subject=subject[:200],
            body_text=body,
            recipients=[address],
            body_html=html,
            unsubscribe=unsubscribe,
            in_reply_to=in_reply_to,
        )
    except Exception as exc:  # noqa: BLE001 - the stored list is the record
        print(f"[list] could not answer: {send_email.failure_reason(exc)}")
        return False
    return True


def record_reply(issue_number: int, uid: str, path: Path) -> None:
    """Treat a supplied PDF as a reply to this Issue.

    A one-off arrives before its Issue exists, so it cannot be saved under the
    Issue's name. Once the Issue is open, recording it here makes it
    indistinguishable from a PDF replied to a request: the sweep bundles it,
    and the email is consumed only when the PDF can no longer be lost.
    """
    manifest = drop_dir() / MANIFEST
    current = json.loads(manifest.read_text()) if manifest.exists() else {}
    current[str(issue_number)] = {"uid": uid, "path": str(path)}
    manifest.write_text(json.dumps(current), encoding="utf-8")


def one_offs_received() -> list[dict]:
    """The one-off manifest written by collect() earlier in this run."""
    manifest = drop_dir() / ONEOFF_MANIFEST
    if not manifest.exists():
        return []
    return json.loads(manifest.read_text())


def received() -> dict[int, dict]:
    """The manifest written by collect() earlier in this run, if any."""
    manifest = drop_dir() / MANIFEST
    if not manifest.exists():
        return {}
    return {int(k): v for k, v in json.loads(manifest.read_text()).items()}


def mark_uid(uid: str, label: str = LABEL_PROCESSED) -> bool:
    """Label one message so later polls ignore it. False if it did not take.

    Whoever calls this has to care about the answer: an unlabelled message is
    read again by every later poll, so a refusal taken for success means the
    same mail is answered again, and again, until it ages out of the search.
    """
    password = os.environ.get("GMAIL_APP_PASSWORD")
    if not uid or not password:
        return False
    imap = imaplib.IMAP4_SSL(IMAP_HOST)
    try:
        imap.login(ACCOUNT, password)
        imap.select(_all_mail(imap))
        return _label(imap, uid.encode(), label)
    finally:
        try:
            imap.logout()
        except Exception:  # noqa: BLE001
            pass


def mark_processed(issue_number: int) -> None:
    """Label a used reply so later polls ignore it."""
    entry = received().get(issue_number)
    if entry and mark_uid(entry["uid"]):
        print(f"  [mailbox] #{issue_number}: reply marked {LABEL_PROCESSED}")


def answer(subject: str, body: str) -> bool:
    """Write back to the owner about a one-off request.

    One message per request. When the request became an Issue the subject
    carries that Issue's tag, so replying to it with the PDF attached lands in
    the ordinary reply pass — the confirmation doubles as the PDF thread.
    """
    owner = owner_address()
    if not owner or not os.environ.get("GMAIL_APP_PASSWORD"):
        print("[one-off] no owner address or no mail password; not answering")
        return False
    try:
        send_email.send(subject=subject[:200], body_text=body, recipients=[owner])
    except Exception as exc:  # noqa: BLE001 - the Issue is the record; mail is a courtesy
        print(f"[one-off] could not answer the request: {send_email.failure_reason(exc)}")
        return False
    print(f"[one-off] answered: {subject[:70]}")
    return True


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "check"
    if command == "welcome":
        print(f"[list] {send_welcomes()} welcome(s) sent")
        return
    if command == "list":
        recorded, welcoming = handle_list_requests(collect_list())
        print(f"[list] {recorded} change(s) recorded, {welcoming} to welcome")
        output = os.environ.get("GITHUB_OUTPUT")
        if output:
            with open(output, "a", encoding="utf-8") as fh:
                fh.write(f"welcome={'true' if welcoming else 'false'}\n")
        return
    if command != "check":
        sys.exit(f"unknown command: {command}")
    replies, one_offs, list_requests = collect()
    # Recorded here, in the standard-library step: joining the list should not
    # wait on a dependency install. This is the second chance at a request —
    # the mailing-list workflow is the first — and whichever gets there first
    # labels the mail.
    recorded, welcoming = handle_list_requests(list_requests)
    if recorded:
        print(f"[list] {recorded} subscription change(s) recorded")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as fh:
            fh.write(f"found={'true' if replies or one_offs else 'false'}\n")
            fh.write(f"welcome={'true' if welcoming else 'false'}\n")


if __name__ == "__main__":
    main()
