#!/usr/bin/env python3
"""The lists that run across every company.

The company folders answer "what does this company ask". This module answers
the other questions a candidate arrives with: what is being asked right now, in
my round, at my level, for my role. It renders:

  * the README's generated blocks: the title, the stats line, the navigation,
    the company table, *Recently reported*, *AI coding rounds*;
  * ``latest/README.md`` (+ ``latest/page-N.md``): every question reported in
    the past year, newest first;
  * ``rounds/``, ``formats/``, ``levels/`` and ``roles/``: the same table for
    one round, format, level or role (:func:`cuts`).

Rules it holds, on top of the ones in ``render.py``:

  * **Titles, metadata and links only.** Every title links to the question's
    page on the site, never to a statement here: these lists cover the whole
    bank, and most of the bank is not published in this repository.
  * **The day a row entered the bank is never printed.** It says when we
    imported a question, not when anybody was asked it.
  * **A window with nothing in it says so.** No row is promoted to fill it.

Pure: records and a date in, text out.
"""

from __future__ import annotations

from datetime import date
from typing import Sequence

from catalog import Question
from labels import FORMATS, LEVELS, ROUNDS, slugify
from render import (
    GENERATED_NOTICE,
    escape_cell,
    fresh_legend,
    in_window,
    last_reported,
    plural,
    question_table,
    readable_date,
    relative,
    sort_questions,
    table,
)

OA_REPO = "https://github.com/kevin-2023-code/Tech-OA-Questions"

#: Rows in the README's *Recently reported* table. The full list is ``latest/``.
README_RECENT_ROWS = 200
#: Rows in the README's *AI coding rounds* table.
README_AI_CODING_ROWS = 10
#: Companies named above the fold; the rest are one click away.
TOP_COMPANIES = 15
#: The "reported lately" window. Ninety days rather than thirty because many
#: reports carry a month and no day, and a month counts from its first: a
#: thirty-day window would leave out most of last month's reports.
REPORTED_DAYS = 90
#: ``latest/`` lists questions reported within this many days, this many a page.
LATEST_DAYS = 365
LATEST_PAGE_ROWS = 400
#: Rows on one round, format, level or role page; ``data/questions.csv`` has the rest.
CUT_PAGE_ROWS = 500
#: A role with fewer questions than this is in the data, not in the navigation.
ROLE_PAGE_MIN = 25
#: The catalog's role groups stand in for a missing role title. A page of the
#: few questions that have only the group would pass for the whole group.
BROAD_ROLES = frozenset({"Software", "Data & AI", "Product & Design", "Hardware & Engineering"})

AI_CODING = "ai-coding"

LIST_COLUMNS = ("Company", "Question", "Last reported", "Round", "Format", "Level")


def season_name(today: date) -> str:
    """The recruiting seasons a snapshot serves: this year's and next year's.

    A question reported in autumn 2026 is prep for a 2026 start and a 2027 one,
    so the title names both and rolls over with the calendar year.
    """
    return f"{today.year} & {today.year + 1}"


def title_line(today: date) -> str:
    return f"# {season_name(today)} Tech Interview & OA Questions"


def stats_line(questions: Sequence[Question], companies: int, today: date) -> str:
    """The dated line the README opens with. Every number is counted from the
    snapshot the tables below it were rendered from, on the date it names."""
    reported = sum(1 for q in questions if in_window(q, today, REPORTED_DAYS))
    return (
        f"**{plural(len(questions), 'question')} from {plural(companies, 'company', 'companies')} · "
        f"{reported:,} reported in the last {REPORTED_DAYS} days · "
        f"updated {readable_date(today.isoformat())}**"
    )


# ── one round, format, level or role ─────────────────────────────────────────

Cut = tuple[str, str, list[Question]]


def cuts(questions: Sequence[Question]) -> dict[str, list[Cut]]:
    """``{directory: [(page name, label, rows)]}``, in the order the navigation
    lists them. A round's rows are the questions as that round asked them: its
    companies, its dates."""
    by_role: dict[str, list[Question]] = {}
    for q in questions:
        for role in q.roles:
            by_role.setdefault(role, []).append(q)
    roles = [
        (slugify(role), role, rows)
        for role, rows in by_role.items()
        if role not in BROAD_ROLES and len(rows) >= ROLE_PAGE_MIN
    ]
    pages = {
        "rounds": [
            (key, label, [q.reported_in(key) for q in questions if key in q.rounds]) for key, label in ROUNDS.items()
        ],
        "formats": [(key, label, [q for q in questions if q.format == key]) for key, label in FORMATS.items()],
        "levels": [(slugify(label), label, [q for q in questions if key in q.levels]) for key, label in LEVELS.items()],
        "roles": sorted(roles, key=lambda cut: (-len(cut[2]), cut[1])),
    }
    return {directory: [cut for cut in found if cut[2]] for directory, found in pages.items()}


#: The columns that still tell the rows of a page apart.
CUT_COLUMNS = {
    "rounds": ("Company", "Question", "Last reported", "Format", "Level"),
    "formats": ("Company", "Question", "Last reported", "Round", "Difficulty", "Level"),
    "levels": ("Company", "Question", "Last reported", "Round", "Format"),
    "roles": LIST_COLUMNS,
}

#: Pages whose title is not "<label> interview questions".
CUT_TITLES = {"rounds/oa.md": "OA questions", "levels/mid.md": "Mid-level interview questions"}

#: Written questions had one page until each kind got its own.
WRITTEN_PAGE = "formats/blog.md"
WRITTEN = (
    "debugging", "probability", "statistics", "machine-learning", "cs-fundamentals", "product-case", "behavioral",
    "concept",
)


def legend(questions: Sequence[Question], today: date) -> list[str]:
    """The legend of the marks as the lines of a page, or nothing."""
    text = fresh_legend(questions, today)
    return [text, ""] if text else []


def cut_files(pages: dict[str, list[Cut]], today: date, attributed: bool = True) -> dict[str, str]:
    """``rounds/``, ``formats/``, ``levels/`` and ``roles/``. ``attributed`` is
    :attr:`catalog.Catalog.attributed`."""
    files: dict[str, str] = {}
    for directory, found in pages.items():
        for name, label, unsorted in found:
            path = f"{directory}/{name}.md"
            rows = sort_questions(unsorted)
            shown = rows[:CUT_PAGE_ROWS]
            columns = [c for c in CUT_COLUMNS[directory] if c != "Difficulty" or any(q.difficulty for q in shown)]
            lines = [
                GENERATED_NOTICE,
                "",
                f"# {CUT_TITLES.get(path, f'{label} interview questions')}",
                "",
                f"{plural(len(rows), 'question')}, most recently reported first."
                + (" The company and the month can come from another round." if directory == "rounds" and not attributed else ""),
                "",
                "[Home](../README.md) · [Newest across all questions](../latest/README.md)",
                "",
            ]
            if path == "rounds/oa.md":
                lines += [f"Online assessments only, with the platform: [Tech-OA-Questions]({OA_REPO}).", ""]
            if len(rows) > len(shown):
                lines += [
                    f"Showing the {len(shown):,} most recently reported of {len(rows):,}. "
                    "[data/questions.csv](../data/questions.csv) has every row.",
                    "",
                ]
            lines += [*legend(rows, today), question_table(shown, columns, path, today=today), ""]
            files[path] = "\n".join(lines)
    written = [cut for cut in pages["formats"] if cut[0] in WRITTEN]
    files[WRITTEN_PAGE] = "\n".join(
        [
            GENERATED_NOTICE,
            "",
            "# Interview questions answered in writing",
            "",
            "Each kind has its own page:",
            "",
            *(f"- [{label}]({name}.md): {plural(len(rows), 'question')}" for name, label, rows in written),
            "",
            "[Home](../README.md)",
            "",
        ]
    )
    return files


# ── the README's blocks ──────────────────────────────────────────────────────

Companies = dict[str, tuple[str, list[Question]]]


def busiest(by_company: Companies) -> list[str]:
    return sorted(by_company, key=lambda key: (-len(by_company[key][1]), by_company[key][0].casefold(), key))


def nav_block(pages: dict[str, list[Cut]], by_company: Companies) -> str:
    """One line per way in, with the number of questions behind each link."""
    top = busiest(by_company)[:TOP_COMPANIES]
    lines = {"Company": [(f"companies/{key}/README.md", *by_company[key]) for key in top]}
    for title, directory in (("Round", "rounds"), ("Format", "formats"), ("Level", "levels"), ("Role", "roles")):
        lines[title] = [(f"{directory}/{name}.md", label, rows) for name, label, rows in pages[directory]]
    return "\n\n".join(
        f"**{title}:** " + " · ".join(f"[{escape_cell(label)}]({path}) {len(rows):,}" for path, label, rows in links)
        for title, links in lines.items()
    )


def companies_block(by_company: Companies, today: date) -> str:
    """Every company with its counts, busiest first, folded so the page stays
    short. ``by_company`` holds each question as that company asked it."""
    headers = ["Company", "Questions", f"Reported in last {REPORTED_DAYS} days", "Last reported"]
    rows = []
    for key in busiest(by_company):
        name, questions = by_company[key]
        rows.append(
            [
                f"[{escape_cell(name)}](companies/{key}/README.md)",
                f"{len(questions):,}",
                f"{sum(1 for q in questions if in_window(q, today, REPORTED_DAYS)):,}",
                readable_date(last_reported(sort_questions(questions)[0])) or "—",
            ]
        )
    return "\n".join(
        [
            "<details>",
            f"<summary><b>All {len(rows):,} companies</b></summary>",
            "",
            table(headers, [":--", "--:", "--:", ":--"], rows),
            "",
            "</details>",
        ]
    )


def recently_reported(ordered: Sequence[Question], today: date) -> list[Question]:
    return [q for q in ordered if in_window(q, today, LATEST_DAYS)]


def recent_block(ordered: Sequence[Question], today: date) -> str:
    recent = recently_reported(ordered, today)
    if not recent:
        return f"No question has a reported date in the {LATEST_DAYS} days to {today.isoformat()}."
    shown = recent[:README_RECENT_ROWS]
    return "\n".join(
        [
            f"The {len(shown):,} most recently reported. [All {len(recent):,} from the past 12 months](latest/README.md).",
            "",
            *legend(recent, today),
            question_table(shown, LIST_COLUMNS, "README.md", today=today),
        ]
    )


def ai_coding_block(ordered: Sequence[Question], today: date) -> str:
    rows = [q for q in ordered if q.format == AI_CODING]
    if not rows:
        return "No AI coding question is in this snapshot."
    recent = sum(1 for q in rows if in_window(q, today, REPORTED_DAYS))
    columns = ("Company", "Question", "Last reported", "Round", "Level")
    return "\n".join(
        [
            f"{plural(len(rows), 'question')} from rounds where the candidate works with an AI assistant in a real "
            f"repository; {recent:,} reported in the last {REPORTED_DAYS} days. [All of them](formats/{AI_CODING}.md).",
            "",
            question_table(rows[:README_AI_CODING_ROWS], columns, "README.md", today=today),
        ]
    )


#: What the README says of the two columns that depend on the catalog: whether
#: it records each company's own reports, or one round and month per question.
COLUMN_NOTES = {
    True: (
        "where it was asked. A company's page shows the rounds of that company.",
        "the date of the most recent report. A company's page shows the date at that company.",
    ),
    False: (
        "where it was asked, at any of its companies.",
        "the month of the most recent report, at any of its companies.",
    ),
}


def columns_block(attributed: bool) -> str:
    round_note, date_note = COLUMN_NOTES[attributed]
    return "\n".join(
        [
            "- **Company**: every company that asked the question, most recent first.",
            "- **Question**: the title, linked to the question's page.",
            f"- **Last reported**: {date_note} A date without a day means only the month is known.",
            f"- **Round**: {round_note}",
            f"- **Format**: {', '.join(FORMATS.values())}.",
            "- **Level**: the levels it was reported at. Mid is L4, E4 or SDE II.",
            "",
            "`—` means not known.",
        ]
    )


# ── latest/ ──────────────────────────────────────────────────────────────────


def _latest_path(page: int) -> str:
    return "latest/README.md" if page == 1 else f"latest/page-{page}.md"


def latest_files(ordered: Sequence[Question], today: date) -> dict[str, str]:
    """``latest/``: every question reported in the past year, newest first, paged."""
    recent = recently_reported(ordered, today)
    pages = [recent[i : i + LATEST_PAGE_ROWS] for i in range(0, len(recent), LATEST_PAGE_ROWS)] or [[]]
    files: dict[str, str] = {}
    for number, rows in enumerate(pages, start=1):
        path = _latest_path(number)
        nav = [f"Page {number} of {len(pages)}"]
        if number > 1:
            nav.insert(0, f"[← Newer]({relative(_latest_path(number - 1), path)})")
        if number < len(pages):
            nav.append(f"[Older →]({relative(_latest_path(number + 1), path)})")
        lines = [
            GENERATED_NOTICE,
            "",
            "# Recently reported interview questions",
            "",
            f"{plural(len(recent), 'question')} reported in the {LATEST_DAYS} days to {readable_date(today.isoformat())}, "
            "newest first. A date without a day means only the month is known.",
            "",
            "[Home](../README.md)",
            "",
            # Counted over the whole list, and only where a row carries a mark.
            *(legend(recent, today) if legend(rows, today) else []),
            " · ".join(nav),
            "",
            question_table(rows, LIST_COLUMNS, path, today=today) if rows else "Nothing in this window.",
            "",
            " · ".join(nav),
            "",
        ]
        files[path] = "\n".join(lines)
    return files
