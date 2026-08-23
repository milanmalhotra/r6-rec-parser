from recparser import PARSER_VERSION
from recparser.errors import EndOfStream, StreamError, RecParserError


def test_version_string():
    assert PARSER_VERSION == "0.2.12"


def test_exception_hierarchy():
    assert issubclass(EndOfStream, StreamError)
    assert issubclass(StreamError, RecParserError)
    e = StreamError("boom", offset=42)
    assert e.offset == 42 and "42" in str(e)
