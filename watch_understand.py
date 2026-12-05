"""watch_understand_pkg: help a finished watch stay understandable.

Three User switches, each inert unless exactly "1":
  ASTRA_WATCH_MEDIA_IDENTITY  generic player titles ("Media Player", "Movies & TV",
                              "Films & TV") are not a video identity. The media file
                              name is used when Windows recorded opening it (Recent
                              shortcut near the sitting); otherwise the key is empty so
                              separate clips are not merged. Old archive rows are never
                              rewritten; they are only read without the generic key.
  ASTRA_WATCH_GIST            at watch end, build one short evidence digest from the
                              saved timeline (watch_narrative.build) and keep it on the
                              event and the video entry; runs of identical-kind music
                              tag lines are shown once with a count so lyrics and looks
                              are not buried.
  ASTRA_WATCH_REMOTE          Discord/remote questions may read Watch evidence too.

This module only formats and labels saved evidence. It never decides what she
says, does, wants or feels.
"""
from __future__ import annotations

import os
import re
import time

from log import get_logger

log = get_logger("WATCH_UNDERSTAND")

GENERIC_PLAYER_KEYS = {"media player", "movies tv", "films tv", "windows media player"}
VIDEO_EXTS = (".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".m4v")
RECENT_WINDOW_S = 1800.0
_MUSIC_LINE = re.compile(r"^\s*\[music(?::[^\]]*)?\]\s*$", re.I)


def _on(name):
    return os.environ.get(name, "") == "1"


def identity_on():
    return _on("ASTRA_WATCH_MEDIA_IDENTITY")


def gist_on():
    return _on("ASTRA_WATCH_GIST")


def remote_on():
    return _on("ASTRA_WATCH_REMOTE")


def is_generic_player(key):
    return str(key or "") in GENERIC_PLAYER_KEYS


def recent_dir():
    base = os.environ.get("APPDATA") or ""
    return os.path.join(base, "Microsoft", "Windows", "Recent") if base else ""


def media_file_for(started, ended=None, folder=None, window=RECENT_WINDOW_S):
    """Name of the video file Windows recorded opening for this sitting, or ''.

    Source: the Recent shortcut Windows writes when a file is opened (e.g.
    'astra_dream_out_loud_v3_480p.mp4.lnk'). Picks the newest one opened within
    `window` seconds before the sitting started and not after it ended. If two
    different files were opened during the sitting itself, the answer is
    ambiguous and '' is returned rather than guessing.
    """
    folder = recent_dir() if folder is None else folder
    try:
        started = float(started)
        ended = float(ended if ended is not None else started)
        names = os.listdir(folder) if folder and os.path.isdir(folder) else []
    except (TypeError, ValueError, OSError):
        return ""
    hits = []
    for name in names:
        low = name.lower()
        if not low.endswith(".lnk") or not low[:-4].endswith(VIDEO_EXTS):
            continue
        try:
            mtime = os.path.getmtime(os.path.join(folder, name))
        except OSError:
            continue
        if started - window <= mtime <= ended + 5:
            hits.append((mtime, name[:-4]))
    if not hits:
        return ""
    hits.sort()
    during = {n for m, n in hits if m >= started}
    if len(during) > 1:
        log.info("[WATCH_IDENTITY] ambiguous: %d files opened during sitting" % len(during))
        return ""
    return hits[-1][1]


def file_key(file_name, video_key_fn):
    stem = os.path.splitext(str(file_name or ""))[0]
    key = video_key_fn(stem) if stem else ""
    return ("file " + key)[:240] if key else ""


def resolve_key(title_key, started, ended, video_key_fn, folder=None):
    """(key, media_file) for a generic-player sitting; ('', '') when unknown."""
    if not is_generic_player(title_key):
        return title_key, ""
    name = media_file_for(started, ended, folder=folder)
    key = file_key(name, video_key_fn)
    log.info("[WATCH_IDENTITY] generic title %r -> key=%r file=%r" % (title_key, key, name))
    return key, name


def collapse_music_lines(text):
    """Show a run of consecutive music-tag lines once, with a count."""
    out, run = [], []

    def flush():
        if not run:
            return
        if len(run) == 1:
            out.append(run[0])
        else:
            first, last = run[0].strip(), run[-1].strip()
            span = first if first == last else first + " ... " + last
            out.append("%s (x%d music-tag lines)" % (span, len(run)))
        run.clear()

    for line in str(text or "").splitlines():
        if _MUSIC_LINE.match(line):
            run.append(line)
        else:
            flush()
            out.append(line)
    flush()
    return "\n".join(out)


def collapse_heard(heard):
    """Heard samples with consecutive music-only entries merged (count kept)."""
    out = []
    for item in heard or []:
        text = str((item or {}).get("text") or "")
        if _MUSIC_LINE.match(text) and out and out[-1].get("_music"):
            out[-1]["repeats"] = out[-1].get("repeats", 1) + 1
            out[-1]["last_text"] = text[:400]
            continue
        row = dict(item or {})
        if _MUSIC_LINE.match(text):
            row["_music"] = True
        out.append(row)
    for row in out:
        row.pop("_music", None)
    return out


def gist(rows, sess, budget=2500):
    """Short digest of saved evidence for one sitting. Quotes evidence; adds no interpretation."""
    import watch_narrative
    try:
        built = watch_narrative.build(rows, "", budget=budget)
    except Exception as e:  # noqa: BLE001
        log.warn("[WATCH_GIST] build failed: " + str(e)[:160])
        return {}
    units = built.get("timeline") or []
    visual = [u for u in units if u.get("channel") == "visual" and u.get("text")]
    speech = [str(u.get("text") or "").strip() for u in units if u.get("channel") == "dialogue"]
    words = [t for t in speech if t and not _MUSIC_LINE.match(t)]
    music = [t for t in speech if _MUSIC_LINE.match(t)]
    picks = []
    if visual:
        idx = sorted({0, len(visual) // 2, len(visual) - 1})
        picks = [str(visual[i]["text"])[:220] for i in idx]
    seen, lyric = set(), []
    for t in words:
        k = t.lower()
        if k not in seen:
            seen.add(k)
            lyric.append(t[:160])
        if len(lyric) >= 5:
            break
    parts = []
    media = sess.get("media_file") or ""
    if media:
        parts.append("File opened: " + media)
    secs = sess.get("seconds")
    if secs:
        parts.append("Watched about %d s." % int(float(secs)))
    for i, p in enumerate(picks):
        parts.append(("Seen (start): ", "Seen (middle): ", "Seen (end): ")[min(i, 2) if len(picks) == 3 else (0 if i == 0 else 2)] + p)
    if lyric:
        parts.append("Words heard: " + " | ".join(lyric))
    if music:
        parts.append("Music tags: %d lines, e.g. %s" % (len(music), music[-1][:120]))
    text = "\n".join(parts)[:1400]
    out = {"text": text, "n_visual": len(visual), "n_words": len(words), "n_music_tags": len(music),
           "made_at": time.time(),
           "provenance": "Digest of saved Watch samples (looks are model descriptions of frames; "
                         "words are automatic transcription). Not a full transcript or interpretation."}
    log.info("[WATCH_GIST] session=%s chars=%d visual=%d words=%d music=%d" % (
        str(sess.get("id") or "")[:8], len(text), len(visual), len(words), len(music)))
    return out
