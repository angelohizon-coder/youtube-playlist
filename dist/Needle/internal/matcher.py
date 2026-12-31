"""Compare playlist entries with a filename inventory without reading media."""

from collections import Counter, defaultdict
from difflib import SequenceMatcher
import re

import keywords
import youtube_search
from media import EXTENSIONS


_TRACK_NO = re.compile(r"^\s*(?:(?:disc \d{1,4}|\d{1,4}-\d{2,4}|\d{1,3})\s*[-.)]\s+|0\d\s+)")
_SEPARATOR = re.compile(r"\s+[-/]\s+|[|–—「『《〈]")
# IDs are case-sensitive. Look for the standalone ID, including yt-dlp's -ID suffix.
_ID = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])")
_BRACKETED_ID = re.compile(r"\s*[\[(][A-Za-z0-9_-]{11}[\])]\s*$")
_REVIEW_LIMIT = 5


def _clean(text):
    value = keywords.clean_label(text).casefold()
    value = _TRACK_NO.sub("", value)
    return re.sub(r"\b(?:ft|featuring)\b", "feat", value)


def _key(text):
    return "".join(char for char in text if char.isalnum())


def _split(label):
    parts = _SEPARATOR.split(label, maxsplit=1)
    if len(parts) == 1 and label.count("-") + label.count("/") == 1:
        parts = re.split("[-/]", label)
    if len(parts) == 2 and all(_key(part) for part in parts) and not keywords.is_edition(parts[1]):
        return parts
    return [label]


def _word_keys(labels):
    hints = set()
    for label in set(labels):
        for spelling in {label, keywords.romanize(label)}:
            words = keywords.normalize(spelling).split()
            if words:
                hints.add("".join(words))
                if len(words) > 1:
                    hints.add(" ".join(sorted(words)))
    return sorted(hints)


def _hints(labels):
    """These keys are intentionally weaker than exact filename evidence."""
    forms = set(labels)
    for label in set(labels):
        base, _ = keywords.split_edition(label)
        forms.update((base, *keywords.alternate_titles(base)))
    return _word_keys(forms)


def _trigrams(value):
    return {value[i:i + 3] for i in range(len(value) - 2)}


class _Library:
    def __init__(self, files, video_ids, exact_only=False):
        self.exact_only = exact_only
        self.files = []
        self.pairs = []
        self.by_id = defaultdict(list)
        self.tag_ids = {}
        self.tag_names = {}
        self.by_tags = defaultdict(list)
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
            name = file["name"]
            stem = name.rsplit(".", 1)[0] if name.lower().endswith(EXTENSIONS) else name
            ids = video_ids.intersection(_ID.findall(stem))
            tags = file.get("tags") or {}
            tag_id = youtube_search.video_id(tags.get("purl")) or tags.get("videoId")
            if isinstance(tag_id, str) and _ID.fullmatch(tag_id):
                self.tag_ids[index] = tag_id
                if tag_id in video_ids:
                    ids.add(tag_id)
            for video_id in ids:
                self.by_id[video_id].append(index)
            tagged_title = _clean(tags["title"]) if isinstance(tags.get("title"), str) else ""
            tagged_artist = _clean(tags["artist"]) if isinstance(tags.get("artist"), str) else ""
            if tagged_title or tagged_artist:
                key = (_key(tagged_artist), _key(tagged_title))
                self.tag_names[index] = key
                if all(key):
                    self.by_tags[key].append(index)
            label = _clean(stem)
            self.full[_key(label)].append(index)
            parts = _split(label)
            self.pairs.append(sorted(map(_key, parts)) if len(parts) == 2 else None)
            if self.exact_only:
                continue
            # A different video ID or a bare number may be significant.
            # Ignore them only when looking for possible matches.
            plain = re.sub(r"^\d{2}\s+", "", _BRACKETED_ID.sub("", stem))
            labels = [label, *parts]
            if tagged_title:
                labels.extend([tagged_title, tagged_artist + " " + tagged_title])
            if plain != stem:
                plain = _clean(plain)
                labels.extend([plain, *_split(plain)])
            if any(c in label for c in "【「『《〈") or label.startswith(("[", "(")):
                labels.append(keywords.describe({"title": label})["title"])
            hints = _hints(labels)
            compact = [hint for hint in hints if " " not in hint]
            self.hints.append(compact)
            grams = set()
            for hint in hints:
                if len(self.partial[hint]) < _REVIEW_LIMIT:
                    self.partial[hint].append(index)
            for hint in compact:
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
            valid = []
            for i in indices:
                if keywords.duration_match(track, self.files[i]) is False:
                    continue
                if track.get("videoId") and i in self.tag_ids and self.tag_ids[i] != track["videoId"]:
                    continue
                if i in self.tag_names and any(
                        a and b and a != b for a, b in zip(self.tag_names[i], target_tags)):
                    continue
                valid.append(i)
            if not valid:
                if self.exact_only:
                    return result("missing", "No exact local match.")
                return result("review", "Check the recording length, tags or video ID.", indices[:_REVIEW_LIMIT])
            indices = valid
            if len(indices) > 1:
                return result("duplicate", f"{len(indices)} matching files. {reason}", indices)
            return result("found", reason, indices)

        label = _clean(track.get("title") or "")
        full = _key(label)
        if track.get("unavailable") or full in {"privatevideo", "deletedvideo", "unavailablevideo"}:
            return result("unavailable", "The playlist item is unavailable.")
        song = keywords.describe(track) if self.tag_names else None
        target_tags = (_key(_clean(song["artist"])), _key(_clean(song["title"]))) if song else None
        if ids := self.by_id.get(track.get("videoId")):
            return matched(ids, "The filename or tags contain the YouTube video ID.")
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
        if tagged := self.by_tags.get(target_tags):
            return matched(sorted(set(hits).union(tagged)), "Artist and title match in the tags or filename.")
        if hits:
            return matched(hits, "The name matches after formatting cleanup.")
        if self.exact_only:
            return result("missing", "No exact local match.")

        # Never promote weak evidence (another artist, alternate edition,
        # missing artist or spelling difference) to a confirmed match.
        song = song or keywords.describe(track)
        titles.extend([_clean(song["title"]), *map(_clean, track.get("titleAliases", ())[:3])])
        hints = _hints(titles)
        possible = {i: 0 for i in names[:_REVIEW_LIMIT]}
        possible.update({i: 0 for i in self.full.get(full, ())[:_REVIEW_LIMIT]})
        for key in hints:
            for index in self.partial.get(key, ()):
                possible[index] = 1
        # Query artist + title separately so an alias can still win over many
        # unrelated files with a common title. Each posting list is bounded.
        artists = {song["artist"], *keywords.alternate_titles(song["artist"]), *track.get("artistAliases", ())[:8]}
        pairs = [f"{_clean(name)} {title}" for name in artists if name
                 for title in titles if title]
        for key in _word_keys(pairs):
            for index in self.partial.get(key, ()):
                possible[index] = 2
        if possible:
            def order(i):
                duration = keywords.duration_match(track, self.files[i])
                return (-possible[i], 1 if duration is False else -1 if duration else 0, i)
            return result("review", "Check the artist and recording version.",
                          sorted(possible, key=order)[:_REVIEW_LIMIT])
        if similar := self.similar([hint for hint in hints if " " not in hint]):
            return result("review", "The title has a similar spelling.", similar)
        return result("missing", "No matching filename in the scanned folders.")


def match_tracks(tracks, files, *, exact_only=False):
    """Return one comparison per playlist item, preserving order and repetitions."""
    tracks = list(tracks)
    library = _Library(files, {t["videoId"] for t in tracks if t.get("videoId")}, exact_only)
    return [library.match(track) for track in tracks]
