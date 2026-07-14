# r6-rec-parser

Reverse-engineered parser for Rainbow Six Siege `.rec` match replay files.
Pure Python, zero runtime dependencies, versioned JSON output.

Status: phase 0–1 (container + known event format) complete. See `docs/specs/`
for the design and roadmap (shots/hits and player positions are later phases).

## Usage

Requires Python 3.14+ (stdlib `compression.zstd`). No runtime dependencies.

```
python -m recparser <Match-* folder or .rec file> -o out.json
```

Pass `--lenient` to record per-record errors instead of failing on the first
malformed record. Output is versioned JSON (`parserVersion` `0.1.0`).

## Accuracy

Differentially evaluated against a patched
[r6-dissect](https://github.com/redraskal/r6-dissect) build (pinned commit
`e6c2ca8`): **100.0% aggregate field parity across 29 matches / 113 rounds**
(header, teams, players/operators, and Kill/Death kill-feed fields). Run it
yourself with `python eval/run_eval.py` (needs a local `eval/roots.local.json`;
see `eval/roots.example.json`). Scoreboard-derived stats/assists are a
documented follow-up and are excluded from the eval field set.

## Attribution

The container format and known event signatures were ported from
[r6-dissect](https://github.com/redraskal/r6-dissect) (MIT, © redraskal),
which this project uses as its ground-truth reference implementation.
