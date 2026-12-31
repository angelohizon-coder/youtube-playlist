"""Convert a user-selected local recording. Only the output format comes from HTTP."""

import ctypes
import os
from pathlib import Path
import subprocess
from uuid import uuid4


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
}
_ENCODER = {"mp3": ["-c:a", "libmp3lame", "-q:a", "2"], "flac": ["-c:a", "flac"]}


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
        if source.suffix.lower() not in _INPUT or not _local(source) or not source.is_file():
            raise ValueError("Choose a supported audio or video file on a local drive.")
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
        if (destination.suffix.lower() != ext or not _local(destination)
                or not destination.parent.is_dir()):
            raise ValueError(f"Choose a local destination ending in {ext}.")
        if destination.exists():
            raise FileExistsError
        return ffmpeg, source, destination
    except tk.TclError as exc:
        raise ValueError("The Windows file picker could not open. Restart Needle and try again.") from exc
    finally:
        if root is not None:
            root.destroy()


def _encode(ffmpeg, source, destination, fmt):
    # Publish only a completed file. Keep the staging area on the same volume.
    staging = destination.parent / (".needle-" + uuid4().hex)
    staging.mkdir()
    output = staging / ("audio." + fmt)
    try:
        command = [
            str(ffmpeg), "-nostdin", "-hide_banner", "-loglevel", "error", "-n",
            "-xerror", "-abort_on", "empty_output", "-protocol_whitelist", "file",
            "-f", _INPUT[source.suffix.lower()], "-i", str(source),
            "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1",
            "-map_chapters", "-1", *_ENCODER[fmt], "-f", fmt, str(output),
        ]
        result = subprocess.run(
            command, shell=False, cwd=ffmpeg.parent, timeout=_TIMEOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env={k: v for k, v in os.environ.items() if k.upper() != "FFREPORT"})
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


def convert(fmt: str) -> dict:
    """Choose a local file and save its first audio track. Cancellation is a no-op."""
    if not isinstance(fmt, str) or fmt not in _ENCODER:
        raise ValueError("Choose MP3 or FLAC.")
    try:
        selected = _choose(fmt)
        if not selected:
            return {}
        ffmpeg, source, destination = selected
        _encode(ffmpeg, source, destination, fmt)
        return {"path": str(destination)}
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Conversion exceeded ten minutes. Try a shorter recording.") from exc
    except FileExistsError as exc:
        raise ValueError("That file already exists. Choose a new name to keep the existing file.") from exc
    except OSError as exc:
        raise ValueError("Check your local FFmpeg installation and write access to the destination folder.") from exc
