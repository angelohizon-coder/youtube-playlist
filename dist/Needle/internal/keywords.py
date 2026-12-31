"""Offline song metadata and editable release searches. Never replace the source title."""

import re
import unicodedata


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


def romanize(text: str) -> str:
    """Generate a kana spelling for search. Leave kanji without a known reading intact."""
    text = unicodedata.normalize("NFKC", text)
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
          r"|公式(?:mv|動画)|歌詞(?:付き)?|ミュージックビデオ)")
_DECORATION = re.compile(r"[\[(【]\s*" + _LABEL + r"\s*[\])】]", re.I)
_SUFFIX = re.compile(r"(?:[\s|–—-]+|(?<=[」』】)]))" + _LABEL + r"$", re.I)
_CHANNEL = re.compile(r"(?:\s*-\s*topic|\s*vevo|\s+official(?: artist)?(?: channel)?|公式チャンネル)$", re.I)
_SEPARATOR = re.compile(r"\s+[-/]\s+|[|–—]")
_QUOTED = re.compile(r"^(.+?)\s*[「『]([^」』]+)[」』](.*)$")
_GROUP = re.compile(r"[\[(【]([^\]()【】]+)[\])】]")
_THEME = re.compile(r"\b(?:opening|ending|soundtrack|ost|anime)\b|(?<![a-z])(?-i:OP|ED|op|ed)\d*(?![a-z])"
                    r"|アニメ|主題歌|オープニング|エンディング|挿入歌|サウンドトラック", re.I)
_EDITION = re.compile(
    r"[\s(\[【–—-]+(?:(?:feat(?:uring)?|ft|live|cover|acoustic|instrumental|karaoke|remix|"
    r"radio edit|sped up|slowed|unplugged|nightcore|tv size|tv ver|short ver|album ver|"
    r"piano ver|off vocal)\b|remaster|ライブ|カバー|インスト|歌ってみた)"
    r"|\s*[(\[【][^)\]】]*?\b(?:version|ver|remix|mix|edit|remaster(?:ed)?|cover|live)\b[^)\]】]*[)\]】]", re.I)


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
        if left.isascii() != right.isascii() and not is_edition(right):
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
    if quoted:
        parts = [quoted[1], quoted[2] + " " + quoted[3]]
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
    return " ".join(re.sub(r"[\[\]()【】「」『』|]", " ", value).split())[:512].strip()


def describe(track: dict, aliases=()) -> dict:
    """Infer editable fields, then suggest precise searches before broader fallbacks."""
    label, contexts = _without_context(clean_label(track.get("title")))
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
    for alternate in (*alternate_titles(base), *track.get("titleAliases", ())[:3]):
        suggest(artist, _text(alternate))
    suggest(romanize(artist), romanize(title))
    suggest(romanize(artist), romanize(base))
    suggest(title)
    suggest(base)
    if not artist and channel and not re.search(r"\b(?:uploads?|lyrics?|records|music|promotions?)\b", channel, re.I):
        suggest(channel, base)
    suggest(album)
    suggest(artist)
    return dict(artist=artist, title=title, base=base, edition=edition, album=album,
                variants=list(variants.values()))
