#!/usr/bin/env python3
"""One folder per company: a table to read and four CSV files to sort.

``companies/<key>/`` holds:

  * ``README.md``: the company's questions as one markdown table, newest first.
  * ``thirty-days.csv``, ``three-months.csv``, ``six-months.csv``: the questions
    whose last reported date falls inside that window.
  * ``all.csv``: every question reported at the company, dated or not.

Rounds and dates are the company's own: a question Amazon asked in an onsite
last week and Google in a phone screen last year shows each on its own page.

The windows are nested (the thirty-day file is a subset of the three-month
one) and are measured back from the snapshot date. A question with no reported
date is in ``all.csv`` only. An empty window still gets a header-only file, so
every company folder has the same five files.

Titles, metadata and links only. No statement, hint or solution is rendered
here; a row links to the question's page in this repository when one is
published (see ``content.py``) and to the site otherwise.

Pure: records in, a path → text map out.
"""

from __future__ import annotations

import csv
import io
from datetime import date
from typing import Sequence

from catalog import Question
from labels import DIFFICULTY_LABELS, FORMATS, LEVELS, ROUNDS
from render import (
    CELLS,
    GENERATED_NOTICE,
    company_links,
    csv_cell,
    escape_cell,
    fresh_legend,
    in_window,
    last_reported,
    plural,
    question_table,
    relative,
    site_link,
    sort_questions,
)

#: File stem → how many days back from the snapshot date it reaches.
WINDOWS: tuple[tuple[str, int], ...] = (
    ("thirty-days", 30),
    ("three-months", 90),
    ("six-months", 180),
)

WINDOW_LABELS = {"thirty-days": "last 30 days", "three-months": "last 3 months", "six-months": "last 6 months"}

#: The columns of every per-company CSV. New ones go at the end, so a script
#: that reads the old ones by position keeps working.
CSV_HEADER = (
    "Title", "Format", "Difficulty", "Round", "Level", "Companies Reporting", "Reports", "Last Reported", "Link",
    "Role", "Companies",
)

#: The columns of the page's table. One that nothing fills is left out: on a
#: phone it is only noise.
COLUMNS = ("Question", "Last reported", "Round", "Format", "Difficulty", "Level", "Role", "Also reported at")
ALWAYS = ("Question", "Last reported")

#: Rows shown in a company's README table. Past this the page says so and
#: points at ``all.csv``, which has no cap. It keeps the page far under the
#: byte budget without paginating, so a company's page never changes address.
TABLE_MAX_ROWS = 500


def render_company_csv(rows: Sequence[Question], whole: dict[str, Question]) -> str:
    """One CSV, in the order given. Always has its header row, even when empty.

    ``rows`` are the questions as the company asked them, ``whole`` the same
    questions as everyone did, by slug.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_HEADER)
    for q in rows:
        companies = whole[q.slug].companies
        writer.writerow(
            csv_cell(value)
            for value in [
                q.title,
                FORMATS[q.format],
                DIFFICULTY_LABELS.get(q.difficulty or "", ""),
                "; ".join(ROUNDS[round_] for round_ in q.rounds),
                "; ".join(LEVELS[level] for level in q.levels),
                len(companies),
                "" if q.report_count is None else q.report_count,
                last_reported(q),
                q.url,
                "; ".join(q.roles),
                "; ".join(name for _key, name in companies),
            ]
        )
    return buffer.getvalue()


def render_company_readme(
    *,
    key: str,
    name: str,
    rows: Sequence[Question],
    whole: dict[str, Question],
    window_counts: dict[str, int],
    pages: dict[str, str],
    today: date,
    footer: str,
    attributed: bool = True,
) -> str:
    """``companies/<key>/README.md``. ``rows`` is already newest first,
    ``pages`` maps a question's slug to its page in this repository, if any, and
    ``attributed`` is :attr:`catalog.Catalog.attributed`."""
    path = f"companies/{key}/README.md"

    def link(q: Question) -> str:
        return relative(pages[q.slug], path) if q.slug in pages else site_link(q.url)

    cells = {
        **CELLS,
        "Question": lambda q, path: f"[{escape_cell(q.title)}]({link(q)})",
        "Also reported at": lambda q, path: company_links([c for c in whole[q.slug].companies if c[0] != key], path),
    }
    shown = rows[:TABLE_MAX_ROWS]
    columns = [c for c in COLUMNS if c in ALWAYS or any(cells[c](q, path) for q in shown)]
    files = " · ".join(
        [f"[{WINDOW_LABELS[stem]}]({stem}.csv) ({window_counts[stem]:,})" for stem, _ in WINDOWS]
        + [f"[all](all.csv) ({len(rows):,})"]
    )
    lines = [
        GENERATED_NOTICE,
        "",
        f"# {escape_cell(name)} interview questions",
        "",
        f"{plural(len(rows), 'question')} reported at {escape_cell(name)}, most recently reported first."
        + ("" if attributed else " The round and the month can come from another company that asked the same question."),
        "",
        f"CSV: {files}",
        "",
        "[All companies](../../README.md) · [Newest across all companies](../../latest/README.md)",
        "",
    ]
    if len(rows) > len(shown):
        lines += [
            f"Showing the {len(shown):,} most recently reported of {len(rows):,}. [all.csv](all.csv) has every row.",
            "",
        ]
    if marks := fresh_legend(rows, today):
        lines += [marks, ""]
    lines += [question_table(shown, columns, path, cells, today), "", footer]
    return "\n".join(lines)


def moved_page(key: str, name: str) -> str:
    """What stays at the address a company's folder had before."""
    return "\n".join(
        [
            GENERATED_NOTICE,
            "",
            f"# {escape_cell(name)} interview questions",
            "",
            f"This page is now at [companies/{key}](../{key}/README.md).",
            "",
        ]
    )


def company_files(
    *,
    key: str,
    name: str,
    questions: Sequence[Question],
    pages: dict[str, str],
    today: date,
    footer: str,
    attributed: bool = True,
) -> dict[str, str]:
    """The five files of one company folder. ``questions`` are the ones it asked."""
    whole = {q.slug: q for q in questions}
    rows = sort_questions(q.reported_by(key) for q in questions)
    windows = {stem: [q for q in rows if in_window(q, today, days)] for stem, days in WINDOWS}
    files = {f"companies/{key}/{stem}.csv": render_company_csv(inside, whole) for stem, inside in windows.items()}
    files[f"companies/{key}/all.csv"] = render_company_csv(rows, whole)
    files[f"companies/{key}/README.md"] = render_company_readme(
        key=key,
        name=name,
        rows=rows,
        whole=whole,
        window_counts={stem: len(inside) for stem, inside in windows.items()},
        pages=pages,
        today=today,
        footer=footer,
        attributed=attributed,
    )
    return files
