"""Shared inventory format for local, pasted and Google Drive filenames."""

EXTENSIONS = (".mp3", ".mp2", ".mpa", ".flac", ".wav", ".m4a", ".aac", ".ogg", ".opus",
              ".mp4", ".webm", ".mkv", ".mov", ".wma", ".aiff", ".alac", ".m4v", ".ape",
              ".oga", ".mka", ".aif", ".aifc", ".dsf", ".dff", ".wv", ".tta", ".tak",
              ".mpc", ".avi", ".wmv")


class MediaFiles(list):
    """Count every traversed subfolder, even those with no media."""
    subfolder_count = 0
