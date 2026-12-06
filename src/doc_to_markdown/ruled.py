"""Tables drawn with horizontal rules only (LaTeX booktabs, many annual reports).

pdfplumber finds a table by its cell borders; a table with a rule above, one
under the header and one at the bottom has none between columns, so it comes
out as prose. Here the rules mark the table's extent, words are grouped into
rows by height, and columns are the vertical strips that every row leaves
empty. A strip that would leave a column filled in fewer than half the rows
(the space in "Czech Republic") is not a column boundary.
"""

from __future__ import annotations

from typing import Any, cast

Box = tuple[float, float, float, float]  # x0, top, x1, bottom

RULE_THICKNESS = 2.0  # a filled rectangle thinner than this is a drawn rule
SAME_EXTENT = 3.0  # rules of one table start and end within this many points
MIN_WIDTH = 100.0  # narrower rules are underlines, not tables
MAX_TABLE_HEIGHT = 500.0  # rules further apart than this belong to different tables
ROW_TOLERANCE = 3.0
MIN_GAP = 2.0  # points of white space every row must leave for a column boundary


def _rules(page: Any) -> list[Box]:
    found: list[Box] = []
    for obj in [*cast(list[dict[str, Any]], page.lines), *cast(list[dict[str, Any]], page.rects)]:
        x0, x1 = float(obj["x0"]), float(obj["x1"])
        top, bottom = float(obj["top"]), float(obj["bottom"])
        if bottom - top <= RULE_THICKNESS and x1 - x0 >= MIN_WIDTH:
            found.append((x0, top, x1, bottom))
    return sorted(found, key=lambda r: r[1])


def _regions(rules: list[Box]) -> list[Box]:
    """Areas closed above and below by rules of the same extent."""
    regions: list[Box] = []
    used: set[int] = set()
    for i, first in enumerate(rules):
        if i in used:
            continue
        group = [first]
        for j in range(i + 1, len(rules)):
            rule = rules[j]
            same = abs(rule[0] - first[0]) <= SAME_EXTENT and abs(rule[2] - first[2]) <= SAME_EXTENT
            if same and rule[1] - group[-1][1] <= MAX_TABLE_HEIGHT and rule[1] - group[-1][1] > 1:
                group.append(rule)
                used.add(j)
        if len(group) >= 2:
            regions.append((first[0] - 1, first[1], first[2] + 1, group[-1][3]))
    return regions


def _rows(words: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Words grouped into rows; a word that overlaps a row's height (a subscript) joins it."""
    rows: list[list[dict[str, Any]]] = []
    for word in sorted(words, key=lambda w: (float(w["top"]), float(w["x0"]))):
        bottom = max(float(w["bottom"]) for w in rows[-1]) if rows else 0.0
        if rows and float(word["top"]) < bottom - ROW_TOLERANCE:
            rows[-1].append(word)
        else:
            rows.append([word])
    return rows


def _boundaries(rows: list[list[dict[str, Any]]], x0: float, x1: float) -> list[float]:
    """Midpoints of the vertical strips no row has a word in."""
    start, end = int(x0), int(x1) + 1
    free = [
        all(not (float(w["x0"]) - 0.5 < x < float(w["x1"]) + 0.5) for r in rows for w in r)
        for x in range(start, end)
    ]
    edges: list[float] = []
    run = 0
    inside = False  # True once text has been seen, so the left margin is not a boundary
    for offset, empty in enumerate(free):
        if empty:
            run += 1
            continue
        if inside and run >= MIN_GAP:
            edges.append(start + offset - run / 2)
        inside, run = True, 0
    return edges


def _cells(row: list[dict[str, Any]], edges: list[float]) -> list[str]:
    cells = [""] * (len(edges) + 1)
    for word in sorted(row, key=lambda w: float(w["x0"])):
        middle = (float(word["x0"]) + float(word["x1"])) / 2
        column = sum(1 for e in edges if e < middle)
        cells[column] = f"{cells[column]} {word['text']}".strip()
    return cells


def _sparse_boundary(rows: list[list[dict[str, Any]]], edges: list[float]) -> int | None:
    """Index of a boundary that leaves a column filled in fewer than half the data rows."""
    data = [_cells(r, edges) for r in rows[1:]]
    counts = [sum(1 for r in data if r[c]) for c in range(len(edges) + 1)]
    weakest = min(range(len(counts)), key=lambda c: counts[c])
    if counts[weakest] * 2 >= len(data):
        return None
    return weakest - 1 if weakest > 0 else 0  # merge it into the column on its left


def ruled_tables(page: Any, taken: list[Box]) -> list[tuple[Box, list[list[str]]]]:
    """(box, rows) for each rule-bounded table outside the ``taken`` boxes; the first row is the header."""
    found: list[tuple[Box, list[list[str]]]] = []
    for box in _regions(_rules(page)):
        if any(not (box[2] < t[0] or t[2] < box[0] or box[3] < t[1] or t[3] < box[1]) for t in taken):
            continue
        words = cast(list[dict[str, Any]], page.within_bbox(box).extract_words(x_tolerance_ratio=0.2))
        rows = _rows(words)
        if len(rows) < 3:
            continue
        edges = _boundaries(rows[1:], box[0], box[2])  # the header may span columns
        while edges and (sparse := _sparse_boundary(rows, edges)) is not None:
            del edges[sparse]
        if edges:
            found.append((box, [_cells(r, edges) for r in rows]))
    return found
