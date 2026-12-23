#!/usr/bin/env python3
"""Assemble every generated file from one catalog snapshot.

Pure: takes records and a date, returns a path → contents map. Nothing here
touches the network or the filesystem, which is what lets the test suite render
the whole repository from a fixture and compare bytes.

    README.md                      landing page, from readme-template.md
    latest/README.md, page-N.md    everything reported in the past year, newest first
    rounds/, formats/, levels/, roles/   the same table for one round, format, level or role
    companies/<key>/README.md      the company's questions as one table
    companies/<key>/*.csv          the same rows by recency (see company.py)
    companies/<old key>/README.md  where a renamed folder went
    questions/...                  statements of the allowlisted questions (content.py)
    data/questions.{csv,jsonl}     the whole bank, one row per question
    data/paths.json                the folder each published question was given
"""

from __future__ import annotations

import json
from datetime import date
from typing import Sequence

from catalog import Catalog, Question
from company import WINDOWS, company_files, moved_page
from content import footer, render_content
from labels import MOVED_FOLDERS, company_key
from render import (
    GITHUB_RENDER_LIMIT,
    PAGE_MAX_BYTES,
    RenderResult,
    in_window,
    inject,
    render_csv,
    render_jsonl,
    sort_questions,
)
from season import (
    ai_coding_block,
    columns_block,
    companies_block,
    cut_files,
    cuts,
    latest_files,
    nav_block,
    recent_block,
    recently_reported,
    stats_line,
    title_line,
)


def group_by_company(questions: Sequence[Question]) -> dict[str, tuple[str, list[Question]]]:
    """Company slug → (display name, its questions).

    A question reported at several employers appears under each of them, so the
    per-company counts sum to MORE than the size of the bank.
    """
    groups: dict[str, tuple[str, list[Question]]] = {}
    for question in questions:
        for key, name in question.companies:
            groups.setdefault(key, (name, []))[1].append(question)
    return groups


def build(
    catalog: Catalog,
    readme_template: str,
    today: date,
    paths: dict[str, str] | None = None,
) -> RenderResult:
    """Every generated file. ``paths`` is the committed ``data/paths.json``: the
    folder each published question was given, which must not move."""
    # A report dated after today is a data-entry error on the site, not a reason
    # to publish nothing: the date is dropped here, once, and the question is
    # named in the run summary, where an operator sees it.
    future_dated = [q.slug for q in catalog.questions if q.seen and q.seen > today]
    ordered = sort_questions(q.as_of(today) for q in catalog.questions)
    by_company = group_by_company(ordered)

    # ── question pages ───────────────────────────────────────────────────────
    # First, because a company row links at a question's page here when it has
    # one. The path registry is an output as well as an input: a question
    # published for the first time is given its folder here, and keeps it.
    files, registry, pages, content_stats = render_content(
        questions=ordered,
        homes=frozenset(by_company),
        content=catalog.content,
        registry=dict(paths or {}),
    )
    files["data/paths.json"] = json.dumps(registry, indent=1, sort_keys=True, ensure_ascii=False) + "\n"

    # ── company folders ──────────────────────────────────────────────────────
    for key, (name, rows) in by_company.items():
        end = footer(f"companies/{key}/README.md")
        files.update(
            company_files(
                key=key, name=name, questions=rows, pages=pages, today=today, footer=end, attributed=catalog.attributed
            )
        )
    for old in MOVED_FOLDERS:
        if (key := company_key(old)) in by_company:
            files[f"companies/{old}/README.md"] = moved_page(key, by_company[key][0])

    # ── the whole bank ───────────────────────────────────────────────────────
    files["data/questions.jsonl"] = render_jsonl(ordered)
    files["data/questions.csv"] = render_csv(ordered)

    # ── the lists across companies ───────────────────────────────────────────
    lists = cuts(ordered)
    files.update(latest_files(ordered, today))
    files.update(cut_files(lists, today, catalog.attributed))

    # ── README ───────────────────────────────────────────────────────────────
    at_company = {key: (name, [q.reported_by(key) for q in rows]) for key, (name, rows) in by_company.items()}
    readme = readme_template
    for marker, block in (
        ("gen:title", title_line(today)),
        ("gen:stats", stats_line(ordered, len(by_company), today)),
        ("gen:nav", nav_block(lists, at_company)),
        ("gen:companies", companies_block(at_company, today)),
        ("gen:recent", recent_block(ordered, today)),
        ("gen:ai-coding", ai_coding_block(ordered, today)),
        ("gen:columns", columns_block(catalog.attributed)),
    ):
        readme = inject(readme, marker, block)
    files["README.md"] = readme

    stats = {
        **{f"content_{k}": v for k, v in content_stats.items()},
        "content_configured": catalog.content is not None,
        "attributed": catalog.attributed,
        "future_dated": future_dated,
        "questions": len(ordered),
        "companies": len(by_company),
        "undated": sum(1 for q in ordered if q.seen is None),
        "reported_past_year": len(recently_reported(ordered, today)),
        "windows": {stem: sum(1 for q in ordered if in_window(q, today, days)) for stem, days in WINDOWS},
        "files": len(files),
        "readme_bytes": len(files["README.md"].encode("utf-8")),
        "largest_page": max(
            ((len(content.encode("utf-8")), path) for path, content in files.items() if path.endswith(".md")),
            default=(0, ""),
        ),
    }
    return RenderResult(files=files, stats=stats)


def check_budgets(result: RenderResult) -> list[str]:
    """The byte budget of every page, checked before anything is written.

    A sync that silently produced an oversized page would publish something
    GitHub refuses to finish rendering, on a schedule, at an hour nobody is
    watching. So this fails the run instead: a stale repository is recoverable
    and a truncated one looks, to a visitor, exactly like a broken one.
    """
    problems: list[str] = []
    for path, content in sorted(result.files.items()):
        size = len(content.encode("utf-8"))
        if path.endswith(".md") and size > PAGE_MAX_BYTES:
            problems.append(
                f"{path} is {size:,} bytes, over the {PAGE_MAX_BYTES:,}-byte page budget (GitHub stops rendering at "
                f"{GITHUB_RENDER_LIMIT:,}). Lower the row caps in company.py or season.py."
            )
    return problems
