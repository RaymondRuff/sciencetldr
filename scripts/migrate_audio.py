"""Move every episode's audio out of the repository into R2, then point the feed at it.

Run by .github/workflows/migrate-audio.yml; see scripts/audio_store.py for why
the audio moved. Safe to re-run: an object already in the bucket at the right
size and type is left alone, so a run that dies halfway resumes where it
stopped, and a run after the cutover just re-checks every URL.

Two phases. The second happens only when the first has wholly worked:

1. For each episodes/*.json, put its mp3 in the bucket, then fetch it back
   from the public URL: a 206 to a byte-range request, served as audio/mpeg,
   and exactly the length the feed advertises. One failure stops the run
   before anything in the repository changes.
2. With --cutover: record the bucket and public URL in channel.json, rebuild
   feed.xml, check that every enclosure in it now points at the bucket,
   delete the mp3s from episodes/ and ignore them from now on. The workflow
   commits the result.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Callable

from lxml import etree

import audio_store
import feed_builder

ROOT = Path(__file__).resolve().parent.parent
GITIGNORE_LINE = "episodes/*.mp3"
GITIGNORE_NOTE = (
    "# Episode audio is served from R2, not Pages: Pages will not deploy a site\n"
    "# over 1 GB, and the mp3s alone outgrew it. See scripts/audio_store.py.\n"
)


def episodes(episodes_dir: Path) -> list[dict]:
    found = [json.loads(p.read_text(encoding="utf-8")) for p in episodes_dir.glob("*.json")]
    return sorted(found, key=lambda e: e["episode_number"])


def migrate(store: audio_store.AudioStore, episodes_dir: Path, *, log: Callable = print) -> dict:
    """Upload and verify every episode. Raises on the first one that fails."""
    counts = {"uploaded": 0, "present": 0, "already moved": 0}
    total_bytes = 0
    for ep in episodes(episodes_dir):
        name = ep["enclosure_filename"]
        expected = ep["enclosure_length_bytes"]
        mp3 = episodes_dir / name
        if mp3.exists():
            size = mp3.stat().st_size
            if size != expected:
                raise audio_store.AudioStoreError(
                    f"{name} is {size:,} bytes but its feed entry says {expected:,}"
                )
            action = store.ensure(mp3)
        else:
            # A re-run after the cutover: the bucket is the only copy.
            store.verify_public(name, expected)
            action = "already moved"
        counts[action] += 1
        total_bytes += expected
        log(f"[audio] {ep['episode_number']:3d}  {action:13s}  {name}")
    log(
        f"[audio] all {sum(counts.values())} episodes verified at {store.public_base_url} "
        f"({total_bytes / 1048576:,.0f} MB): "
        + ", ".join(f"{n} {k}" for k, n in counts.items() if n)
    )
    return counts


def write_channel(channel_path: Path, store: audio_store.AudioStore) -> None:
    channel = json.loads(channel_path.read_text(encoding="utf-8"))
    channel["audio_base_url"] = store.public_base_url
    channel["audio_bucket"] = store.bucket
    # Same shape as the file has always had: two-space indent, raw UTF-8,
    # no trailing newline. Only the two keys change in the diff.
    channel_path.write_text(json.dumps(channel, indent=2, ensure_ascii=False), encoding="utf-8")


def check_feed(feed_path: Path, store: audio_store.AudioStore, expected_count: int) -> None:
    tree = etree.parse(str(feed_path))
    urls = [e.get("url", "") for e in tree.iter("enclosure")]
    stray = [u for u in urls if not u.startswith(store.public_base_url)]
    if stray:
        raise audio_store.AudioStoreError(
            f"{len(stray)} enclosures still point elsewhere after the rebuild, e.g. {stray[0]}"
        )
    if len(urls) != expected_count:
        raise audio_store.AudioStoreError(
            f"the rebuilt feed has {len(urls)} enclosures for {expected_count} episodes"
        )


def ignore_mp3s(gitignore_path: Path) -> None:
    text = gitignore_path.read_text(encoding="utf-8") if gitignore_path.exists() else ""
    if GITIGNORE_LINE in text.splitlines():
        return
    if text and not text.endswith("\n"):
        text += "\n"
    gitignore_path.write_text(f"{text}{GITIGNORE_NOTE}{GITIGNORE_LINE}\n", encoding="utf-8")


def cutover(store: audio_store.AudioStore, *, root: Path | None = None, log: Callable = print) -> int:
    """Point the feed at the bucket and take the mp3s out of the repository.

    Call only after migrate() has verified every episode. Returns how many
    mp3s were removed.
    """
    root = ROOT if root is None else root
    episodes_dir = root / "episodes"
    eps = episodes(episodes_dir)
    write_channel(root / "channel.json", store)
    feed_builder.write_feed(root / "channel.json", episodes_dir, root / "feed.xml")
    check_feed(root / "feed.xml", store, len(eps))
    removed = 0
    for ep in eps:
        mp3 = episodes_dir / ep["enclosure_filename"]
        if mp3.exists():
            mp3.unlink()
            removed += 1
    ignore_mp3s(root / ".gitignore")
    log(f"[cutover] feed points at {store.public_base_url}; removed {removed} mp3s from episodes/")
    return removed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--public-base-url", required=True)
    parser.add_argument("--cutover", action="store_true")
    args = parser.parse_args(argv)
    try:
        store = audio_store.connect(args.bucket, args.public_base_url)
        migrate(store, ROOT / "episodes")
        if args.cutover:
            cutover(store, root=ROOT)
        else:
            print("[audio] verification only; run again with cutover to point the feed at R2")
    except audio_store.AudioStoreError as exc:
        print(f"::error::{exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
