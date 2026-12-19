#!/usr/bin/env python3

"""Merge the per-flush blocks of an AVL TOON log into one tabular array.

``avl.Log`` writes a ``.toon`` logfile a chunk at a time: every flush appends a
complete ``[count]{fields}:`` tabular block for just the records it holds, so a
run that flushes more than once leaves several blocks concatenated in the file.
That streams well but is not a single TOON document. This tool stitches the
blocks back together - one header, one running count, every row beneath it -
and writes the result to stdout or a file.

Rows are copied verbatim; only the block headers are removed and replaced. The
merge therefore does not re-quote or re-type any value, and it relies on the
encoder's guarantee that every record occupies exactly one physical line (new
lines inside a value are escaped, not literal).
"""

import argparse
import re
import sys
from collections.abc import Iterable
from typing import NamedTuple

_HEADER_ = re.compile(r"^\[(\d+)\]\{([^}]*)\}:[ \t]*$")
"""A TOON tabular-array header: ``[count]{comma,separated,fields}:``."""


class Block(NamedTuple):
    """One tabular-array block lifted from a TOON log."""

    fields: str
    """The raw text between the header's braces, compared verbatim across blocks."""

    declared: int
    """The row count the header claims."""

    rows: list[str]
    """The data lines that followed the header, kept exactly as written."""


def parse_blocks(text: str) -> list[Block]:
    """
    Split a TOON log into its tabular-array blocks.

    :param text: The contents of a ``.toon`` log.
    :type text: str
    :return: The blocks, in file order.
    :rtype: list[Block]
    :raises ValueError: If a line is found outside any block, or a header is
        malformed.
    """
    blocks: list[Block] = []
    current: Block | None = None

    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip("\r")

        header = _HEADER_.match(line)
        if header is not None:
            current = Block(fields=header.group(2), declared=int(header.group(1)), rows=[])
            blocks.append(current)
        elif line.strip() == "":
            continue
        elif line[:1].isspace():
            if current is None:
                raise ValueError(f"line {lineno}: data row before any block header")
            current.rows.append(line)
        else:
            raise ValueError(f"line {lineno}: expected a block header or an indented row, got {line!r}")

    return blocks


def merge(texts: Iterable[str], *, strict: bool = False) -> str:
    """
    Merge one or more TOON logs into a single tabular array.

    :param texts: The contents of each log to merge, in order.
    :type texts: Iterable[str]
    :param strict: Treat a block whose row count does not match its header as an
        error rather than a warning.
    :type strict: bool
    :return: A single ``[total]{fields}:`` block, newline terminated.
    :rtype: str
    :raises ValueError: If no blocks are found, or the blocks do not share one
        field list, or (when ``strict``) a block's row count is wrong.
    """
    blocks = [b for text in texts for b in parse_blocks(text)]

    if not blocks:
        raise ValueError("no TOON blocks found")

    fields = blocks[0].fields
    for i, block in enumerate(blocks):
        if block.fields != fields:
            raise ValueError(
                f"block {i} has fields {{{block.fields}}}, expected {{{fields}}} - logs are not compatible"
            )
        if len(block.rows) != block.declared:
            message = (
                f"block {i} declares {block.declared} rows but has {len(block.rows)} "
                "- the log was likely truncated"
            )
            if strict:
                raise ValueError(message)
            print(f"warning: {message}", file=sys.stderr)

    rows = [row for block in blocks for row in block.rows]
    body = "".join(f"{row}\n" for row in rows)
    return f"[{len(rows)}]{{{fields}}}:\n{body}"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Merge the per-flush blocks of an AVL TOON log into one tabular array."
    )
    parser.add_argument("logfile", nargs="+", help="TOON log file(s) to merge, in order.")
    parser.add_argument("-o", "--output", default=None, help="Write here instead of stdout.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail if a block's row count does not match its header (default: warn and continue).",
    )
    args = parser.parse_args()

    texts = []
    for path in args.logfile:
        try:
            with open(path, encoding="utf-8") as f:
                texts.append(f.read())
        except OSError as e:
            sys.exit(f"error: could not read {path}: {e}")

    try:
        merged = merge(texts, strict=args.strict)
    except ValueError as e:
        sys.exit(f"error: {e}")

    if args.output is None:
        sys.stdout.write(merged)
    else:
        try:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(merged)
        except OSError as e:
            sys.exit(f"error: could not write {args.output}: {e}")


if __name__ == "__main__":
    main()
