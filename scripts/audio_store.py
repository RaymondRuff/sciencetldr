"""Episode audio lives in Cloudflare R2, not in this repository.

GitHub Pages will not deploy a site over 1 GB. By 2026-12-11 the episode mp3s
were 1,359 MB of a 1,364 MB site, and that day episode 109 was published to
main and never reached a listener: the Pages build succeeded, then the deploy
sat at "deployment_in_progress" for ten minutes on a 1.4 GB artifact and
aborted. Everything else the site serves (feed, cover, notes) is about 6 MB,
so the audio moved and the rest stayed.

The feed and the uploader read the same two keys from channel.json:

  audio_base_url  the public URL the bucket is served from, ending in "/"
  audio_bucket    the R2 bucket's name

so they cannot disagree about where an episode is. Without audio_base_url the
audio stays in the repository as it always did, and nothing here runs. With
it, an episode is uploaded and then fetched back from its public URL before
its feed entry is written: a feed entry whose enclosure is missing is worse
than an episode that is late.

R2 speaks the S3 API. Credentials come from the environment — R2_ACCOUNT_ID,
R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY — which the workflows fill from
repository secrets.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

import requests

ROOT = Path(__file__).resolve().parent.parent
CHANNEL_PATH = ROOT / "channel.json"

# Objects sit under the same path they had on Pages, so moving hosts changes
# only the base of each URL.
KEY_PREFIX = "episodes/"
CONTENT_TYPE = "audio/mpeg"
# An episode's filename starts with its number and is never reused, so the
# bytes behind a URL never change: a year of caching is safe.
CACHE_CONTROL = "public, max-age=31536000, immutable"
CREDENTIAL_ENV = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")

VERIFY_TRIES = 5
VERIFY_BACKOFF = 2.0
TIMEOUT = 30

_CONTENT_RANGE = re.compile(r"^bytes\s+\d+-\d+/(\d+)$")


class AudioStoreError(RuntimeError):
    """The audio could not be put where the feed is going to say it is."""


def _under_test() -> bool:
    return "unittest" in sys.modules or "pytest" in sys.modules


def _sleep(seconds: float) -> None:
    # Verification retries back off for real in Actions, never in tests.
    if not _under_test():
        time.sleep(seconds)


def normalise_base_url(url: str) -> str:
    url = (url or "").strip()
    if not url.startswith("https://"):
        raise AudioStoreError(f"the audio base URL must start with https:// (got {url!r})")
    return url if url.endswith("/") else url + "/"


def _range_problem(resp: Any, expected_bytes: int) -> str:
    """What is wrong with this answer to a one-byte range request, or ''."""
    if resp.status_code == 200:
        # Apple Podcasts requires byte-range support, and other apps seek
        # with it. A 200 means the whole file was offered instead.
        return "answered a range request with the whole file (HTTP 200, not 206)"
    if resp.status_code != 206:
        return f"HTTP {resp.status_code}"
    ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if ctype != CONTENT_TYPE:
        return f"served as {ctype or 'no content type'}, not {CONTENT_TYPE}"
    match = _CONTENT_RANGE.match((resp.headers.get("Content-Range") or "").strip())
    if not match:
        return f"no usable Content-Range ({resp.headers.get('Content-Range')!r})"
    total = int(match.group(1))
    if total != expected_bytes:
        return f"is {total:,} bytes but the feed says {expected_bytes:,}"
    return ""


@dataclass
class AudioStore:
    bucket: str
    public_base_url: str
    client: Any

    def key(self, filename: str) -> str:
        return KEY_PREFIX + filename

    def public_url(self, filename: str) -> str:
        return f"{self.public_base_url}{self.key(filename)}"

    def remote(self, filename: str) -> Optional[tuple[int, str]]:
        """(size, content type) of the object in the bucket, or None if absent."""
        try:
            head = self.client.head_object(Bucket=self.bucket, Key=self.key(filename))
        except Exception as exc:  # noqa: BLE001 — botocore's ClientError, or a fake's
            code = str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))
            if code in ("404", "NoSuchKey", "NotFound"):
                return None
            raise
        return int(head["ContentLength"]), str(head.get("ContentType") or "")

    def upload(self, path: Path) -> None:
        with path.open("rb") as body:
            self.client.put_object(
                Bucket=self.bucket,
                Key=self.key(path.name),
                Body=body,
                ContentType=CONTENT_TYPE,
                CacheControl=CACHE_CONTROL,
            )

    def verify_public(
        self,
        filename: str,
        expected_bytes: int,
        *,
        tries: int = VERIFY_TRIES,
        get: Optional[Callable[..., Any]] = None,
        sleep: Optional[Callable[[float], None]] = None,
    ) -> None:
        """Fetch the first byte the way a listener's app would, and check it.

        Passes only on a 206 whose Content-Range gives exactly the length the
        feed advertises, served as audio/mpeg. Anything else is retried with
        backoff, then raised: the caller must not write a feed entry.
        """
        url = self.public_url(filename)
        fetch = get or requests.get
        problem = ""
        for attempt in range(1, tries + 1):
            try:
                resp = fetch(url, headers={"Range": "bytes=0-0"}, timeout=TIMEOUT, stream=True)
            except requests.RequestException as exc:
                problem = f"{type(exc).__name__}: {exc}"
            else:
                try:
                    problem = _range_problem(resp, expected_bytes)
                finally:
                    resp.close()
                if not problem:
                    return
            if attempt < tries:
                (sleep or _sleep)(VERIFY_BACKOFF * 2 ** (attempt - 1))
        raise AudioStoreError(f"{url} {problem} (after {tries} tries)")

    def publish(self, path: Path) -> str:
        """Upload a new episode and prove a listener can fetch it. Returns its URL."""
        self.upload(path)
        self.verify_public(path.name, path.stat().st_size)
        return self.public_url(path.name)

    def ensure(self, path: Path) -> str:
        """Upload unless the bucket already holds this exact file, then verify.

        Returns "present" or "uploaded". Re-running a migration costs a HEAD
        per episode, not another upload.
        """
        size = path.stat().st_size
        if self.remote(path.name) == (size, CONTENT_TYPE):
            action = "present"
        else:
            self.upload(path)
            action = "uploaded"
        self.verify_public(path.name, size)
        return action


def make_client(account_id: str, key_id: str, secret: str) -> Any:
    if _under_test():
        # Same rule as PapersRepo: a forgotten stub must not reach a real bucket.
        raise RuntimeError("refusing to build a real R2 client under a test runner")
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=key_id,
        aws_secret_access_key=secret,
        region_name="auto",
        config=Config(
            # botocore 1.36 began adding CRC32 checksums to every upload by
            # default; send them only where the API demands one.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            retries={"max_attempts": 5, "mode": "standard"},
        ),
    )


def connect(
    bucket: str,
    public_base_url: str,
    *,
    env: Optional[dict] = None,
    client_factory: Callable[..., Any] = make_client,
) -> AudioStore:
    env = os.environ if env is None else env
    if not bucket:
        raise AudioStoreError("no R2 bucket named")
    base = normalise_base_url(public_base_url)
    missing = [name for name in CREDENTIAL_ENV if not env.get(name)]
    if missing:
        raise AudioStoreError(f"R2 credentials are missing from the environment: {', '.join(missing)}")
    client = client_factory(*(env[name] for name in CREDENTIAL_ENV))
    return AudioStore(bucket=bucket, public_base_url=base, client=client)


def from_channel(
    channel: Optional[dict] = None,
    *,
    env: Optional[dict] = None,
    client_factory: Callable[..., Any] = make_client,
) -> Optional[AudioStore]:
    """The store channel.json names, or None while the audio lives in the repository.

    Raises rather than returning None when channel.json names a store that
    cannot be reached: publishing on regardless would write a feed entry for
    audio that is nowhere.
    """
    if channel is None:
        channel = json.loads(CHANNEL_PATH.read_text(encoding="utf-8"))
    base = channel.get("audio_base_url")
    if not base:
        return None
    try:
        return connect(channel.get("audio_bucket", ""), base, env=env, client_factory=client_factory)
    except AudioStoreError as exc:
        raise AudioStoreError(
            f"channel.json serves audio from {base}, but {exc}. Refusing to publish: "
            f"the feed entry would point at audio that is not there."
        ) from None
