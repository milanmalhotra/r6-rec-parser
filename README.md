# r6-rec-parser

Reverse-engineered parser for Rainbow Six Siege `.rec` match replay files.
Pure Python, zero runtime dependencies, versioned JSON output.

Status: phase 0–1 (container + known event format). See `docs/specs/` for the
design and roadmap (shots/hits and player positions are later phases).

## Attribution

The container format and known event signatures were ported from
[r6-dissect](https://github.com/redraskal/r6-dissect) (MIT, © redraskal),
which this project uses as its ground-truth reference implementation.
