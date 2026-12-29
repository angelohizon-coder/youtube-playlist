"""Compare playlist entries with a filename inventory without reading media."""

from collections import Counter, defaultdict
from difflib import SequenceMatcher
import re
import unicodedata


_EXTENSION = re.compile(
    r"\.(?:mp[234a]|m4[av]|flac|wav|aac|ogg|oga|opus|aiff?|alac|ape|wma|webm|mk[av]|mov|avi|wmv)$",
    re.I,
)
_TRACK_NO = re.compile(r"^\s*(?:\d{1,3}\s*[-.)]\s+|0\d\s+)")
_SEPARATOR = re.compile(r"\s+[-/]\s+|[|–—「『]")
_NOISE = re.compile(
    r"(?:^|[\s(\[【-])(?:official\s*(?:music\s*)?(?:audio|video|mv|lyrics?(?:\s*video)?)"
    r"|lyrics?(?:\s*video)?|music\s*video|mv|hd|4k|1080p|720p|公式mv)[)\]】\s]*$"
)
_EDITION = re.compile(
    r"[\s(\[【-]+(?:feat\b|live\b|cover\b|acoustic\b|instrumental\b|karaoke\b|remaster"
    r"|remix\b|radio edit\b|sped up\b|slowed\b|unplugged\b|nightcore\b|tv size\b|ライブ)"
    r"|\s*[(\[【][^)\]】]*(?:version|remix|edit)[)\]】]"
)
# IDs are case-sensitive. Look for the standalone ID, including yt-dlp's -ID suffix.
_ID = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])")
_BRACKETED_ID = re.compile(r"\s*[\[(][A-Za-z0-9_-]{11}[\])]\s*$")
_REVIEW_LIMIT = 5


def _clean(text):
    value = unicodedata.normalize("NFKC", text).casefold().replace("_", " ").strip()
    value = _TRACK_NO.sub("", value)
    value = re.sub(r"\b(?:ft|featuring)\b", "feat", value)
    # Strip display labels in layers, keeping the actual title and any edition.
    while stripped := _NOISE.sub("", value).strip():
        if stripped == value:
            break
        value = stripped
    return value


def _key(text):
    return "".join(char for char in text if char.isalnum())


def _split(label):
    parts = _SEPARATOR.split(label, maxsplit=1)
    if len(parts) == 1 and label.count("-") + label.count("/") == 1:
        parts = re.split("[-/]", label)
    if len(parts) == 2 and all(_key(part) for part in parts) and not _EDITION.match(" " + parts[1]):
        return parts
    return [label]


def _hints(labels):
    """An edition or featured artist may be absent. Use that only for review."""
    hints = set()
    for label in labels:
        for value in (label, _EDITION.split(label, maxsplit=1)[0]):
            key = _key(value)
            if key:
                hints.add(key)
                if not key.isascii():
                    hints.add(_key(unicodedata.normalize("NFKD", key)))
    return sorted(hints)


def _trigrams(value):
    return {value[i:i + 3] for i in range(len(value) - 2)}


class _Library:
    def __init__(self, files, video_ids):
        self.files = []
        self.pairs = []
        self.by_id = defaultdict(list)
        self.full = defaultdict(list)
        self.partial = defaultdict(list)
        self.grams = defaultdict(list)
        self.hints = []
        seen = set()
        for file in files:
            identity = file.get("id") or (file.get("path"), file["name"])
            if identity in seen:
                continue
            seen.add(identity)
            index = len(self.files)
            self.files.append(file)
            stem = _EXTENSION.sub("", file["name"])
            for video_id in video_ids.intersection(_ID.findall(stem)):
                self.by_id[video_id].append(index)
            label = _clean(stem)
            self.full[_key(label)].append(index)
            parts = _split(label)
            self.pairs.append(sorted(map(_key, parts)) if len(parts) == 2 else None)
            # A different video ID or a bare number may be significant.
            # Ignore them only when looking for possible matches.
            plain = re.sub(r"^\d{2}\s+", "", _BRACKETED_ID.sub("", stem))
            labels = [label, *parts]
            if plain != stem:
                plain = _clean(plain)
                labels.extend([plain, *_split(plain)])
            hints = _hints(labels)
            self.hints.append(hints)
            grams = set()
            for hint in hints:
                self.partial[hint].append(index)
                grams.update(_trigrams(hint))
            for gram in grams:
                self.grams[gram].append(index)

    def similar(self, titles):
        # Compare only a bounded shortlist, never the entire library per track.
        scores = {}
        for title in titles:
            if len(title) < 5:
                continue
            postings = [self.grams[g] for g in sorted(_trigrams(title))
                        if g in self.grams and len(self.grams[g]) <= 256]
            overlap = Counter()
            for posting in sorted(postings, key=len)[:12]:
                overlap.update(posting)
            for index, _ in overlap.most_common(20):
                for candidate in self.hints[index]:
                    if abs(len(title) - len(candidate)) > len(title) * 0.25:
                        continue
                    if re.findall(r"\d+", title) != re.findall(r"\d+", candidate):
                        continue
                    score = SequenceMatcher(None, title, candidate).ratio()
                    if score >= 0.84:
                        scores[index] = max(scores.get(index, 0), score)
        return sorted(scores, key=lambda i: (-scores[i], i))[:_REVIEW_LIMIT]

    def match(self, track):
        def result(status, reason, indices=()):
            return {"status": status, "reason": reason,
                    "candidates": [self.files[i] for i in indices]}

        def matched(indices, reason):
            if len(indices) > 1:
                return result("duplicate", f"{len(indices)} matching files. {reason}", indices)
            return result("found", reason, indices)

        label = _clean(track.get("title") or "")
        full = _key(label)
        if track.get("unavailable") or full in {"privatevideo", "deletedvideo", "unavailablevideo"}:
            return result("unavailable", "The playlist item is unavailable.")
        if ids := self.by_id.get(track.get("videoId")):
            return matched(ids, "The filename contains the YouTube video ID.")
        if not full:
            return result("unavailable", "There is no usable title for comparison.")

        artist = _clean(track.get("artist") or "")
        channel = re.sub(r"(?:\s*-\s*topic|vevo)$", "", _clean(track.get("channel") or ""))
        who = artist or channel
        parts = _split(label)
        titles = [label]
        exact = set()
        pair = None
        if len(parts) == 2 and (not artist or _key(artist) in map(_key, parts)):
            left, right = parts
            exact.update((full, _key(right) + _key(left)))
            pair = sorted(map(_key, parts))
            titles = [left if _key(who) == _key(right) else right]
        elif _key(who):
            exact.update((_key(who) + full, full + _key(who)))
            pair = sorted((_key(who), full))
            if label.startswith(who + " ") or label.endswith(" " + who):
                exact.add(full)
                pair = None
        else:
            exact.add(full)

        # Joined names can collide ("AB - C" and "A - BC"). Respect both
        # boundaries when the artist and title are separated on each side.
        names = sorted({i for key in exact for i in self.full.get(key, ())})
        hits = [i for i in names if not pair or not self.pairs[i] or pair == self.pairs[i]]
        if hits:
            return matched(hits, "The name matches after formatting cleanup.")

        # Never promote weak evidence (another artist, alternate edition,
        # missing artist or spelling difference) to a confirmed match.
        hints = _hints(titles)
        possible = set(names[:_REVIEW_LIMIT])
        possible.update(self.full.get(full, ())[:_REVIEW_LIMIT])
        for key in hints:
            possible.update(self.partial.get(key, ())[:_REVIEW_LIMIT])
        if possible:
            return result("review", "Check the artist and recording version.",
                          sorted(possible)[:_REVIEW_LIMIT])
        if similar := self.similar(hints):
            return result("review", "The title has a similar spelling.", similar)
        return result("missing", "No matching filename in the scanned folders.")


def match_tracks(tracks, files):
    """Return one comparison per playlist item, preserving order and repetitions."""
    tracks = list(tracks)
    library = _Library(files, {t["videoId"] for t in tracks if t.get("videoId")})
    return [library.match(track) for track in tracks]
