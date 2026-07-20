import argparse
import json
import sys
from pathlib import Path

from .match import parse_match
from .round import parse_round


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="recparser",
                                 description="Parse R6 Siege .rec replays to JSON")
    ap.add_argument("path", help=".rec file or Match-* folder")
    ap.add_argument("-o", "--output", help="output JSON path (default: stdout)")
    ap.add_argument("--lenient", action="store_true",
                    help="record per-record errors instead of failing")
    ap.add_argument("--sample-hz", type=float, default=None,
                    help="resample position traces to a fixed rate "
                         "(default: raw keyframes)")
    args = ap.parse_args(argv)

    p = Path(args.path)
    strict = not args.lenient
    result = (parse_match(p, strict=strict, sample_hz=args.sample_hz)
              if p.is_dir()
              else parse_round(p, strict=strict, sample_hz=args.sample_hz))
    text = json.dumps(result, indent=2)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text + "\n")
    return 0
