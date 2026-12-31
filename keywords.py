"""Offline song metadata and editable release searches. Never replace the source title."""

from functools import lru_cache
import os
import re
import unicodedata


def duration_seconds(value) -> int | None:
    """Accept known durations only. Unknown, live streams and malformed values have no duration."""
    if isinstance(value, str):
        value = value.strip()
        if re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,6})?", value):
            value = float(value)
        elif re.fullmatch(r"(?:[0-9]{1,3}:)?[0-9]{1,4}:[0-5][0-9]", value):
            parts = list(map(int, value.split(":")))
            if len(parts) == 3 and parts[1] >= 60:
                return None
            value = sum(n * 60 ** i for i, n in enumerate(reversed(parts)))
        elif match := re.fullmatch(r"PT(?:(\d{1,3})H)?(?:(\d{1,4})M)?(?:(\d{1,6}(?:\.\d{1,6})?)S)?", value):
            value = sum(float(n or 0) * scale for n, scale in zip(match.groups(), (3600, 60, 1)))
    if type(value) in (int, float) and 0.5 <= value <= 7 * 86400:
        return int(value + 0.5)
    return None


def duration_match(track, candidate):
    """Duration can flag contradictions, but never establishes identity by itself."""
    left = duration_seconds(track.get("durationSeconds"))
    right = duration_seconds(candidate.get("durationSeconds"))
    if not left or not right:
        return None
    return abs(left - right) <= max(5, min(15, min(left, right) * 0.04))


def normalize(text: str) -> str:
    """Comparable words, keeping Japanese voicing and folding Latin accents."""
    value = unicodedata.normalize("NFKD", text.casefold())
    value = unicodedata.normalize("NFC", re.sub(r"[\u0300-\u036f]", "", value))
    return re.sub(r"[\W_]+", " ", value).strip()


_KANA = dict(zip(
    "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわゐゑをん"
    "がぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽゔぁぃぅぇぉゃゅょゎ",
    ("a i u e o ka ki ku ke ko sa shi su se so ta chi tsu te to na ni nu ne no "
     "ha hi fu he ho ma mi mu me mo ya yu yo ra ri ru re ro wa wi we wo n "
     "ga gi gu ge go za ji zu ze zo da ji zu de do ba bi bu be bo pa pi pu pe po "
     "vu a i u e o ya yu yo wa").split(), strict=True))
_PAIRS = {kana + small: stem + vowel
          for kana, stem in zip("きぎしじちぢにひびぴみり", "ky gy sh j ch j ny hy by py my ry".split())
          for small, vowel in zip("ゃゅょ", "auo")}
_PAIRS.update({"ふぁ": "fa", "ふぃ": "fi", "ふぇ": "fe", "ふぉ": "fo", "てぃ": "ti",
               "でぃ": "di", "とぅ": "tu", "どぅ": "du", "うぃ": "wi", "うぇ": "we",
               "うぉ": "wo", "しぇ": "she", "ちぇ": "che", "じぇ": "je", "ゔぁ": "va",
               "ゔぃ": "vi", "ゔぇ": "ve", "ゔぉ": "vo", "てゅ": "tyu", "でゅ": "dyu"})

# Hangul syllables encode the initial, vowel and final consonant in order.
# These are phonetic search hints, not canonical spellings of people's names.
_INITIAL = "g kk n d tt r m b pp s ss - j jj ch k t p h".split()
_VOWEL = "a ae ya yae eo e yeo ye o wa wae oe yo u wo we wi yu eu ui i".split()
_FINAL = "- k k k n n n t l k m p l l p l m p p t t ng t t k t p t".split()
_LINKED = "- g kk ks n nj n d r lg lm lb ls lt lp l m b ps s ss ng j ch k t p -".split()


def _hangul(match):
    syllables = [ord(c) - 0xAC00 for c in match[0]]
    parts = []
    for i, code in enumerate(syllables):
        onset, pair = divmod(code, 588)
        vowel, end = divmod(pair, 28)
        following = syllables[i + 1] // 588 if i + 1 < len(syllables) else None
        start = _INITIAL[onset]
        tail = (_LINKED if following == 11 else _FINAL)[end]
        if following in (2, 6):
            tail = {"k": "ng", "t": "n", "p": "m"}.get(tail, tail)
        if start == "r" and parts and parts[-1].endswith("l"):
            start = "l"
        parts.append((start + _VOWEL[vowel] + tail).replace("-", ""))
    return "".join(parts)


_HAN = re.compile(r"[㐀-䶿一-鿿]+")
_MANDARIN = re.compile(r"《[^》]+》|中文|普通[话話]|[国國][语語]|[华華][语語]|官方(?:完整版)?MV", re.I)


@lru_cache(maxsize=1)
def _mandarin_reader():
    """Use the OS ICU library when present. Cache only its handle, never track names."""
    if os.name != "nt":
        return None
    import atexit
    import ctypes as c
    import threading

    # The combined System32 ICU library is available on Windows 10 1903+.
    # Restrict loading to the system directory, including in a portable build.
    try:
        icu = c.CDLL("icu.dll", winmode=0x800)
        integer = c.c_int32
        ref = c.POINTER(integer)
        icu.utrans_openU.argtypes = [c.c_wchar_p, integer, integer, c.c_wchar_p, integer, c.c_void_p, ref]
        icu.utrans_openU.restype = c.c_void_p
        icu.utrans_transUChars.argtypes = [c.c_void_p, c.c_wchar_p, ref, integer, integer, ref, ref]
        icu.utrans_transUChars.restype = None
        icu.utrans_close.argtypes = [c.c_void_p]
        icu.utrans_close.restype = None
    except (OSError, AttributeError):
        return None
    status = integer()
    handle = icu.utrans_openU("Han-Latin", -1, 0, None, 0, None, c.byref(status))
    if not handle or status.value > 0:
        return None
    atexit.register(icu.utrans_close, handle)
    lock = threading.Lock()

    def read(han):
        # Only BMP Han runs from _HAN are passed in, one UTF-16 unit per character.
        buf = c.create_unicode_buffer(han, len(han) * 12 + 1)
        size, limit, error = integer(len(han)), integer(len(han)), integer()
        with lock:
            icu.utrans_transUChars(handle, buf, c.byref(size), len(buf), 0, c.byref(limit), c.byref(error))
        if error.value > 0 or not 0 < size.value < len(buf):
            return han
        return normalize(buf.value)

    return read


def _pinyin_hints(track, artist, title):
    """Suggest Mandarin spellings only with language evidence. Never replace tags."""
    raw = track.get("title") or ""
    language = str(track.get("language") or "").strip().lower()
    if language:
        if not re.fullmatch(r"zh(?:[-_][a-z]+)*|zho|chi|cmn|mandarin|chinese|中文|普通[话話]", language):
            return
    elif not _MANDARIN.search(raw):
        return
    if re.search(r"[ぁ-ヿ가-힣]", artist + raw) or not _HAN.search(artist + title):
        return
    read = _mandarin_reader()
    if not read:
        return
    # Pinyin may be written with or without spaces between syllables. A
    # character can have different readings, so both are only search hints.
    def han_side(label):
        # A supplied parenthetical reading already has its own search variant.
        return next((side for side in alternate_titles(label) if _HAN.search(side)), label)

    phrase = _words(han_side(artist), han_side(title))
    readings = {run: read(run) for run in set(_HAN.findall(phrase))}
    for compact in (False, True):
        def replace(match):
            text = readings[match[0]]
            return " " + (text.replace(" ", "") if compact else text) + " "
        yield _HAN.sub(replace, phrase)


def romanize(text: str) -> str:
    """Kana and Hangul spelling hints. Preserve Han characters without supplied readings."""
    text = unicodedata.normalize("NFKC", text)
    if re.search(r"[가-힣]", text):
        text = re.sub(r"[가-힣]+", _hangul, text)
    if not re.search(r"[ぁ-ゖァ-ヶ]", text):
        return text
    kana = "".join(chr(ord(c) - 96) if "ァ" <= c <= "ヶ" else c for c in text)
    out = []
    i = 0
    while i < len(kana):
        char = kana[i]
        pair = _PAIRS.get(kana[i:i + 2])
        if pair:
            out.append(pair)
            i += 2
            continue
        if char == "っ" and i + 1 < len(kana):
            next_sound = _KANA.get(kana[i + 1], "")
            if next_sound and next_sound[0] not in "aeiou":
                char = "t" if next_sound.startswith("ch") else next_sound[0]
        elif char == "ー" and out and out[-1][-1] in "aeiou":
            char = out[-1][-1]
        out.append(_KANA.get(char, char))
        i += 1
    return "".join(out)


_LABEL = (r"(?:official\s*(?:music\s*)?(?:audio|video|mv|lyrics?(?:\s*video)?)"
          r"|lyrics?(?:\s*video)?|music\s*video|mv|pv|hd|hq|4k|8k|(?:1080|720|2160)p"
          r"|公式(?:mv|動画)|歌詞(?:付き)?|ミュージックビデオ|공식\s*(?:mv|뮤직비디오)|뮤직비디오|가사"
          r"|官方(?:完整版)?(?:mv|音樂錄影帶|音乐视频)|歌詞版|歌词(?:版)?)")
_DECORATION = re.compile(r"[\[(【]\s*" + _LABEL + r"\s*[\])】]", re.I)
_SUFFIX = re.compile(r"(?:[\s|–—-]+|(?<=[」』】》〉)]))" + _LABEL + r"$", re.I)
_CHANNEL = re.compile(r"(?:\s*-\s*topic|\s*vevo|\s+official(?: artist)?(?: channel)?|公式チャンネル)$", re.I)
_SEPARATOR = re.compile(r"\s+[-/]\s+|[|–—]")
_QUOTED = re.compile(r"^(.*?)\s*[「『《〈]([^」』》〉]+)[」』》〉](.*)$")
_KPOP = re.compile(r"^(.+?)\s+['‘“\"]([^'’”\"]+)['’”\"](?:\s+(.*))?$")
_GROUP = re.compile(r"[\[(【]([^\]()【】]+)[\])】]")
_THEME = re.compile(r"\b(?:opening|ending|soundtrack|ost|anime)\b|(?<![a-z])(?-i:OP|ED|op|ed)\d*(?![a-z])"
                    r"|アニメ|主題歌|オープニング|エンディング|挿入歌|サウンドトラック|主題曲|主题曲|片尾曲|片頭曲|片头曲|插曲|주제가", re.I)
_LOCAL_EDITIONS = (r"ライブ|カバー|インスト|歌ってみた|リミックス|弾いてみた|演奏してみた|"
                   r"라이브|커버|리믹스|반주|翻唱|現場|现场|伴奏|純音樂|纯音乐|混音|演唱會|演唱会")
_EDITION = re.compile(
    r"[\s(\[【–—-]+(?:(?:feat(?:uring)?|ft|live|cover|acoustic|instrumental|karaoke|remix|"
    r"radio edit|sped up|slowed|unplugged|nightcore|tv size|tv ver|short ver|album ver|"
    r"piano ver|off vocal|inst|backing track|a cappella|acapella|rework)\b|remaster|" + _LOCAL_EDITIONS + r")"
    r"|\s*[(\[【][^)\]】]*?(?:\b(?:version|ver|remix|mix|edit|remaster(?:ed)?|cover|live|instrumental|"
    r"karaoke|acoustic|inst)\b|" + _LOCAL_EDITIONS + r")[^)\]】]*[)\]】]", re.I)
_LEADING_EDITION = re.compile(r"^[\[【(]([^)\]】]{1,80})[)\]】]\s*(.+)$")


def _text(value):
    return " ".join(unicodedata.normalize("NFKC", value or "").replace("_", " ").split())


def clean_label(text):
    """Remove presentation labels only. Retain collaborations and recording versions."""
    value = _text(text)
    stripped = _DECORATION.sub(" ", value)
    stripped = " ".join(stripped.split()).strip(" |–—-")
    while stripped:
        result = _SUFFIX.sub("", stripped).strip()
        if not result or result == stripped:
            break
        stripped = result
    return stripped or value


def split_edition(title):
    prefix = _LEADING_EDITION.match(title)
    if prefix and is_edition(prefix[0]):
        return prefix[2].strip(), prefix[1]
    marker = _EDITION.search(title)
    if marker and marker.start():
        return title[:marker.start()].rstrip(), _words(title[marker.start():].strip(" –—-"))
    return title, ""


def is_edition(fragment):
    # "Live Forever" can itself be a song. Require some evidence in addition
    # to the first word when deciding whether to split "Artist - Title".
    if re.match(r"(?:live|instrumental)\s+(?!(?:at|in|from|on|session|ver|version|\d+)\b)", fragment, re.I):
        return False
    return bool(_EDITION.match(" " + fragment))


def alternate_titles(title):
    """Surface both spellings of a bilingual title, without guessing translations."""
    match = re.fullmatch(r"(.+?)\s*(?:\(([^()]+)\)|\[([^\[\]]+)\]| / (.+))", title)
    if match:
        left, right = match[1].strip(), (match[2] or match[3] or match[4]).strip()
        east_asian = r"[ぁ-ヿ一-鿿가-힣]"
        if bool(re.search(east_asian, left)) != bool(re.search(east_asian, right)) and not is_edition(right):
            return left, right
    return ()


def _without_context(label):
    contexts = []

    def extract(match):
        if _THEME.search(match[1]) or (match[0].startswith("【") and not is_edition(match[0])):
            contexts.append(match[1])
            return " "
        return match[0]

    value = _GROUP.sub(extract, label).strip(" |–—-")
    quoted = _QUOTED.match(value)
    if quoted and _THEME.search(quoted[3]):
        contexts.append(quoted[3].strip(" |–—-"))
        value = value.removesuffix(quoted[3])
    parts = _SEPARATOR.split(value)
    if len(parts) > 2 or "|" in value:
        # A single "Artist - Title" separator is ambiguous, e.g. "Happy Ending".
        for part in (parts[0], parts[-1]):
            if _THEME.search(part) and not _THEME.fullmatch(part.strip()):
                contexts.append(part)
                value = value.removeprefix(part).removesuffix(part).strip(" |–—-/")
    return clean_label(value) or label, contexts


def _song(artist, label):
    quoted = _QUOTED.match(label)
    if not quoted and re.search("[가-힣]", label):
        quoted = _KPOP.match(label)
    if quoted:
        parts = [quoted[1].strip(" -–—"), _text(quoted[2] + " " + (quoted[3] or ""))]
        if not parts[0]:
            return artist, parts[1].strip()
    else:
        parts = _SEPARATOR.split(label, maxsplit=1)
    if len(parts) == 2:
        left, right = map(str.strip, parts)
        if artist and normalize(artist) == normalize(right):
            return artist, left
        if not artist and not quoted and is_edition(right):
            return "", label
        if not artist or normalize(artist) == normalize(left):
            return artist or left, right
    if artist:
        # Don't confuse a short artist like "Sun" with the word "Sunrise".
        if label.casefold().startswith(artist.casefold() + " "):
            return artist, label[len(artist):].strip()
    return artist, label


def _words(*parts):
    value = " ".join(parts)
    value = re.sub(r"\s+[-–—]\s+", " ", value)
    return " ".join(re.sub(r"[\[\]()【】「」『』《》〈〉|]", " ", value).split())[:512].strip()


def describe(track: dict, aliases=()) -> dict:
    """Infer editable fields, then suggest precise searches before broader fallbacks."""
    label, contexts = _without_context(clean_label(track.get("title")))
    prefix = _LEADING_EDITION.match(label)
    if prefix and is_edition(prefix[0]):
        label = f"{prefix[2]} ({prefix[1]})"
    channel = _text(track.get("channel"))
    owner = _CHANNEL.sub("", channel).strip()
    artist = _text(track.get("artist")) or (owner if owner != channel else "")
    artist, title = _song(artist, label)
    album = _text(track.get("album"))
    base, edition = split_edition(title)
    variants = {}

    def suggest(*parts):
        query = _words(*parts)
        if query:
            variants.setdefault(query.casefold(), query)

    suggest(artist, title)
    suggest(artist, base)
    primary = re.split(r"\s+(?:feat(?:uring)?|ft)\b", artist, maxsplit=1, flags=re.I)[0]
    if primary != artist:
        suggest(primary, base)
    if album:
        suggest(artist, album)
    for context in contexts[:2]:
        suggest(artist, context)
        suggest(context)
    for alias in (*aliases, *track.get("artistAliases", ()))[:8]:
        suggest(_text(alias), title)
    for name in alternate_titles(artist):
        suggest(name, title)
    for alternate in (*alternate_titles(base), *track.get("titleAliases", ())[:3]):
        suggest(artist, _text(alternate))
    suggest(romanize(artist), romanize(title))
    suggest(romanize(artist), romanize(base))
    for hint in _pinyin_hints(track, artist, title):
        suggest(hint)
    suggest(title)
    suggest(base)
    if not artist and channel and not re.search(r"\b(?:uploads?|lyrics?|records|music|promotions?)\b", channel, re.I):
        suggest(channel, base)
    suggest(album)
    suggest(artist)
    result = dict(artist=artist, title=title, base=base, edition=edition, album=album,
                  variants=list(variants.values()))
    if duration := duration_seconds(track.get("durationSeconds")):
        result["durationSeconds"] = duration
    return result


def alternatives(meta, query, aliases=(), extra=()):
    """Distinct search hints, kept local unless the user selects broader searches."""
    primary = meta["variants"][:1]
    phonetic = [romanize(v) for v in primary if romanize(v) != v]
    custom = [f"{alias} {meta['title']}"[:512] for alias in aliases[:1]]
    tried = {normalize(query)}
    for phrase in [*custom, *extra, *primary, *phonetic, *meta["variants"]]:
        phrase = phrase[:512].strip()
        normalized = normalize(phrase)
        if normalized and normalized not in tried and not re.search(r"://|[A-Za-z]:[\\/]|\\\\", phrase):
            tried.add(normalized)
            yield phrase
