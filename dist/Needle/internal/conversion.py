"""Probe and save the first audio stream from a user-selected local recording."""

import ctypes
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryFile
from uuid import uuid4

from music_metadata import valid_fields


_MODULE = Path(__file__).resolve().parent
_LAUNCHER = _MODULE.parent if _MODULE.name == "internal" else _MODULE
_SELECTED = None
_TIMEOUT = 600
# Force an ordinary media demuxer. A renamed playlist must never be opened
# as HLS, DASH, concat or another format that follows external references.
_INPUT = {
    ".mp4": "mov", ".m4a": "mov", ".mov": "mov", ".m4v": "mov",
    ".webm": "matroska", ".mkv": "matroska", ".mka": "matroska",
    ".avi": "avi", ".wmv": "asf", ".wma": "asf",
    ".mp3": "mp3", ".mp2": "mp3", ".aac": "aac", ".flac": "flac",
    ".wav": "wav", ".aiff": "aiff", ".aif": "aiff", ".opus": "ogg",
    ".ogg": "ogg", ".oga": "ogg",
    ".mpa": "mp3", ".alac": "mov", ".aifc": "aiff", ".ape": "ape",
    ".dsf": "dsf", ".wv": "wv", ".tak": "tak", ".tta": "tta",
}
_ENCODER = {"mp3": ["-c:a", "libmp3lame", "-q:a", "2"], "flac": ["-c:a", "flac"]}
_COPY_AS = {"aac": "m4a", "alac": "m4a", "opus": "opus", "mp3": "mp3",
            "flac": "flac", "vorbis": "ogg"}
_NO_AUDIO = "FFmpeg could not convert the file. Choose a recording with a readable audio track."
_EXISTS = "That file already exists. Choose a new name to keep the existing file."


def _local(path):
    if not path.is_absolute() or ".." in path.parts:
        return False
    if os.name == "nt":
        # Reject UNC/device paths, alternate data streams and mapped network drives.
        if len(path.drive) != 2 or ":" in str(path)[2:] or path.is_reserved():
            return False
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 5, 6):
            return False
    # Check parents before descendants so a redirect cannot cross to a share.
    return all(not p.is_symlink() and not p.is_junction()
               for p in (*reversed(path.parents), path))


def _ffmpeg(picker=None):
    global _SELECTED

    def valid(path):
        try:
            return path.name.casefold() == "ffmpeg.exe" and _local(path) and path.is_file()
        except (OSError, ValueError):
            return False

    candidates = [Path(os.environ.get("FFMPEG_PATH", "").strip('"')), _LAUNCHER / "ffmpeg.exe"]
    if _SELECTED:
        candidates.append(_SELECTED)
    # Avoid Windows' implicit search in the current working directory.
    candidates.extend(Path(folder.strip('"')) / "ffmpeg.exe"
                      for folder in os.get_exec_path() if folder)
    for candidate in candidates:
        if valid(candidate):
            return candidate
    selected = picker() if picker else None
    if not selected:
        return None
    if not valid(Path(selected)):
        raise ValueError("Select a trusted local copy of ffmpeg.exe.")
    _SELECTED = Path(selected)
    return _SELECTED


def best_format(codec: str) -> str:
    """Return the extension for stream copy or a lossless fallback."""
    return _COPY_AS.get(codec.lower(), "flac")


def _check_source(source):
    if source.suffix.lower() not in _INPUT or not _local(source) or not source.is_file():
        raise ValueError("Choose a supported audio or video file on a local drive.")


def _check_destination(destination, ext):
    if destination.suffix.lower() != "." + ext or not _local(destination) or not destination.parent.is_dir():
        raise ValueError(f"Choose a local destination ending in .{ext}.")
    if destination.exists():
        raise ValueError(_EXISTS)


def _input_args(ffmpeg, source):
    if ffmpeg.name.lower() != "ffmpeg.exe" or not _local(ffmpeg) or not ffmpeg.is_file():
        raise ValueError("Select a trusted local copy of ffmpeg.exe.")
    _check_source(source)
    return ["-protocol_whitelist", "file", "-f", _INPUT[source.suffix.lower()], "-i", str(source)]


def _run(command, timeout, *, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL):
    return subprocess.run(
        command, shell=False, cwd=Path(command[0]).parent, timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        stdin=stdin, stdout=stdout, stderr=stderr,
        env={k: v for k, v in os.environ.items() if k.upper() != "FFREPORT"})


def _tags(fields):
    """Allow only short, single-line text. Never forward arbitrary media metadata."""
    result = valid_fields(fields)
    # A recording's source link is metadata only. Never use it as an input.
    for key, value in fields.items():
        if (isinstance(key, str) and key.casefold() == "purl" and isinstance(value, str)
                and len(value) <= 512 and re.fullmatch(r"https?://[^\s\x00-\x1f\x7f-\x9f\ud800-\udfff]+", value, re.I)):
            result["purl"] = value
        if isinstance(key, str) and isinstance(value, str):
            if key.lower() == "replaygain_track_gain" and re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{1,6})? dB", value):
                result[key.lower()] = value
            if key.lower() == "replaygain_track_peak" and re.fullmatch(r"\d{1,3}(?:\.\d{1,9})?", value):
                result[key.lower()] = value
    return result


def _inspect(command):
    # Keep even malformed artwork and oversized metadata out of Python's memory.
    with TemporaryFile() as output, TemporaryFile() as log:
        result = _run(command, 20, stdout=output, stderr=log)
        if result.returncode:
            raise ValueError(_NO_AUDIO)

        def read(stream):
            stream.seek(0)
            data = stream.read(1024 * 1024 + 1)
            if len(data) > 1024 * 1024:
                raise ValueError("The recording has too much metadata to read safely.")
            # FFmpeg writes UTF-8 bytes even when Windows uses another console code page.
            return data.decode("utf-8", "replace")

        return read(output), read(log)


def _ffmetadata(text):
    # FFmetadata escapes backslashes, delimiters and embedded line breaks.
    fields = {}
    tags = {}
    current = ""
    for line in text.splitlines():
        if not current and line == "[STREAM]":
            tags.update(_tags(fields))
            fields.clear()
            continue
        current += line
        if (len(current) - len(current.rstrip("\\"))) % 2:
            current = current[:-1] + " "
            continue
        key, separator, value = current.partition("=")
        if separator:
            fields[key] = re.sub(r"\\(.)", r"\1", value)
        current = ""
    tags.update(_tags(fields))
    return tags


def _probe_details(ffmpeg: Path, source: Path):
    """Return selected tags plus technical details for local analysis."""
    inputs = _input_args(ffmpeg, source)
    ffprobe = ffmpeg.with_name("ffprobe.exe")
    if _local(ffprobe) and ffprobe.is_file():
        try:
            text, _ = _inspect([str(ffprobe), "-v", "error", "-select_streams", "a:0",
                                "-show_entries", "stream=codec_name,sample_rate,channels,bit_rate,duration,"
                                "bits_per_sample,bits_per_raw_sample:stream_tags:format=duration:format_tags",
                                "-of", "json", *inputs])
            info = json.loads(text)
            stream = info["streams"][0]
            tags = _tags(info.get("format", {}).get("tags", {}))
            tags.update(_tags(stream.get("tags", {})))
            return {"codec": stream["codec_name"].lower(), "tags": tags}, stream, info.get("format", {}), ""
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, IndexError, TypeError, AttributeError):
            pass  # An incompatible optional ffprobe should not block FFmpeg.

    try:
        # Zero frames avoids reading/transcoding the whole recording to get its tags.
        text, log = _inspect([str(ffmpeg), "-nostdin", "-hide_banner", "-loglevel", "info",
                              *inputs, "-map", "0:a:0", "-c:a", "copy", "-frames:a", "0",
                              "-map_chapters", "-1", "-f", "ffmetadata", "pipe:1"])
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("FFmpeg could not inspect this local file. Check the file and installation.") from exc
    audio = re.search(r"^  Stream #0:\d+[^:\r\n]*: Audio: ([A-Za-z0-9_]+)", log, re.M)
    if not audio:
        raise ValueError(_NO_AUDIO)
    return {"codec": audio[1].lower(), "tags": _ffmetadata(text)}, {}, {}, log


def probe(ffmpeg: Path, source: Path) -> dict:
    """Read container and first-audio tags. Stream tags take precedence."""
    return _probe_details(ffmpeg, source)[0]


def _replaygain(ffmpeg, inputs):
    # A separate decoder pass measures loudness. No gain filter is present in
    # the command that writes the user's file, including stream-copy exports.
    with TemporaryFile() as log:
        result = _run([str(ffmpeg), "-nostdin", "-hide_banner", "-nostats", "-xerror",
                       *inputs, "-map", "0:a:0", "-af", "replaygain", "-f", "null", "-"],
                      _TIMEOUT, stderr=log)
        log.seek(max(0, log.tell() - 8192))
        text = log.read(8192).decode("utf-8", "replace")
    gain = re.search(r"\[Parsed_replaygain_[^\]]+\]\s+track_gain\s*=\s*([+-]?\d+\.\d+ dB)", text)
    peak = re.search(r"\[Parsed_replaygain_[^\]]+\]\s+track_peak\s*=\s*(\d+\.\d+)", text)
    if result.returncode or not gain or not peak:
        raise ValueError("FFmpeg could not measure ReplayGain. Retry without ReplayGain.")
    return {"replaygain_track_gain": gain[1], "replaygain_track_peak": peak[1]}


def _choose(fmt):
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError as exc:
        raise ValueError("The Windows file picker is unavailable. Reinstall Needle with its runtime.") from exc

    root = None
    try:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        name = filedialog.askopenfilename(
            parent=root, title="Choose a local audio or video file",
            filetypes=[("Audio and video", tuple("*" + ext for ext in _INPUT))])
        if not name:
            return None
        source = Path(name)
        _check_source(source)
        ffmpeg = _ffmpeg(lambda: filedialog.askopenfilename(
            parent=root, title="Choose a trusted copy of ffmpeg.exe to run",
            filetypes=[("FFmpeg executable", "ffmpeg.exe")]))
        if not ffmpeg:
            return None
        ext = "." + fmt
        stem = source.stem + (" (audio)" if source.suffix.lower() == ext else "")
        name = filedialog.asksaveasfilename(
            parent=root, title=f"Save a new {fmt.upper()} file", initialdir=str(source.parent),
            initialfile=stem + ext, defaultextension=ext, confirmoverwrite=False,
            filetypes=[(fmt.upper(), "*" + ext)])
        if not name:
            return None
        destination = Path(name)
        _check_destination(destination, fmt)
        return ffmpeg, source, destination
    except tk.TclError as exc:
        raise ValueError("The Windows file picker could not open. Restart Needle and try again.") from exc
    finally:
        if root is not None:
            root.destroy()


def _encode(ffmpeg, inputs, destination, ext, encoder, tags):
    # Publish only a completed file. Keep the staging area on the same volume.
    staging = destination.parent / (".needle-" + uuid4().hex)
    staging.mkdir()
    output = staging / ("audio." + ext)
    try:
        metadata = [arg for key, value in tags.items() for arg in ("-metadata", f"{key}={value}")]
        # The ordinary iTunes tag set silently drops custom fields. Use MP4
        # metadata keys when writing credits, identifiers or ReplayGain.
        standard = {"artist", "album", "album_artist", "title", "comment", "composer",
                    "genre", "track", "disc", "date", "copyright", "purl"}
        if ext == "m4a" and tags.keys() - standard:
            metadata.extend(["-movflags", "+use_metadata_tags"])
        command = [
            str(ffmpeg), "-nostdin", "-hide_banner", "-loglevel", "error", "-n",
            "-xerror", "-abort_on", "empty_output", *inputs,
            "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1", "-map_metadata:s:a", "-1",
            "-map_chapters", "-1", *encoder, *metadata, "-f", "ipod" if ext == "m4a" else ext, str(output),
        ]
        result = _run(command, _TIMEOUT)
        if result.returncode or not output.is_file() or not output.stat().st_size:
            raise ValueError("FFmpeg could not convert the file. Check for a readable audio track and free disk space.")
        # Never replace a file that appeared while FFmpeg was running.
        if os.name == "nt":
            output.rename(destination)  # Windows rename fails if the target exists.
        else:
            os.link(output, destination)
    finally:
        output.unlink(missing_ok=True)
        staging.rmdir()


def write_audio(ffmpeg: Path, source: Path, destination: Path, fmt: str,
                probe_result: dict, tags: dict, *, replaygain=False) -> None:
    """Save a new tagged file. Use None to explicitly remove a known tag."""
    if fmt not in ("best", "mp3", "flac"):
        raise ValueError("Choose best quality, MP3 or FLAC.")
    inputs = _input_args(ffmpeg, source)
    codec = probe_result["codec"].lower()
    ext = best_format(codec) if fmt == "best" else fmt
    _check_destination(destination, ext)
    encoder = ["-c:a", "copy"] if _COPY_AS.get(codec) == ext else _ENCODER[ext]
    merged = _tags(probe_result.get("tags", {}))
    merged.update(_tags(tags))
    for key, value in tags.items():
        if value is None:
            merged.pop(key, None)
    if ext in ("m4a", "mp3") and "purl" in merged and tags.get("comment", "") is not None:
        merged.setdefault("comment", merged["purl"])
    try:
        if replaygain:
            merged.update(_replaygain(ffmpeg, inputs))
        _encode(ffmpeg, inputs, destination, ext, encoder, merged)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Conversion exceeded ten minutes. Try a shorter recording.") from exc
    except FileExistsError as exc:
        raise ValueError(_EXISTS) from exc
    except OSError as exc:
        raise ValueError("Check your local FFmpeg installation and write access to the destination folder.") from exc


def convert(fmt: str) -> dict:
    """Choose a local file and save its first audio track. Cancellation is a no-op."""
    if not isinstance(fmt, str) or fmt not in _ENCODER:
        raise ValueError("Choose MP3 or FLAC.")
    selected = _choose(fmt)
    if not selected:
        return {}
    ffmpeg, source, destination = selected
    write_audio(ffmpeg, source, destination, fmt, probe(ffmpeg, source), {})
    return {"path": str(destination)}
