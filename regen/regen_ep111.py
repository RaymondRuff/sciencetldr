"""One-off: re-synthesise episode 111, whose first take gave Theo the wrong voice.

Lives only on a throwaway branch and is never merged. It reuses the pipeline's
own steps unchanged: tts_dialogue.synthesize and to_mp3, then
publish_episode.normalize_audio, then audio_store's upload-and-verify.

The first take put Theo (voice Achird) about four semitones high for the whole
episode: his voice sat around 135 Hz where episodes 108-110 have him at
105-115 Hz, and the 80-110 Hz band that normally holds about a fifth of the
speech held six per cent. Each take is checked against that before anything
is uploaded, and a bad one is re-rolled, up to TAKES times.

The bucket lock forbids overwriting episodes/ for a year, so the new take goes
up under a new name; the episode's JSON is pointed at it separately.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import audio_store  # noqa: E402
import publish_episode  # noqa: E402
import tts_dialogue  # noqa: E402
from titles import clean_title  # noqa: E402

EPISODE = ROOT / "episodes/111-a-tumor-to-brainstem-circuit-drives-sympathetic-outflow-and.json"
SCRIPT = ROOT / "generated/issue-183-a-tumor-to-brainstem-circuit-drives-sympathetic-outflow-and.script.json"
NEW_NAME = "111-a-tumor-to-brainstem-circuit-drives-sympathetic-outflow-and-take2.mp3"
TAKES = 3

THEO_MAX_HZ = 125        # his usual centre is 105-115 Hz; the bad take's was 135
LOW_BAND_MIN = 0.12      # share of speech at 80-110 Hz: ~0.20 normally, 0.06 in the bad take
SR = 24000
FRAME, HOP, BLOCK = int(0.04 * SR), int(0.01 * SR), int(0.5 * SR)


def voices(mp3: Path) -> dict:
    """Pitch statistics of the two voices, from half-second blocks."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(mp3), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
        capture_output=True, check=True,
    ).stdout
    x = np.frombuffer(raw, dtype=np.float32)
    n = 1 + (len(x) - FRAME) // HOP
    idx = np.arange(FRAME)[None, :] + HOP * np.arange(n)[:, None]
    frames = x[idx] * np.hanning(FRAME)
    rms = np.sqrt((frames ** 2).mean(1))
    ac = np.fft.irfft(np.abs(np.fft.rfft(frames, 2 * FRAME)) ** 2)[:, :FRAME]
    ac /= np.maximum(ac[:, :1], 1e-12)
    lo, hi = SR // 350, SR // 70
    lag = lo + ac[:, lo:hi].argmax(1)
    f0 = SR / lag
    f0[(ac[np.arange(n), lag] < 0.45) | (rms <= np.percentile(rms, 40))] = np.nan
    per = BLOCK // HOP
    med = []
    for b in range(len(x) // BLOCK):
        v = f0[b * per:(b + 1) * per]
        v = v[~np.isnan(v)]
        if len(v) >= 10:
            med.append(np.median(v))
    med = np.array(med)
    logm = np.log(med)
    c = np.array([logm.min(), logm.max()])
    for _ in range(50):
        a = np.abs(logm[:, None] - c[None, :]).argmin(1)
        c = np.array([logm[a == k].mean() for k in (0, 1)])
    theo, nadia = (float(v) for v in np.exp(np.sort(c)))
    low = float(((med >= 80) & (med < 110)).mean())
    return {"theo_hz": round(theo), "nadia_hz": round(nadia), "low_band_share": round(low, 3)}


def main() -> None:
    episode = json.loads(EPISODE.read_text(encoding="utf-8"))
    turns = json.loads(SCRIPT.read_text(encoding="utf-8"))["turns"]
    metadata = dict(episode["source_metadata"])
    metadata["title"] = clean_title(metadata.get("title"))
    doi = metadata.get("doi") or ""

    store = audio_store.from_channel()
    if store.remote(NEW_NAME):
        sys.exit(f"[regen] {NEW_NAME} is already in the bucket; nothing to do")

    tmp = Path(os.environ.get("RUNNER_TEMP", "/tmp"))
    final = tmp / NEW_NAME
    takes = []
    for take in range(1, TAKES + 1):
        print(f"[regen] take {take} of {TAKES}")
        wav = tmp / f"take{take}.wav"
        raw = tmp / f"take{take}-raw.mp3"
        tts_dialogue.synthesize(turns, wav)
        tts_dialogue.to_mp3(wav, raw, doi=doi, title=metadata["title"], issue=episode["source_issue"])
        publish_episode.normalize_audio(raw, final, metadata, episode["episode_number"])
        stats = voices(final)
        ok = stats["theo_hz"] <= THEO_MAX_HZ and stats["low_band_share"] >= LOW_BAND_MIN
        takes.append({"take": take, **stats, "ok": ok})
        print(f"[regen] take {take}: Theo {stats['theo_hz']} Hz, Nadia {stats['nadia_hz']} Hz, "
              f"80-110 Hz share {stats['low_band_share']:.0%} -> {'good' if ok else 'wrong voice'}")
        if ok:
            break
    else:
        Path("regen/result.json").write_text(json.dumps({"takes": takes}, indent=2) + "\n")
        sys.exit("[regen] no take had Theo's usual voice; nothing uploaded")

    url = store.publish(final)
    seconds = float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(final)],
        capture_output=True, check=True, text=True,
    ).stdout.strip())
    result = {
        "enclosure_filename": NEW_NAME,
        "enclosure_length_bytes": final.stat().st_size,
        "duration_seconds": round(seconds),
        "url": url,
        "takes": takes,
    }
    Path("regen/result.json").write_text(json.dumps(result, indent=2) + "\n")
    (ROOT / "regen" / NEW_NAME).write_bytes(final.read_bytes())
    print(f"[regen] uploaded and verified: {url}")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
