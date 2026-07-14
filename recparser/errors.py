class RecParserError(Exception):
    """Base for all r6-rec-parser errors."""


class InvalidRecFile(RecParserError):
    """Not a dissect-format replay file."""


class UnsupportedVersion(RecParserError):
    """Replay is from a game version older than we support (< Y9S4)."""


class StreamError(RecParserError):
    """Decoding failed at a byte offset."""

    def __init__(self, message: str, offset: int | None = None):
        super().__init__(f"{message} (offset={offset})" if offset is not None else message)
        self.offset = offset


class EndOfStream(StreamError):
    """Ran past the end of the data (mirrors Go io.EOF; usually benign near stream end)."""
