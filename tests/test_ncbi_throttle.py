"""NCBI's rate limit, and the Friday pick it cost on 2026-12-11.

The picker crawled PubMed trending, then called esummary.fcgi once per paper
in a tight loop with no API key, no tool name and no retry — while
NCBI_API_KEY sat in the workflow's environment, wired only into paper_text.
NCBI answered 429 on the second paper and the whole Friday pick died with a
traceback, so no Issue was opened and there was no Friday episode.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import requests  # noqa: E402

import paper_text  # noqa: E402
import select_friday_paper as sfp  # noqa: E402

ESUMMARY = f"{paper_text.NCBI_EUTILS}/esummary.fcgi"


class Resp:
    def __init__(self, status=200, payload=None, headers=None, content=b""):
        self.status_code = status
        self._payload = payload or {}
        self.headers = headers or {}
        self.content = content

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code), response=self)


def doi_payload(pmid, doi):
    return {"result": {pmid: {"articleids": [{"idtype": "doi", "value": doi}]}}}


class Caller:
    """A fake requests.get that replays a queue of responses."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": dict(params or {})})
        return self.responses.pop(0) if self.responses else Resp(200)


class FakeTime:
    def __init__(self):
        self.t = 1000.0
        self.slept = []

    def clock(self):
        return self.t

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.t += seconds


class NcbiGetTests(unittest.TestCase):
    def setUp(self):
        paper_text._ncbi_last_call = 0.0

    def test_every_call_names_the_tool_and_sends_the_key(self):
        """The whole point: the key was in the environment and never sent."""
        caller = Caller([Resp(200, {"ok": True})])
        clk = FakeTime()
        with mock.patch.dict("os.environ", {"NCBI_API_KEY": "secret-key"}):
            paper_text.ncbi_get(
                ESUMMARY, {"db": "pubmed"}, get=caller, sleep=clk.sleep, clock=clk.clock
            )
        params = caller.calls[0]["params"]
        self.assertEqual(params["tool"], "sciencetldr")
        self.assertEqual(params["api_key"], "secret-key")

    def test_no_email_address_is_ever_sent(self):
        caller = Caller([Resp(200)])
        clk = FakeTime()
        with mock.patch.dict("os.environ", {"NCBI_API_KEY": "k"}):
            paper_text.ncbi_get(
                ESUMMARY, {"db": "pubmed"}, get=caller, sleep=clk.sleep, clock=clk.clock
            )
        params = caller.calls[0]["params"]
        self.assertNotIn("email", params)
        for value in params.values():
            self.assertNotIn("@", str(value))

    def test_a_missing_key_is_simply_absent(self):
        caller = Caller([Resp(200)])
        clk = FakeTime()
        with mock.patch.dict("os.environ", {}, clear=True):
            paper_text.ncbi_get(
                ESUMMARY, {"db": "pubmed"}, get=caller, sleep=clk.sleep, clock=clk.clock
            )
        self.assertNotIn("api_key", caller.calls[0]["params"])

    def test_a_429_is_retried_and_then_succeeds(self):
        caller = Caller([Resp(429), Resp(200, {"ok": True})])
        clk = FakeTime()
        resp = paper_text.ncbi_get(
            ESUMMARY, {"db": "pubmed"}, get=caller, sleep=clk.sleep, clock=clk.clock
        )
        self.assertEqual(resp.json(), {"ok": True})
        self.assertEqual(len(caller.calls), 2)

    def test_it_gives_up_after_the_last_try_and_raises(self):
        caller = Caller([Resp(429), Resp(429), Resp(429)])
        clk = FakeTime()
        with self.assertRaises(requests.HTTPError):
            paper_text.ncbi_get(
                ESUMMARY, {"db": "x"}, tries=3,
                get=caller, sleep=clk.sleep, clock=clk.clock,
            )
        self.assertEqual(len(caller.calls), 3)

    def test_backoff_grows_between_attempts(self):
        caller = Caller([Resp(429), Resp(429), Resp(200)])
        clk = FakeTime()
        paper_text.ncbi_get(
            ESUMMARY, {"db": "x"}, get=caller, sleep=clk.sleep, clock=clk.clock
        )
        waits = [s for s in clk.slept if s >= paper_text.NCBI_BACKOFF]
        self.assertEqual(waits, [2.0, 4.0])

    def test_a_sane_retry_after_is_honoured(self):
        caller = Caller([Resp(429, headers={"Retry-After": "7"}), Resp(200)])
        clk = FakeTime()
        paper_text.ncbi_get(
            ESUMMARY, {"db": "x"}, get=caller, sleep=clk.sleep, clock=clk.clock
        )
        self.assertIn(7.0, clk.slept)

    def test_an_absurd_retry_after_is_ignored_for_our_own_backoff(self):
        for silly in ("3600", "-5", "soon", ""):
            with self.subTest(header=silly):
                paper_text._ncbi_last_call = 0.0
                caller = Caller([Resp(429, headers={"Retry-After": silly}), Resp(200)])
                clk = FakeTime()
                paper_text.ncbi_get(
                    ESUMMARY, {"db": "x"}, get=caller, sleep=clk.sleep, clock=clk.clock
                )
                self.assertNotIn(3600.0, clk.slept)
                self.assertIn(2.0, clk.slept)

    def test_calls_are_paced_apart(self):
        """Ten back-to-back lookups are what tripped the limit."""
        clk = FakeTime()
        caller = Caller([Resp(200) for _ in range(5)])
        for _ in range(5):
            paper_text.ncbi_get(
                ESUMMARY, {"db": "x"}, get=caller, sleep=clk.sleep, clock=clk.clock
            )
        paces = [s for s in clk.slept if 0 < s <= paper_text.NCBI_MIN_INTERVAL]
        self.assertGreaterEqual(len(paces), 4)

    def test_a_404_is_not_retried(self):
        caller = Caller([Resp(404)])
        clk = FakeTime()
        with self.assertRaises(requests.HTTPError):
            paper_text.ncbi_get(
                ESUMMARY, {"db": "x"}, get=caller, sleep=clk.sleep, clock=clk.clock
            )
        self.assertEqual(len(caller.calls), 1)


def trending(n=10):
    return [
        {"pmid": str(16487570 + i), "title": f"Paper {i}", "journal_citation": "J. 2026"}
        for i in range(n)
    ]


class FridayPickTests(unittest.TestCase):
    def setUp(self):
        paper_text._ncbi_last_call = 0.0

    def _run(self, responses):
        caller = Caller(responses)
        with mock.patch.object(sfp, "fetch_pubmed_trending", return_value=trending()), \
             mock.patch.object(paper_text.requests, "get", caller), \
             mock.patch.object(paper_text.time, "sleep", lambda s: None), \
             mock.patch.object(sfp.crossref_lookup, "crossref_metadata",
                               return_value={"title": "T", "is_preprint": False}):
            return sfp.pubmed_candidates(set(), limit=2), caller

    def test_the_2026_12_11_pick_now_survives_its_429(self):
        """Exactly the failure: a 429 on the second paper of the crawl."""
        responses = [
            Resp(200, doi_payload("16487570", "10.1/a")),
            Resp(429),
            Resp(200, doi_payload("16487571", "10.1/b")),
        ]
        found, _ = self._run(responses)
        self.assertEqual([c["doi"] for c in found], ["10.1/a", "10.1/b"])

    def test_one_paper_ncbi_will_not_answer_for_does_not_cost_the_week(self):
        responses = [Resp(429)] * paper_text.NCBI_TRIES + [
            Resp(200, doi_payload("16487571", "10.1/b")),
            Resp(200, doi_payload("16487572", "10.1/c")),
        ]
        found, _ = self._run(responses)
        self.assertEqual([c["doi"] for c in found], ["10.1/b", "10.1/c"])

    def test_ncbi_refusing_everything_fails_loudly_instead_of_saying_nothing_new(self):
        """'No candidates' exits 0 and alerts nobody. An outage is not that."""
        with self.assertRaises(SystemExit) as caught:
            self._run([Resp(429)] * (paper_text.NCBI_TRIES * 10))
        self.assertIn("refused", str(caught.exception))

    def test_a_paper_with_no_doi_is_skipped_not_carried_forward(self):
        responses = [
            Resp(200, {"result": {"16487570": {"articleids": []}}}),
            Resp(200, doi_payload("16487571", "10.1/b")),
            Resp(200, doi_payload("16487572", "10.1/c")),
        ]
        found, _ = self._run(responses)
        self.assertEqual([c["doi"] for c in found], ["10.1/b", "10.1/c"])
        self.assertTrue(all(c["doi"] for c in found))


if __name__ == "__main__":
    unittest.main()


class ResolverTests(unittest.TestCase):
    """plan_pick resolves a PDF per candidate, so elink is in the pick path too."""

    def setUp(self):
        paper_text._ncbi_last_call = 0.0

    def test_elink_is_keyed_and_retried_like_every_other_ncbi_call(self):
        import paper_resolver

        linked = {"linksets": [{"linksetdbs": [
            {"dbto": "pmc", "linkname": "pubmed_pmc", "links": ["123"]},
        ]}]}
        caller = Caller([Resp(429), Resp(200, linked)])
        with mock.patch.dict("os.environ", {"NCBI_API_KEY": "k"}), \
             mock.patch.object(paper_text.requests, "get", caller), \
             mock.patch.object(paper_text.time, "sleep", lambda s: None):
            self.assertEqual(paper_resolver.pmid_to_pmcid("16487570"), "PMC123")
        self.assertEqual(len(caller.calls), 2)
        self.assertEqual(caller.calls[0]["params"]["tool"], "sciencetldr")
        self.assertEqual(caller.calls[0]["params"]["api_key"], "k")


class OwnPmcCopyTests(unittest.TestCase):
    """A PMID resolves to its own PMC copy, never to a paper that cites it.

    The shapes are elink's JSON. On 2026-12-18 the Obes Surg paper
    PMID 23519633 is not in PMC, and elink answered only its citing
    articles, the first being PMC13622971, a Childhood Obesity paper.
    """

    def setUp(self):
        paper_text._ncbi_last_call = 0.0

    def resolve(self, payload):
        import paper_resolver

        caller = Caller([Resp(200, payload)])
        with mock.patch.object(paper_text.requests, "get", caller):
            return paper_resolver.pmid_to_pmcid("23519633"), caller

    def test_citing_articles_alone_are_not_the_paper(self):
        cited_only = {"linksets": [{"dbfrom": "pubmed", "ids": ["23519633"], "linksetdbs": [
            {"dbto": "pmc", "linkname": "pubmed_pmc_refs", "links": ["13622971", "12000001"]},
        ]}]}
        found, _ = self.resolve(cited_only)
        self.assertIsNone(found)

    def test_own_copy_wins_even_when_citations_come_first(self):
        both = {"linksets": [{"linksetdbs": [
            {"dbto": "pmc", "linkname": "pubmed_pmc_refs", "links": ["13622971"]},
            {"dbto": "pmc", "linkname": "pubmed_pmc", "links": ["2874359"]},
        ]}]}
        found, _ = self.resolve(both)
        self.assertEqual(found, "PMC2874359")

    def test_asks_elink_for_the_own_copy_link_only(self):
        _, caller = self.resolve({"linksets": []})
        self.assertEqual(caller.calls[0]["params"]["linkname"], "pubmed_pmc")

    def test_no_pmc_link_falls_through_to_unpaywall(self):
        import paper_resolver

        cited_only = {"linksets": [{"linksetdbs": [
            {"dbto": "pmc", "linkname": "pubmed_pmc_refs", "links": ["13861896"]},
        ]}]}
        caller = Caller([Resp(200, cited_only)])
        with mock.patch.object(paper_text.requests, "get", caller), \
             mock.patch.object(paper_resolver, "unpaywall_pdf", return_value=None) as unpaywall:
            url = paper_resolver.resolve_pdf(doi="10.1210/jc.2006-0382", pmid="16968804")
        self.assertIsNone(url)
        unpaywall.assert_called_once_with("10.1210/jc.2006-0382")
