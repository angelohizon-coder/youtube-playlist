"""Local media inspection and optional metadata-only identification."""

import base64
import gzip
import http.client
import json
import math
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryFile
import threading
import time
from urllib.parse import urlencode

import conversion
from music_metadata import valid_fields


_PREVIEW_SECONDS = 900
_PREVIEW_LIMIT = 24 * 1024 * 1024
_LOSSLESS = {"flac", "alac", "ape", "tta", "tak", "wmalossless"}
_LOSSY = {"mp2", "mp3", "aac", "aac_latm", "opus", "vorbis", "ac3", "eac3", "wmav1", "wmav2"}


def _render(ffmpeg, inputs, args, limit, timeout=30):
    """Bound runtime, file size and Python memory. No user-supplied options."""
    command = [str(ffmpeg), "-nostdin", "-hide_banner", "-loglevel", "error",
               "-max_alloc", "134217728", *inputs, *args, "-fs", str(limit), "pipe:1"]
    with TemporaryFile() as output:
        try:
            result = conversion._run(command, timeout, stdout=output)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError("FFmpeg could not finish processing this file.") from exc
        output.seek(0)
        data = output.read(limit + 1)
    if result.returncode or not data or len(data) > limit:
        raise ValueError("FFmpeg could not read the selected recording within the size limit.")
    return data


def preview(ffmpeg: Path, source: Path) -> tuple[bytes, str]:
    """Return at most 15 minutes of browser-compatible audio without file tags."""
    inputs = conversion._input_args(ffmpeg, source)
    data = _render(ffmpeg, inputs, [
        "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1", "-map_metadata:s:a", "-1",
        "-map_chapters", "-1", "-t", str(_PREVIEW_SECONDS), "-ac", "2", "-ar", "44100",
        "-c:a", "libmp3lame", "-b:a", "160k", "-f", "mp3",
    ], _PREVIEW_LIMIT, 90)
    return data, "audio/mpeg"


def thumbnail(ffmpeg: Path, source: Path) -> tuple[bytes, str]:
    """Only embedded pictures and explicitly named local artwork are eligible."""
    inputs = conversion._input_args(ffmpeg, source)
    options = ["-frames:v", "1", "-an", "-sn", "-dn", "-map_metadata", "-1",
               "-vf", "scale=320:320:force_original_aspect_ratio=decrease",
               "-c:v", "mjpeg", "-q:v", "4", "-f", "image2pipe"]
    mime = "image/jpeg"
    try:
        return _render(ffmpeg, ["-max_pixels", "24000000", *inputs],
                       ["-map", "0:v:disp:attached_pic", *options], 512 * 1024, 10), mime
    except ValueError:
        pass
    for name in ("cover.jpg", "cover.jpeg", "cover.png", "folder.jpg", "folder.png"):
        art = source.with_name(name)
        if not conversion._local(art) or not art.is_file() or art.stat().st_size > 16 * 1024 * 1024:
            continue
        inputs = ["-protocol_whitelist", "file", "-max_pixels", "24000000",
                  "-f", "image2", "-pattern_type", "none", "-i", str(art)]
        try:
            return _render(ffmpeg, inputs, ["-map", "0:v:0", *options], 512 * 1024, 10), mime
        except ValueError:
            continue
    return b"", mime


def _number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) and n > 0 else None
    except (ValueError, TypeError):
        return None


def _measure(ffmpeg, source):
    # Copy only audio packets into the OS null device. Container bitrate can
    # otherwise reflect video, pictures or other tracks rather than the song.
    command = [str(ffmpeg), "-nostdin", "-loglevel", "error", *conversion._input_args(ffmpeg, source),
               "-progress", "pipe:1", "-stats_period", "3600", "-map", "0:a:0", "-c", "copy",
               "-f", "data", "-y", os.devnull]
    try:
        progress, _ = conversion._inspect(command)
    except (ValueError, OSError, subprocess.TimeoutExpired):
        return None, None
    values = dict(line.split("=", 1) for line in progress.splitlines() if "=" in line)
    size, micros = _number(values.get("total_size")), _number(values.get("out_time_us"))
    if not micros or not size:
        return None, None
    return max(1, round(size * 8000 / micros)), micros / 1_000_000


def _technical(ffmpeg, source):
    info, stream, container, log = conversion._probe_details(ffmpeg, source)
    codec = info["codec"]
    lossless = True if codec in _LOSSLESS or codec.startswith("pcm_") else False if codec in _LOSSY else None
    line = next((line for line in log.splitlines() if line.startswith("  Stream #0:") and ": Audio:" in line), "")

    def integer(field, pattern):
        n = _number(stream.get(field))
        found = re.search(pattern, line)
        return int(n) if n else int(found[1]) if found else None

    rate = integer("sample_rate", r"(\d+) Hz")
    depth = None
    if lossless:
        depth = (integer("bits_per_raw_sample", r"(\d+) bit") or
                 integer("bits_per_sample", r"\b[su](8|16|24|32|64)p?\b"))
    duration = _number(stream.get("duration")) or _number(container.get("duration"))
    if not duration and (clock := re.search(r"Duration: (\d+):(\d+):([\d.]+)", log)):
        duration = _number(3600 * int(clock[1]) + 60 * int(clock[2]) + float(clock[3]))
    bps = _number(stream.get("bit_rate"))
    kbps = re.search(r"(\d+) kb/s", line)
    bitrate = round(bps / 1000) if bps else int(kbps[1]) if kbps else None
    if not bitrate or not duration:
        measured, seconds = _measure(ffmpeg, source)
        bitrate, duration = measured or bitrate, seconds or duration
    return dict(info, bitrate=bitrate, sampleRate=rate, bitDepth=depth, lossless=lossless,
                duration=round(duration, 3) if duration else None)


def _quality(info):
    """Relative preference among the same recording, never proof of provenance."""
    flags = []
    rate, depth, bitrate = (info[k] or 0 for k in ("sampleRate", "bitDepth", "bitrate"))
    if info["lossless"]:
        score = 70 + min(depth, 24) // 2
    elif info["lossless"] is False:
        score = 20 + min(320, bitrate) // 8
        if 0 < bitrate < (96 if info["codec"] in ("aac", "opus") else 128):
            flags.append("Low bitrate")
    else:
        score = 30
        flags.append("Unknown encoding quality")
    if 0 < rate < 44100:
        flags.append("Low sample rate")
    if not bitrate:
        flags.append("Bitrate unavailable")
    if not info["duration"]:
        flags.append("Duration unavailable")
    return min(100, score + min(18, rate // 4000)), flags


class _Signature(str):
    """Keep comparison data with its session's signature, never a global cache."""

    def __new__(cls, value):
        result = super().__new__(cls, value)
        raw = base64.b64decode(value, validate=True)
        if len(raw) % 3:
            raise ValueError("Incomplete fingerprint frame.")
        result.frames = len(raw) // 3
        result.bits = int.from_bytes(raw, "little")
        active = b"".join(b"\xff" * 3 if any(raw[i:i+3]) else b"\0" * 3 for i in range(0, len(raw), 3))
        result.mask = int.from_bytes(active, "little")
        return result


def _fingerprint(ffmpeg, source):
    # Eight successive spectra per second, reduced to 24 frequency bands.
    # Compare changes to the mean change to make a level-independent signature.
    graph = ("[0:a:0]atrim=duration=90,aresample=8192,aformat=channel_layouts=mono,"
             "asetpts=N/SR/TB,showfreqs=s=256x64:r=8:win_size=1024:overlap=0:"
             "colors=white:ascale=log,format=gray,scale=24:1:flags=area[out]")
    data = _render(ffmpeg, conversion._input_args(ffmpeg, source),
                   ["-filter_complex", graph, "-map", "[out]", "-pix_fmt", "gray",
                    "-frames:v", "720", "-f", "rawvideo"], 24 * 720)
    frames = []
    for i in range(24, len(data), 24):
        delta = [x - y for x, y in zip(data[i:i+24], data[i-24:i])]
        mean = sum(delta) / 24
        bits = sum(1 << j for j, value in enumerate(delta) if value > mean)
        frames.append(bits if max(delta) - min(delta) >= 4 else 0)
    if len(set(frames)) < 16 or sum(bool(f) for f in frames) < 32:
        return ""  # Silence and sustained tones do not identify a recording.
    raw = b"".join(f.to_bytes(3, "big") for f in frames)
    return _Signature(base64.b64encode(raw).decode("ascii"))


def similarity(a, b) -> float:
    """Compare two analysis results or their local fingerprints, allowing small offsets."""
    if isinstance(a, dict) and isinstance(b, dict):
        x, y = _number(a.get("duration")), _number(b.get("duration"))
        if x and y and abs(x-y) > max(3, 0.015 * max(x, y)):
            return 0.0
        a, b = a.get("fingerprint"), b.get("fingerprint")
    if not all(isinstance(value, str) and 128 <= len(value) <= 2880 for value in (a, b)):
        return 0.0
    try:
        x, y = (value if isinstance(value, _Signature) else _Signature(value) for value in (a, b))
    except ValueError:
        return 0.0
    overlap = max(30, x.frames * .8, y.frames * .8)
    if min(x.frames, y.frames) < overlap:
        return 0.0
    # Exclude silent frames when comparing; long shared silence isn't a match.
    best = 0.0
    for shift in range(-16, 17):
        i, j = max(0, shift), max(0, -shift)
        if min(x.frames - i, y.frames - j) < overlap:
            continue
        mask = (x.mask >> (i * 24)) & (y.mask >> (j * 24))
        count = mask.bit_count()
        if count < 24 * 30:
            continue
        difference = (x.bits >> (i * 24)) ^ (y.bits >> (j * 24))
        best = max(best, 1 - (difference & mask).bit_count() / count)
    return round(best, 4)


def analyze(ffmpeg: Path, source: Path, *, fingerprint=True) -> dict:
    info = _technical(ffmpeg, source)
    info["score"], info["flags"] = _quality(info)
    info["fingerprint"] = ""
    if fingerprint:
        try:
            info["fingerprint"] = _fingerprint(ffmpeg, source)
        except ValueError:
            info["flags"].append("Fingerprint unavailable")
    return info


def _fpcalc(ffmpeg):
    candidates = [Path(os.environ.get("FPCALC_PATH", "").strip('"')),
                  conversion._LAUNCHER / "fpcalc.exe"]
    if ffmpeg:
        candidates.append(ffmpeg.with_name("fpcalc.exe"))
    candidates.extend(Path(d.strip('"')) / "fpcalc.exe" for d in os.get_exec_path() if d)
    for path in candidates:
        if path.name.lower() == "fpcalc.exe" and conversion._local(path) and path.is_file():
            return path


def fpcalc_available(ffmpeg=None) -> bool:
    return _fpcalc(ffmpeg) is not None


def _chromaprint(ffmpeg, source, calculator):
    # Never give a file path to fpcalc's generic URL/playlist reader. It only
    # receives bounded raw PCM through stdin, from the same guarded decoder.
    raw = _render(ffmpeg, conversion._input_args(ffmpeg, source), [
        "-map", "0:a:0", "-t", "120", "-ac", "1", "-ar", "11025", "-f", "s16le",
    ], 120 * 11025 * 2 + 4096)
    if not any(raw):
        raise ValueError("This recording is silent. Choose audio with recognizable sound.")
    with TemporaryFile() as pcm, TemporaryFile() as data:
        pcm.write(raw)
        pcm.seek(0)
        command = [str(calculator), "-format", "s16le", "-channels", "1", "-rate", "11025",
                   "-length", "120", "-json", "-"]
        try:
            result = conversion._run(command, 30, stdin=pcm, stdout=data)
            data.seek(0)
            code = json.loads(data.read(65536)).get("fingerprint")
        except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired) as exc:
            raise ValueError("Chromaprint could not identify enough audio. Check fpcalc.exe and the file.") from exc
    if result.returncode or not isinstance(code, str) or not re.fullmatch(r"[\w-]{8,32768}={0,2}", code, re.ASCII):
        raise ValueError("Chromaprint did not return a usable fingerprint.")
    return code


_LOOKUP_LOCK = threading.Lock()
_next_request = 0.0
_backoff = 0


def _lookup(fingerprint, duration, key, user_key):
    """AcoustID lookup only. Never submit fingerprints, paths, tags or audio."""
    global _next_request, _backoff
    headers = {"Content-Type": "application/x-www-form-urlencoded", "Content-Encoding": "gzip",
               "Accept": "application/json", "Acoustid-App-Key": key}
    if user_key:
        headers["Acoustid-User-Key"] = user_key
    body = gzip.compress(urlencode({"format": "json", "meta": "recordings releasegroups",
                                    "fingerprint": fingerprint, "duration": round(duration)}).encode())
    with _LOOKUP_LOCK:
        if time.monotonic() < _next_request:
            raise ValueError("AcoustID is busy. Wait before trying another lookup.")
        _next_request = time.monotonic() + .35
        connection = http.client.HTTPSConnection("api.acoustid.org", timeout=10)
        try:
            connection.request("POST", "/v2/lookup", body=body, headers=headers)
            response = connection.getresponse()
            if response.status == 429:
                _backoff = min(120, max(5, _backoff * 2))
                _next_request = time.monotonic() + _backoff
                raise ValueError(f"AcoustID rate limit reached. Wait at least {_backoff} seconds before retrying.")
            if response.status not in (200, 400, 401, 403):
                raise ValueError("AcoustID is unavailable. Try again later.")
            raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError("AcoustID returned too much data.")
            payload = json.loads(raw)
        except (OSError, http.client.HTTPException, json.JSONDecodeError, UnicodeError) as exc:
            raise ValueError("Could not read a response from AcoustID.") from exc
        finally:
            connection.close()
        if not isinstance(payload, dict):
            raise ValueError("AcoustID returned an unreadable result.")
        if response.status != 200 or payload.get("status") != "ok":
            error = payload.get("error")
            if isinstance(error, dict) and error.get("code") == 21:
                raise ValueError("AcoustID requires your personal user key as well as the application key.")
            raise ValueError("AcoustID rejected the lookup. Check the application and user keys.")
        _backoff = 0
        return payload.get("results", [])


def _records(entries):
    return [item for item in entries if isinstance(item, dict)] if isinstance(entries, list) else []


def identify(ffmpeg: Path, source: Path, key: str, user_key: str = "") -> list[dict]:
    """Opt-in lookup of a recording. The caller must never store either key."""
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", key):
        raise ValueError("Enter an AcoustID application key.")
    if not isinstance(user_key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{0,128}", user_key):
        raise ValueError("Check your AcoustID user key.")
    calculator = _fpcalc(ffmpeg)
    if not calculator:
        raise ValueError("Install Chromaprint's fpcalc.exe beside Needle.exe or set FPCALC_PATH.")
    duration = _technical(ffmpeg, source)["duration"]
    if not duration or duration < 5:
        raise ValueError("Identification needs a recording at least five seconds long with a known duration.")
    fingerprint = _chromaprint(ffmpeg, source, calculator)
    matches = {}
    for item in _records(_lookup(fingerprint, duration, key, user_key)):
        score = _number(item.get("score"))
        if not score or score > 1:
            continue
        for recording in _records(item.get("recordings")):
            rid = recording.get("id")
            if not isinstance(rid, str) or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", rid, re.I):
                continue
            names = [a["name"] for a in _records(recording.get("artists")) if isinstance(a.get("name"), str)]
            albums = {g["title"] for g in _records(recording.get("releasegroups")) if isinstance(g.get("title"), str)}
            tags = valid_fields(dict(title=recording.get("title"), artist=", ".join(names),
                                     album=next(iter(albums)) if len(albums) == 1 else ""))
            if tags.get("title") and score > matches.get(rid, {}).get("score", 0):
                matches[rid] = dict(id=rid, score=score, title=tags["title"], artist=tags.get("artist", ""),
                                    album=tags.get("album", ""))
    return sorted(matches.values(), key=lambda row: -row["score"])[:10]
