"""Emailing a paper in: what counts as a request, and what comes back.

The email path is the only one that lets a message from outside choose what
the show covers, so the sender rules matter as much as the parsing. See
pdf_mailbox.py and generate_episode.queue_one_offs().

Run: uv run python -m unittest discover tests
"""
from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import add_paper  # noqa: E402
import generate_episode as ge  # noqa: E402
import github_issue  # noqa: E402
import pdf_mailbox as mailbox  # noqa: E402

DOI = "10.1016/j.chembiol.2026.09.022"
OWNER = "ray@example.com"


class SubjectTests(unittest.TestCase):
    def test_a_request_starts_with_one_off_and_the_rest_is_a_note(self):
        self.assertEqual(mailbox.one_off_note("one-off: the spacer paper"), "the spacer paper")
        self.assertEqual(mailbox.one_off_note("One Off — HERV-K"), "HERV-K")
        self.assertEqual(mailbox.one_off_note("Re: one-off"), "")
        self.assertEqual(mailbox.one_off_note("Fwd: ONE-OFF  please"), "please")

    def test_the_phrase_has_to_lead(self):
        # Otherwise an ordinary sentence commissions an episode.
        self.assertIsNone(mailbox.one_off_note("just a one-off thought about figures"))
        self.assertIsNone(mailbox.one_off_note("fibre paper"))

    def test_a_reply_to_a_numbered_request_is_not_a_one_off(self):
        subject = "Re: [Science TLDR #40] PDF wanted by 9:00 pm Pacific: Whitehall"
        self.assertIsNotNone(mailbox.SUBJECT_RE.search(subject))

    def test_our_own_confirmation_carries_the_tag_so_a_pdf_reply_is_matched(self):
        # queue_one_offs() answers with this shape; the reply pass must own it.
        subject = f"[{mailbox.SUBJECT_TAG}112] one-off: the spacer paper"
        self.assertEqual(int(mailbox.SUBJECT_RE.search(subject).group(1)), 112)


class DoiTests(unittest.TestCase):
    def test_distinct_dois_in_order(self):
        text = f"see https://doi.org/{DOI} and 10.1038/x-1, plus {DOI} again."
        self.assertEqual(mailbox.dois_in(text), [DOI, "10.1038/x-1"])

    def test_trailing_punctuation_is_not_part_of_the_doi(self):
        self.assertEqual(mailbox.dois_in(f"({DOI})."), [DOI])

    def test_nothing_in_nothing(self):
        self.assertEqual(mailbox.dois_in(""), [])
        self.assertEqual(mailbox.dois_in("no identifiers here"), [])

    def test_a_doi_is_read_off_a_real_pdf(self):
        try:
            from reportlab.pdfgen import canvas
        except ImportError:
            self.skipTest("reportlab is not installed")
        buffer = io.BytesIO()
        pdf = canvas.Canvas(buffer)
        pdf.drawString(70, 760, "Shared alpha-helix chimeraffibodies")
        pdf.drawString(70, 740, f"https://doi.org/{DOI}")
        pdf.showPage()
        pdf.save()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "paper.pdf"
            path.write_bytes(buffer.getvalue())
            self.assertEqual(add_paper.dois_from_pdf(path), [DOI])

    def test_a_doi_broken_across_a_line_is_still_found(self):
        """The Lancet prints its DOI in a narrow sidebar, so the URL wraps.

        pypdf extracts it as "https://doi.org/10.1016/" then
        "S0140-6736(25)01186-9". DOI_RE needs a character after the slash, so
        it matched nothing and a one-off was refused for a paper carrying its
        DOI on page one.
        """
        wrapped = "Published Online\nJune 30, 2025\nhttps://doi.org/10.1016/ \nS0140-6736(25)01186-9\nSee Comment page 209"
        self.assertEqual(mailbox.dois_in(wrapped), ["10.1016/S0140-6736(25)01186-9"])

    def test_a_break_after_a_hyphen_is_rejoined_too(self):
        # The other place a URL wraps.
        self.assertEqual(
            mailbox.dois_in("https://doi.org/10.1016/S0140-\n6736(25)01186-9"),
            ["10.1016/S0140-6736(25)01186-9"],
        )

    def test_prose_after_a_complete_doi_is_not_swallowed(self):
        """The failure that would actually publish the wrong paper."""
        self.assertEqual(
            mailbox.dois_in(f"{DOI}\nSee Comment page 209"), [DOI])
        self.assertEqual(
            mailbox.dois_in("10.1038/s41586-026-1\nNature news and views"),
            ["10.1038/s41586-026-1"])

    def test_a_line_ending_in_a_digit_is_left_alone(self):
        # Two separate DOIs stacked in a reference list stay separate.
        self.assertEqual(
            mailbox.dois_in("10.1038/abc123\n10.1016/xyz789"),
            ["10.1038/abc123", "10.1016/xyz789"])

    def test_unwrapping_changes_nothing_when_there_is_nothing_to_join(self):
        for text in ("", "no identifiers here", f"see {DOI} and that is all",
                     "a line ending in a slash /\nand the next one"):
            with self.subTest(text=text[:30]):
                self.assertEqual(mailbox.unwrap_dois(text), text)

    def test_the_wrapped_doi_is_read_off_a_real_pdf(self):
        """End to end, in the layout that caused it: DOI alone in a column."""
        try:
            from reportlab.pdfgen import canvas
        except ImportError:
            self.skipTest("reportlab is not installed")
        buffer = io.BytesIO()
        pdf = canvas.Canvas(buffer)
        pdf.drawString(60, 760, "Evaluating the impact of two decades of USAID")
        pdf.drawString(60, 740, "interventions and projecting the effects")
        # The masthead sidebar: a narrow column far to the right.
        pdf.drawString(430, 700, "Lancet 2025; 406: 283-94")
        pdf.drawString(430, 686, "Published Online")
        pdf.drawString(430, 672, "https://doi.org/10.1016/")
        pdf.drawString(430, 658, "S0140-6736(25)01186-9")
        pdf.showPage()
        pdf.save()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lancet.pdf"
            path.write_bytes(buffer.getvalue())
            self.assertEqual(add_paper.dois_from_pdf(path),
                             ["10.1016/S0140-6736(25)01186-9"])

    def test_several_dois_are_refused_by_saying_so(self):
        """"I could not find a DOI" sends the sender hunting for one that is there."""
        request = {"subject": "one-off", "note": "n", "dois": [], "urls": [],
                   "fields": {}, "pdf": "x.pdf"}
        with mock.patch.object(add_paper, "dois_from_pdf",
                               return_value=["10.1/a", "10.2/b"]):
            with self.assertRaises(add_paper.Refused) as caught:
                add_paper.from_email(request)
        message = str(caught.exception)
        self.assertIn("several DOIs", message)
        self.assertIn("10.1/a", message)
        self.assertNotIn("could not find a DOI", message)

    def test_an_unreadable_pdf_yields_nothing_rather_than_raising(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.pdf"
            path.write_bytes(b"%PDF-1.4 this is not really a pdf")
            self.assertEqual(add_paper.dois_from_pdf(path), [])


class SenderTests(unittest.TestCase):
    def test_only_the_owner_may_commission_an_episode(self):
        env = {"PDF_REQUEST_TO": OWNER, "PDF_SENDER_ALLOWLIST": "colleague@lab.edu"}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(mailbox.owner_address(), OWNER)
            # A colleague may satisfy a PDF request but not choose a paper.
            self.assertIn("colleague@lab.edu", mailbox.allowed_senders())
            self.assertNotEqual(mailbox.owner_address(), "colleague@lab.edu")

    def test_a_display_name_and_a_list_are_tolerated(self):
        with mock.patch.dict(os.environ, {"PDF_REQUEST_TO": f"Ray <{OWNER}>, other@x.com"}):
            self.assertEqual(mailbox.owner_address(), OWNER)

    def test_no_owner_configured_means_no_one_off_path(self):
        with mock.patch.dict(os.environ, {"PDF_REQUEST_TO": ""}):
            self.assertEqual(mailbox.owner_address(), "")
            self.assertEqual(mailbox._collect_one_offs(None, Path(".")), [])

    def test_gmails_verdict_is_what_decides_a_sender_is_real(self):
        msg = EmailMessage()
        msg["From"] = f"Ray <{OWNER}>"
        msg["Authentication-Results"] = "mx.google.com; dmarc=pass header.from=example.com"
        self.assertTrue(mailbox._authenticated(msg, OWNER))
        forged = EmailMessage()
        forged["From"] = f"Ray <{OWNER}>"
        forged["Authentication-Results"] = "mx.google.com; dkim=fail; spf=fail; dmarc=fail"
        self.assertFalse(mailbox._authenticated(forged, OWNER))


class AuthenticationTests(unittest.TestCase):
    """_authenticated() is the whole gate, on this path and on the list's.

    It decides whether a message may commission an episode, supply a PDF, or
    put an address on the weekly digest, and the only thing it can trust is a
    verdict Gmail stamped itself. Every case below is one way a sender could
    write a verdict of their own.
    """

    GMAIL = "mx.google.com; dkim=pass header.i=@victim.com header.b=abc; spf=pass "
    VICTIM = "someone@victim.com"

    def message(self, *results: str, sender: str = VICTIM) -> EmailMessage:
        msg = EmailMessage()
        msg["From"] = f"Somebody <{sender}>"
        for result in results:
            msg["Authentication-Results"] = result
        return msg

    def check(self, *results: str, sender: str = VICTIM) -> bool:
        return mailbox._authenticated(self.message(*results, sender=sender), sender)

    # ----- what has to keep working ---------------------------------------

    def test_an_ordinary_gmail_sender_is_accepted(self):
        self.assertTrue(
            self.check(
                "mx.google.com; dkim=pass header.i=@gmail.com header.s=20230601; "
                "spf=pass smtp.mailfrom=someone@gmail.com; "
                "dmarc=pass (p=NONE sp=QUARANTINE dis=NONE) header.from=gmail.com",
                sender="someone@gmail.com",
            )
        )

    def test_a_dkim_pass_alone_is_enough(self):
        # Plenty of real senders publish no DMARC policy at all.
        self.assertTrue(
            self.check("mx.google.com; dkim=pass header.i=@victim.com; dmarc=none")
        )

    def test_header_d_is_read_as_well_as_header_i(self):
        self.assertTrue(self.check("mx.google.com; dkim=pass header.d=victim.com"))

    def test_our_own_mail_has_no_verdict_and_needs_none(self):
        # Nothing Gmail received from outside; it can only have been sent by
        # the account itself.
        msg = EmailMessage()
        msg["From"] = mailbox.ACCOUNT
        self.assertTrue(mailbox._authenticated(msg, mailbox.ACCOUNT))
        self.assertFalse(mailbox._authenticated(msg, self.VICTIM))

    def test_a_failed_verdict_is_still_a_refusal(self):
        self.assertFalse(
            self.check("mx.google.com; dkim=fail header.i=@victim.com; dmarc=fail")
        )

    # ----- the three forgeries --------------------------------------------

    def test_a_verdict_from_another_host_does_not_authorise(self):
        # Gmail strips headers claiming its own authserv-id and adds its own;
        # anything else in there was written by whoever sent the message.
        self.assertFalse(
            self.check("mail.attacker.net; dmarc=pass header.from=victim.com")
        )

    def test_gmails_own_verdict_is_the_one_read_even_with_others_present(self):
        self.assertFalse(
            self.check(
                "mail.attacker.net; dmarc=pass header.from=victim.com",
                "mx.google.com; dkim=fail; spf=fail; dmarc=fail",
            )
        )
        self.assertTrue(
            self.check(
                "mail.attacker.net; dmarc=fail",
                "mx.google.com; dmarc=pass header.from=victim.com",
            )
        )

    def test_a_subdomain_of_the_attacker_is_not_the_senders_domain(self):
        # `f"header.i=@{domain}" in result` was a substring test, so
        # victim.com.attacker.net satisfied victim.com.
        self.assertFalse(
            self.check("mx.google.com; dkim=pass header.i=@victim.com.attacker.net")
        )
        self.assertFalse(
            self.check("mx.google.com; dkim=pass header.d=victim.com.attacker.net")
        )

    def test_a_dmarc_pass_for_another_domain_authorises_nobody(self):
        # dmarc=pass was never tied to header.from, so a pass for the
        # attacker's own domain vouched for any From line.
        self.assertFalse(
            self.check("mx.google.com; dmarc=pass header.from=attacker.net")
        )
        self.assertFalse(self.check("mx.google.com; dmarc=pass"))

    def test_a_pass_hidden_in_a_comment_is_not_a_verdict(self):
        self.assertFalse(
            self.check(
                "mx.google.com; dmarc=fail (dmarc=pass header.from=victim.com) "
                "header.from=victim.com"
            )
        )

    def test_a_verdict_for_one_method_does_not_carry_to_another(self):
        self.assertFalse(
            self.check("mx.google.com; spf=pass smtp.mailfrom=someone@victim.com")
        )

    def test_an_only_forged_header_cannot_impersonate_the_account(self):
        # Mail arriving from outside always carries Gmail's own stamp, so a
        # message with somebody else's and none of Gmail's is not ours.
        self.assertFalse(
            self.check(
                "mail.attacker.net; dmarc=pass header.from=gmail.com",
                sender=mailbox.ACCOUNT,
            )
        )


class QueueTests(unittest.TestCase):
    """What the sweep does with the requests the mailbox saved."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.drop = Path(self._tmp.name)
        self.calls = []
        self.requests = []
        self.result = add_paper.Queued(112, "A real paper", DOI, True)

        def from_email(request):
            if isinstance(self.result, Exception):
                raise self.result
            return self.result

        patches = [
            mock.patch.object(mailbox, "one_offs_received", lambda: list(self.requests)),
            mock.patch.object(mailbox, "drop_dir", lambda: self.drop),
            mock.patch.object(mailbox, "answer",
                              lambda subject, body: self.calls.append(("answer", subject, body)) or True),
            mock.patch.object(mailbox, "mark_uid",
                              lambda uid, label=mailbox.LABEL_PROCESSED: self.calls.append(("mark", uid)) or True),
            mock.patch.object(mailbox, "record_reply",
                              lambda n, uid, path: self.calls.append(("record", n, uid, Path(path).name))),
            mock.patch.object(add_paper, "from_email", from_email),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def answer(self) -> tuple[str, str]:
        found = next(c for c in self.calls if c[0] == "answer")
        return found[1], found[2]

    def test_nothing_waiting_does_nothing(self):
        self.assertEqual(ge.queue_one_offs()[0], [])
        self.assertEqual(self.calls, [])

    def test_a_doi_only_request_is_answered_and_the_email_consumed(self):
        self.requests = [{"uid": "9", "subject": "one-off: spacers", "note": "spacers",
                          "dois": [DOI], "pdf": None}]
        self.assertEqual(ge.queue_one_offs()[0], [])
        subject, body = self.answer()
        self.assertEqual(subject, f"[{mailbox.SUBJECT_TAG}112] one-off: spacers")
        self.assertIn("Queued as Issue #112", body)
        self.assertIn("08:00 UTC", body)
        self.assertIn(("mark", "9"), self.calls)
        self.assertNotIn("record", [c[0] for c in self.calls])

    def test_an_attached_pdf_is_handed_to_the_reply_path(self):
        attached = self.drop / "one-off-9.pdf"
        attached.write_bytes(b"%PDF-1.7 x")
        self.requests = [{"uid": "9", "subject": "one-off", "note": "",
                          "dois": [DOI], "pdf": str(attached)}]
        ge.queue_one_offs()
        self.assertIn(("record", 112, "9", "issue-112.pdf"), self.calls)
        self.assertTrue((self.drop / "issue-112.pdf").is_file())
        self.assertFalse(attached.exists())
        # consume_replies() consumes it later, once it cannot be lost.
        self.assertNotIn("mark", [c[0] for c in self.calls])

    def test_a_paper_with_no_text_is_asked_for_by_return(self):
        self.result = add_paper.Queued(112, "A real paper", DOI, False)
        self.requests = [{"uid": "9", "subject": "one-off", "note": "", "dois": [DOI], "pdf": None}]
        ge.queue_one_offs()
        _, body = self.answer()
        self.assertIn("Reply to this email with the PDF attached", body)
        self.assertIn("papers/issue-112.pdf", body)

    def test_a_refusal_is_explained_and_not_retried(self):
        self.result = add_paper.Refused("that paper is already published")
        self.requests = [{"uid": "9", "subject": "one-off: dupe", "note": "dupe",
                          "dois": [DOI], "pdf": None}]
        self.assertEqual(ge.queue_one_offs()[0], [])
        subject, body = self.answer()
        self.assertEqual(subject, "Re: one-off: dupe")
        self.assertIn("already published", body)
        self.assertIn(("mark", "9"), self.calls)

    def test_an_unexpected_failure_keeps_the_email_for_the_next_sweep(self):
        self.result = RuntimeError("gh is down")
        self.requests = [{"uid": "9", "subject": "one-off", "note": "", "dois": [DOI], "pdf": None}]
        problems, _ = ge.queue_one_offs()
        self.assertEqual(len(problems), 1)
        self.assertIn("could not be queued", problems[0])
        self.assertEqual(self.calls, [])  # no answer, no label: it is retried

    def test_each_request_is_answered_once(self):
        self.requests = [
            {"uid": "9", "subject": "one-off: a", "note": "a", "dois": [DOI], "pdf": None},
            {"uid": "10", "subject": "one-off: b", "note": "b", "dois": ["10.1/b"], "pdf": None},
        ]
        ge.queue_one_offs()
        self.assertEqual(len([c for c in self.calls if c[0] == "answer"]), 2)
        self.assertEqual(len([c for c in self.calls if c[0] == "mark"]), 2)


if __name__ == "__main__":
    unittest.main()


class ListLagTests(unittest.TestCase):
    """An Issue opened seconds ago is not in the Issue list yet.

    2026-11-18, the first one-off to arrive with its PDF attached. The sweep
    opened #138, then listed the pending Issues in the very next call and did
    not get it back. So the PDF was never staged; `consume_replies` decided the
    Issue "isn't waiting" and threw the reply away; and `request_missing_pdfs`,
    which re-fetches the list and by then *could* see #138, emailed a request
    for the PDF that had come attached to the email that opened it.

    Two fetches in one run, two different answers. The list endpoint is
    eventually consistent; a direct GET is not.
    """

    def setUp(self) -> None:
        self.fetched: list[int] = []

        def get_issue(number):
            self.fetched.append(number)
            if number == 404:
                return None
            return {
                "number": number,
                "title": f"paper {number}",
                "body": "",
                "createdAt": f"2026-11-18T01:0{number % 10}:00Z",
                "labels": [{"name": "podcast-pending"}],
            }

        patch = mock.patch.object(github_issue, "get_issue", get_issue)
        patch.start()
        self.addCleanup(patch.stop)

    def listed(self, *numbers: int) -> list[dict]:
        return [
            {"number": n, "title": "", "body": "", "createdAt": "2026-11-01T00:00:00Z",
             "labels": []}
            for n in numbers
        ]

    def test_an_issue_the_list_has_not_caught_up_with_is_fetched_directly(self):
        found = github_issue.ensure_listed(self.listed(40, 43), {138})
        self.assertEqual([i["number"] for i in found], [40, 43, 138])
        self.assertEqual(self.fetched, [138])

    def test_nothing_is_fetched_when_the_list_is_already_complete(self):
        found = github_issue.ensure_listed(self.listed(40, 138), {138})
        self.assertEqual([i["number"] for i in found], [40, 138])
        self.assertEqual(self.fetched, [])

    def test_the_merged_list_stays_in_creation_order(self):
        found = github_issue.ensure_listed(self.listed(40), {138})
        stamps = [i["createdAt"] for i in found]
        self.assertEqual(stamps, sorted(stamps))

    def test_an_issue_that_cannot_be_read_is_skipped_not_fatal(self):
        found = github_issue.ensure_listed(self.listed(40), {404})
        self.assertEqual([i["number"] for i in found], [40])

    def test_queue_one_offs_hands_back_what_it_opened(self):
        # Which is how the sweep knows to go and fetch it.
        with mock.patch.object(mailbox, "one_offs_received", lambda: []):
            self.assertEqual(ge.queue_one_offs(), ([], []))


class NeverAskForAPaperNobodyTriedTests(unittest.TestCase):
    """request_missing_pdfs re-fetches, so it can see Issues staging never did."""

    def setUp(self) -> None:
        self.asked: list[int] = []
        patches = [
            mock.patch.object(ge.PapersState, "reached", True),
            mock.patch.object(ge.PapersState, "transient", set()),
            mock.patch.object(
                ge, "request_pdf",
                lambda issue, meta: self.asked.append(issue["number"]),
            ),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def issue(self, number: int) -> dict:
        return {"number": number, "title": "t", "body": "", "createdAt": "2026-11-18T01:00:00Z",
                "labels": []}

    def test_an_issue_opened_after_staging_is_left_for_the_next_sweep(self):
        issues = [self.issue(138)]
        ge.request_missing_pdfs(issues, {}, considered=set())
        self.assertEqual(self.asked, [], "asked for a PDF nobody tried to find")

    def test_an_issue_staging_did_look_at_is_still_asked_about(self):
        issues = [self.issue(40)]
        ge.request_missing_pdfs(issues, {}, considered={40})
        self.assertEqual(self.asked, [40])

    def test_without_the_argument_nothing_changes(self):
        # The old two-argument call still behaves as it did.
        ge.request_missing_pdfs([self.issue(40)], {})
        self.assertEqual(self.asked, [40])
