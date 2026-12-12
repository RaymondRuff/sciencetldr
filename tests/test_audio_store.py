"""Episode audio moves to R2; a feed entry never points at audio that is not there.

On 2026-12-11 episode 109 was published to main and never reached a listener:
the site had grown to 1.4 GB, 1,359 MB of it mp3s, and GitHub Pages will not
deploy more than 1 GB. The audio moved to R2. These tests hold the rules that
move depends on: nothing happens until channel.json names the bucket; once it
does, an episode is uploaded and fetched back before its feed entry exists;
and the migration changes nothing in the repository until every episode has
been verified.

No network: a fake bucket, and a fake public URL that serves what the bucket
holds. Run: uv run python -m unittest discover tests
"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import audio_store  # noqa: E402
import feed_builder  # noqa: E402
import migrate_audio  # noqa: E402
import publish_episode as pe  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
PAGES = "https://raymondruff.github.io/sciencetldr/"
R2 = "https://audio.example.org/"
CREDS = {"R2_ACCOUNT_ID": "acct", "R2_ACCESS_KEY_ID": "key", "R2_SECRET_ACCESS_KEY": "secret"}


class NotFound(Exception):
    response = {"Error": {"Code": "404"}}


class FakeBucket:
    def __init__(self):
        self.objects: dict[str, tuple[bytes, str, str]] = {}
        self.puts: list[str] = []

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise NotFound()
        body, ctype, _ = self.objects[Key]
        return {"ContentLength": len(body), "ContentType": ctype}

    def put_object(self, Bucket, Key, Body, ContentType, CacheControl):
        self.objects[Key] = (Body.read(), ContentType, CacheControl)
        self.puts.append(Key)


class Resp:
    def __init__(self, status, headers=None):
        self.status_code = status
        self.headers = headers or {}
        self.closed = False

    def close(self):
        self.closed = True


class FakePublic:
    """The bucket as a listener's app sees it, with faults to order."""

    def __init__(self, bucket: FakeBucket, base: str = R2):
        self.bucket, self.base = bucket, base
        self.calls: list[tuple[str, dict]] = []
        self.responses: list[Resp] = []
        self.script: dict[str, list] = {}  # key -> responses to give before the truth

    def __call__(self, url, headers=None, timeout=None, stream=None):
        self.calls.append((url, headers or {}))
        resp = self._answer(url[len(self.base):])
        self.responses.append(resp)
        return resp

    def _answer(self, key):
        if self.script.get(key):
            item = self.script[key].pop(0)
            if isinstance(item, Exception):
                raise item
            return Resp(item.status_code, dict(item.headers))
        if key not in self.bucket.objects:
            return Resp(404)
        body, ctype, _ = self.bucket.objects[key]
        return Resp(206, {"Content-Type": ctype, "Content-Range": f"bytes 0-0/{len(body)}"})


def make_store(bucket=None, base=R2):
    bucket = bucket or FakeBucket()
    store = audio_store.AudioStore(bucket="sciencetldr-audio", public_base_url=base, client=bucket)
    public = FakePublic(bucket, base)
    return store, bucket, public


def wire(store, public, sleeps=None):
    """Route verify_public through the fake public URL, recording any backoff."""
    real = audio_store.AudioStore.verify_public

    def verify(self, filename, expected_bytes, **kw):
        kw.setdefault("get", public)
        kw.setdefault("sleep", (sleeps.append if sleeps is not None else (lambda s: None)))
        return real(self, filename, expected_bytes, **kw)

    return mock.patch.object(audio_store.AudioStore, "verify_public", verify)


class ConfigTests(unittest.TestCase):
    def test_without_audio_base_url_the_audio_stays_in_the_repository(self):
        factory = mock.Mock(side_effect=AssertionError("no client without a bucket"))
        self.assertIsNone(audio_store.from_channel({"base_url": PAGES}, env=CREDS, client_factory=factory))

    def test_a_named_store_without_credentials_refuses_to_publish(self):
        with self.assertRaises(audio_store.AudioStoreError) as caught:
            audio_store.from_channel(
                {"audio_base_url": R2, "audio_bucket": "b"}, env={}, client_factory=mock.Mock()
            )
        self.assertIn("Refusing to publish", str(caught.exception))
        self.assertIn("R2_SECRET_ACCESS_KEY", str(caught.exception))

    def test_a_named_store_without_a_bucket_refuses_to_publish(self):
        with self.assertRaises(audio_store.AudioStoreError):
            audio_store.from_channel({"audio_base_url": R2}, env=CREDS, client_factory=mock.Mock())

    def test_plain_http_is_refused(self):
        with self.assertRaises(audio_store.AudioStoreError):
            audio_store.connect("b", "http://audio.example.org/", env=CREDS, client_factory=mock.Mock())

    def test_the_base_url_gains_its_slash_and_the_credentials_arrive_in_order(self):
        factory = mock.Mock(return_value="client")
        store = audio_store.connect("b", "https://audio.example.org", env=CREDS, client_factory=factory)
        factory.assert_called_once_with("acct", "key", "secret")
        self.assertEqual(store.public_url("001-x.mp3"), "https://audio.example.org/episodes/001-x.mp3")

    def test_a_real_client_is_never_built_under_a_test_runner(self):
        with self.assertRaises(RuntimeError):
            audio_store.make_client("acct", "key", "secret")


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.store, self.bucket, self.public = make_store()
        self.bucket.objects["episodes/001-x.mp3"] = (b"x" * 1000, "audio/mpeg", "")
        self.sleeps: list[float] = []

    def verify(self, expected=1000):
        self.store.verify_public("001-x.mp3", expected, get=self.public, sleep=self.sleeps.append)

    def test_a_ranged_206_of_the_right_length_passes(self):
        self.verify()
        url, headers = self.public.calls[0]
        self.assertEqual(url, R2 + "episodes/001-x.mp3")
        self.assertEqual(headers, {"Range": "bytes=0-0"})
        self.assertEqual(self.sleeps, [])

    def test_a_length_the_feed_does_not_advertise_fails_with_both_numbers(self):
        with self.assertRaises(audio_store.AudioStoreError) as caught:
            self.verify(expected=999)
        self.assertIn("1,000 bytes", str(caught.exception))
        self.assertIn("999", str(caught.exception))

    def test_a_host_that_ignores_ranges_fails(self):
        # Apple Podcasts requires byte-range support.
        self.public.script["episodes/001-x.mp3"] = [Resp(200, {"Content-Type": "audio/mpeg"})] * 5
        with self.assertRaises(audio_store.AudioStoreError) as caught:
            self.verify()
        self.assertIn("206", str(caught.exception))

    def test_the_wrong_content_type_fails(self):
        self.bucket.objects["episodes/001-x.mp3"] = (b"x" * 1000, "application/octet-stream", "")
        with self.assertRaises(audio_store.AudioStoreError) as caught:
            self.verify()
        self.assertIn("application/octet-stream", str(caught.exception))

    def test_a_url_that_comes_good_is_retried_with_backoff(self):
        self.public.script["episodes/001-x.mp3"] = [Resp(404), audio_store.requests.ConnectionError("reset")]
        self.verify()
        self.assertEqual(self.sleeps, [2.0, 4.0])

    def test_it_gives_up_after_five_tries_and_says_where(self):
        with self.assertRaises(audio_store.AudioStoreError) as caught:
            self.store.verify_public("missing.mp3", 10, get=self.public, sleep=self.sleeps.append)
        self.assertEqual(self.sleeps, [2.0, 4.0, 8.0, 16.0])
        self.assertIn(R2 + "episodes/missing.mp3", str(caught.exception))
        self.assertIn("HTTP 404", str(caught.exception))

    def test_every_response_is_closed_failures_included(self):
        # stream=True leaves the connection open until closed; a host that
        # ignored the range would otherwise hold a whole mp3 per retry.
        self.public.script["episodes/001-x.mp3"] = [Resp(404), Resp(200, {"Content-Type": "audio/mpeg"})]
        self.verify()
        self.assertEqual(len(self.public.responses), 3)
        self.assertTrue(all(r.closed for r in self.public.responses))


class UploadTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.mp3 = Path(self._tmp.name) / "007-x.mp3"
        self.mp3.write_bytes(b"ID3" + b"\0" * 997)
        self.store, self.bucket, self.public = make_store()

    def test_an_upload_is_typed_cached_and_kept_at_its_pages_path(self):
        self.store.upload(self.mp3)
        body, ctype, cache = self.bucket.objects["episodes/007-x.mp3"]
        self.assertEqual(len(body), 1000)
        self.assertEqual(ctype, "audio/mpeg")
        self.assertIn("immutable", cache)

    def test_publish_uploads_then_proves_it_and_returns_the_url(self):
        with wire(self.store, self.public):
            url = self.store.publish(self.mp3)
        self.assertEqual(url, R2 + "episodes/007-x.mp3")
        self.assertEqual(self.bucket.puts, ["episodes/007-x.mp3"])
        self.assertEqual(len(self.public.calls), 1)

    def test_ensure_skips_an_object_already_there_but_still_checks_it(self):
        self.store.upload(self.mp3)
        with wire(self.store, self.public):
            self.assertEqual(self.store.ensure(self.mp3), "present")
        self.assertEqual(self.bucket.puts, ["episodes/007-x.mp3"])
        self.assertEqual(len(self.public.calls), 1)

    def test_ensure_replaces_a_partial_or_mistyped_object(self):
        self.bucket.objects["episodes/007-x.mp3"] = (b"short", "audio/mpeg", "")
        with wire(self.store, self.public):
            self.assertEqual(self.store.ensure(self.mp3), "uploaded")
        self.bucket.objects["episodes/007-x.mp3"] = (self.mp3.read_bytes(), "binary/octet-stream", "")
        with wire(self.store, self.public):
            self.assertEqual(self.store.ensure(self.mp3), "uploaded")
        self.assertEqual(self.bucket.objects["episodes/007-x.mp3"][1], "audio/mpeg")


class FeedTests(unittest.TestCase):
    EP = {
        "guid": "g", "title": "Episode 1: X", "description": "notes", "pub_date": "Fri, 11 Dec 2026 11:20:02 +0000",
        "duration_seconds": 502, "episode_number": 1, "episode_type": "full", "explicit": "false",
        "enclosure_filename": "001-x.mp3", "enclosure_length_bytes": 1000,
    }

    def channel(self, **extra):
        real = json.loads((REPO / "channel.json").read_text(encoding="utf-8"))
        real.pop("audio_base_url", None)
        real.pop("audio_bucket", None)
        return real | extra

    def test_until_channel_json_names_a_bucket_the_audio_is_on_pages(self):
        self.assertEqual(feed_builder.enclosure_url(self.channel(), "001-x.mp3"), PAGES + "episodes/001-x.mp3")

    def test_once_it_does_the_audio_is_there(self):
        channel = self.channel(audio_base_url="https://audio.example.org")
        self.assertEqual(feed_builder.enclosure_url(channel, "001-x.mp3"), R2 + "episodes/001-x.mp3")

    def test_only_the_enclosure_moves_the_feed_and_cover_stay_on_pages(self):
        xml = feed_builder.build_feed(self.channel(audio_base_url=R2), [self.EP], PAGES).decode()
        self.assertIn(f'url="{R2}episodes/001-x.mp3"', xml)
        self.assertIn(f'href="{PAGES}feed.xml"', xml)
        self.assertIn(f"{PAGES}cover.jpg", xml)
        self.assertIn(f"{PAGES}#episode-001", xml)


class PublishOneTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.episodes = root / "episodes"
        self.src = root / "inbox" / "issue-174-x.mp3"
        self.src.parent.mkdir()
        self.src.write_bytes(b"raw")
        for name, value in {
            "EPISODES_DIR": self.episodes,
            "normalize_audio": lambda src, dest, meta, n: dest.write_bytes(b"ID3" + b"\0" * 997),
            "mp3_duration_seconds": lambda p: 502,
            "transcribe_audio": lambda p: None,
            "show_notes_for": lambda src, meta, transcript: "notes",
        }.items():
            patcher = mock.patch.object(pe, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_with_a_store_the_mp3_goes_to_r2_and_not_into_the_repository(self):
        store = mock.Mock()
        store.publish.side_effect = lambda path: (self.assertEqual(path.stat().st_size, 1000), R2 + "x")[1]
        meta = pe.publish_one(self.src, {"title": "X"}, None, store=store)
        store.publish.assert_called_once()
        self.assertEqual(list(self.episodes.glob("*.mp3")), [])
        self.assertEqual(meta["enclosure_length_bytes"], 1000)
        self.assertEqual(len(list(self.episodes.glob("*.json"))), 1)
        self.assertFalse(self.src.exists())

    def test_an_upload_that_fails_leaves_no_feed_entry_and_keeps_the_inbox_file(self):
        store = mock.Mock()
        store.publish.side_effect = audio_store.AudioStoreError("HTTP 403")
        with self.assertRaises(audio_store.AudioStoreError):
            pe.publish_one(self.src, {"title": "X"}, None, store=store)
        self.assertEqual(list(self.episodes.glob("*.json")), [])
        self.assertTrue(self.src.exists())

    def test_without_a_store_the_mp3_is_kept_as_it_always_was(self):
        pe.publish_one(self.src, {"title": "X"}, None, store=None)
        self.assertEqual(len(list(self.episodes.glob("*.mp3"))), 1)

    def test_left_out_the_store_comes_from_channel_json(self):
        store = mock.Mock()
        store.publish.return_value = R2 + "x"
        with mock.patch.object(audio_store, "from_channel", return_value=store) as from_channel:
            pe.publish_one(self.src, {"title": "X"}, None)
        from_channel.assert_called_once()
        store.publish.assert_called_once()


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.episodes = self.root / "episodes"
        self.episodes.mkdir()
        self.channel_text = (REPO / "channel.json").read_text(encoding="utf-8")
        channel = json.loads(self.channel_text)
        if "audio_base_url" in channel:  # the repository may already be cut over
            channel.pop("audio_base_url"), channel.pop("audio_bucket", None)
            self.channel_text = json.dumps(channel, indent=2, ensure_ascii=False)
        (self.root / "channel.json").write_text(self.channel_text, encoding="utf-8")
        (self.root / ".gitignore").write_text("__pycache__/\n*.tmp", encoding="utf-8")
        for n in (1, 2, 3):
            name = f"{n:03d}-ep.mp3"
            (self.episodes / name).write_bytes(bytes([n]) * (100 * n))
            (self.episodes / f"{n:03d}-ep.json").write_text(json.dumps(FeedTests.EP | {
                "guid": f"g{n}", "episode_number": n, "enclosure_filename": name,
                "enclosure_length_bytes": 100 * n,
            }))
        self.store, self.bucket, self.public = make_store()
        self.logged: list[str] = []
        patcher = wire(self.store, self.public)
        patcher.start()
        self.addCleanup(patcher.stop)

    def migrate(self):
        return migrate_audio.migrate(self.store, self.episodes, log=self.logged.append)

    def test_every_episode_is_uploaded_and_verified_and_nothing_else_changes(self):
        self.assertEqual(self.migrate(), {"uploaded": 3, "present": 0, "already moved": 0})
        self.assertEqual(len(self.bucket.objects), 3)
        self.assertEqual(len(list(self.episodes.glob("*.mp3"))), 3)
        self.assertEqual((self.root / "channel.json").read_text(encoding="utf-8"), self.channel_text)

    def test_a_second_run_uploads_nothing(self):
        self.migrate()
        self.assertEqual(self.migrate(), {"uploaded": 0, "present": 3, "already moved": 0})
        self.assertEqual(len(self.bucket.puts), 3)

    def test_one_bad_episode_stops_the_run(self):
        self.public.script["episodes/002-ep.mp3"] = [Resp(403)] * 5
        with self.assertRaises(audio_store.AudioStoreError):
            self.migrate()
        self.assertNotIn("episodes/003-ep.mp3", self.bucket.objects)

    def test_a_file_that_disagrees_with_its_feed_entry_stops_the_run(self):
        (self.episodes / "002-ep.mp3").write_bytes(b"truncated")
        with self.assertRaises(audio_store.AudioStoreError) as caught:
            self.migrate()
        self.assertIn("002-ep.mp3", str(caught.exception))

    def test_cutover_points_every_enclosure_at_the_bucket_and_takes_out_the_mp3s(self):
        self.migrate()
        removed = migrate_audio.cutover(self.store, root=self.root, log=self.logged.append)
        self.assertEqual(removed, 3)
        self.assertEqual(list(self.episodes.glob("*.mp3")), [])
        self.assertEqual(len(list(self.episodes.glob("*.json"))), 3)
        channel = json.loads((self.root / "channel.json").read_text(encoding="utf-8"))
        self.assertEqual((channel["audio_base_url"], channel["audio_bucket"]), (R2, "sciencetldr-audio"))
        feed = (self.root / "feed.xml").read_text(encoding="utf-8")
        self.assertEqual(feed.count(f'url="{R2}episodes/'), 3)
        self.assertNotIn(f'url="{PAGES}episodes/', feed)
        self.assertIn("episodes/*.mp3", (self.root / ".gitignore").read_text().splitlines())

    def test_cutover_changes_only_the_two_keys_in_channel_json(self):
        self.migrate()
        migrate_audio.cutover(self.store, root=self.root, log=self.logged.append)
        after = json.loads((self.root / "channel.json").read_text(encoding="utf-8"))
        del after["audio_base_url"], after["audio_bucket"]
        self.assertEqual(json.dumps(after, indent=2, ensure_ascii=False), self.channel_text)

    def test_the_real_channel_json_survives_a_round_trip_byte_for_byte(self):
        text = (REPO / "channel.json").read_text(encoding="utf-8")
        self.assertEqual(json.dumps(json.loads(text), indent=2, ensure_ascii=False), text)

    def test_a_run_after_the_cutover_rechecks_the_bucket_and_uploads_nothing(self):
        self.migrate()
        migrate_audio.cutover(self.store, root=self.root, log=self.logged.append)
        self.assertEqual(self.migrate(), {"uploaded": 0, "present": 0, "already moved": 3})

    def test_the_gitignore_line_is_added_once(self):
        migrate_audio.ignore_mp3s(self.root / ".gitignore")
        migrate_audio.ignore_mp3s(self.root / ".gitignore")
        lines = (self.root / ".gitignore").read_text().splitlines()
        self.assertEqual(lines.count("episodes/*.mp3"), 1)
        self.assertIn("*.tmp", lines)

    def test_a_failed_verification_with_cutover_asked_for_changes_nothing(self):
        self.public.script["episodes/003-ep.mp3"] = [Resp(206, {"Content-Type": "audio/mpeg",
                                                                 "Content-Range": "bytes 0-0/1"})] * 5
        with mock.patch.object(migrate_audio, "ROOT", self.root), \
             mock.patch.object(audio_store, "connect", return_value=self.store), \
             mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            code = migrate_audio.main(["--bucket", "b", "--public-base-url", R2, "--cutover"])
        self.assertEqual(code, 1)
        self.assertIn("::error::", out.getvalue())
        self.assertEqual(len(list(self.episodes.glob("*.mp3"))), 3)
        self.assertEqual((self.root / "channel.json").read_text(encoding="utf-8"), self.channel_text)
        self.assertFalse((self.root / "feed.xml").exists())


if __name__ == "__main__":
    unittest.main()
