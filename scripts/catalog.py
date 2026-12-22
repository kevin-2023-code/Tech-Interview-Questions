#!/usr/bin/env python3
"""Read TrueInterview's public catalog API into plain Python records.

This module is the ONLY thing in the repository that talks to the network, and
it reads exactly one thing: the public, documented, read-only API at
``/api/v1`` (spec: https://trueinterview.io/openapi.json). That API publishes
metadata and never bodies — a title, a company, a format, a difficulty, a
sighting month, a URL.

The one exception: the statements and hints of the questions listed in
``scripts/common_questions.txt`` — well-known classics and questions already
public elsewhere — read from ``/api/cron/content-export`` behind the
``CONTENT_EXPORT_SECRET`` Actions secret. Everything else in that export is
discarded on arrival (:func:`common_only`), guides included. With the secret
unset the export is not read and every page is index-only.

Two properties the rest of the pipeline relies on:

  * **A read that failed is never an empty catalog.** Every failure raises
    :class:`CatalogError`. A sync that quietly rendered zero questions would
    commit an empty repository over a good one, and the hourly schedule means
    nobody would see it happen.
  * **Records are plain and total.** Every field a renderer reads exists on
    every record, with ``None`` where the catalog genuinely does not know —
    never a zero, never a guess. A report with no recorded date in particular
    has ``seen=None``, and that is a different fact from "seen a long time ago".
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

from labels import COMPANY_LABELS, LEVELS, ROUNDS, company_key, company_label, display_name, question_format

DEFAULT_BASE_URL = "https://trueinterview.io"

# `/api/v1/questions` caps `limit` at 50 (API_MAX_LIMIT in the site's OpenAPI
# document). Asking for more is not an error there — it is silently clamped —
# so requesting exactly the cap keeps the page count honest.
PAGE_LIMIT = 50

# The published quota is 240 requests per 60s window (`RateLimit-Policy`). The
# whole catalog is ~155 pages; with the pause plus each request's own time a
# sync stays well under 240 a minute, so it paces itself instead of discovering
# the limit by hitting it.
REQUEST_PAUSE_SECONDS = 0.2

# A transient failure on any one read (a 503 while the site deploys, a dropped
# connection) used to fail the whole hourly sync: twice between 2026-11-24 and
# 2026-12-07, at page 153 and on the content export. A 429, a 5xx or a broken
# connection is tried again, up to RETRIES reads in all with a doubling pause;
# any other 4xx is a bug here (a refused parameter, a wrong secret) and is
# raised at once, because retrying would only hide it. Tech-OA-Questions'
# reader retries the same way.
RETRIES = 3
RETRY_BACKOFF_SECONDS = 1.0

# A runaway `hasMore` (or a catalog that grows past anything we planned for)
# must stop the sync rather than page forever inside a scheduled job.
MAX_PAGES = 400

USER_AGENT = "trueinterview-question-bank-sync/1 (+https://github.com/kevin-2023-code/Tech-Interview-Questions)"


class CatalogError(RuntimeError):
    """The catalog could not be read. Never raised for a legitimately empty page."""


def parse_catalog_date(value: str | None) -> tuple[date | None, bool]:
    """Parse a catalog date into ``(date, month_only)``.

    A month-only value resolves to the FIRST of that month, so it can only ever
    under-claim recency. Anything unparseable, an out-of-range month or day
    included, is ``None``: a date we could not read is not a date.
    """
    if not isinstance(value, str) or not value:
        return None, False
    text = value.strip()
    try:
        if len(text) >= 10 and text[4] == "-" and text[7] == "-":
            return date.fromisoformat(text[:10]), False
        if len(text) == 7 and text[4] == "-":
            return date(int(text[:4]), int(text[5:7]), 1), True
    except (ValueError, IndexError):
        return None, False
    return None, False


@dataclass(frozen=True)
class Report:
    """The most recent report that one company asked a question in one round."""

    key: str            # the company's folder name; "" when no company is on record
    name: str           # its display name
    round: str | None   # one of labels.ROUNDS; None: no report names the round
    seen: date | None
    month_only: bool

    @property
    def recency(self) -> tuple:
        """Sorts later months higher and, within a month, a known day above none."""
        return () if self.seen is None else (self.seen.year, self.seen.month, not self.month_only, self.seen.day)


@dataclass(frozen=True)
class Question:
    """One practice question, as the public API publishes it.

    Companies, rounds and dates are all read off ``reports``, so a page that
    keeps only one company's reports, or one round's, shows that company's
    rounds and that round's date, never the question's as a whole.
    """

    slug: str
    number: int
    title: str
    type: str                     # the site's own type; it is the folder of the question's page here
    format: str                   # a key of labels.FORMATS
    difficulty: str | None
    reports: tuple[Report, ...]   # at least one per company that asked it, newest first
    topics: tuple[str, ...]
    tags: tuple[str, ...]
    levels: tuple[str, ...]       # keys of labels.LEVELS; empty when unclassified, which is not "every level"
    roles: tuple[str, ...]
    has_solution: bool
    access_tier: str
    url: str
    added_at: str | None          # when it entered the bank: a fact about us, never printed as a report date
    report_count: int | None      # the site's counter of write-ups naming it; None is unknown, never zero

    @property
    def companies(self) -> tuple[tuple[str, str], ...]:
        """``(key, name)`` of every company that asked it, most recent first."""
        return tuple({r.key: r.name for r in self.reports if r.key}.items())

    @property
    def rounds(self) -> tuple[str, ...]:
        named = {r.round for r in self.reports}
        return tuple(round_ for round_ in ROUNDS if round_ in named)

    @property
    def seen(self) -> date | None:
        return self.reports[0].seen if self.reports else None

    @property
    def month_only(self) -> bool:
        return bool(self.reports) and self.reports[0].month_only

    def reported_by(self, company: str) -> "Question":
        """The question as one company asked it: its rounds, its date."""
        return replace(self, reports=tuple(r for r in self.reports if r.key == company))

    def reported_in(self, round_: str) -> "Question":
        """The question as asked in one round: the companies and the date of it."""
        return replace(self, reports=tuple(r for r in self.reports if r.round == round_))

    def as_of(self, today: date) -> "Question":
        """Without the dates after ``today``: a typo upstream, not a sighting."""
        if self.seen is None or self.seen <= today:
            return self
        reports = (replace(r, seen=None, month_only=False) if r.seen and r.seen > today else r for r in self.reports)
        return replace(self, reports=tuple(sorted(reports, key=lambda r: r.recency, reverse=True)))


# ── who asked it, in which round, and when ───────────────────────────────────

#: A day this many questions share is the day records were edited in bulk, not a
#: day candidates reported them. Counted over the whole catalog, where the
#: busiest real day stays well under it.
BATCH_DAY_MIN = 60


def batch_days(rows: list[dict[str, Any]]) -> frozenset[date]:
    """The days in ``reported`` that cannot be sightings."""
    counts: Counter[date] = Counter()
    for row in rows:
        day, month_only = parse_catalog_date(row.get("reported"))
        if day and not month_only:
            counts[day] += 1
    return frozenset(day for day, n in counts.items() if n >= BATCH_DAY_MIN)


def last_month(row: dict[str, Any], batch: frozenset[date]) -> date | None:
    """The month of the most recent report, from the question's own two fields.

    ``reported`` can name a day, but it may be the day a record was edited and
    nothing in the row tells the two apart, so no day is ever taken from it. A
    batch day is dropped together with the month it put into ``lastReported``.
    """
    day, month_only = parse_catalog_date(row.get("reported"))
    last, _ = parse_catalog_date(row.get("lastReported"))
    if day and not month_only and day in batch:
        if last and last <= day.replace(day=1):
            last = None
        day = None
    return max((d.replace(day=1) for d in (day, last) if d), default=None)


#: The catalog says who asked what in which round once this share of the
#: questions with a reported round do. Below it the field is still being filled
#: in, or half of the pages come from a cache older than it.
ATTRIBUTED_MIN = 0.9


def is_attributed(rows: list[dict[str, Any]]) -> bool:
    reported = [r for r in rows if r.get("rounds") and r.get("roundsSource") != "derived"]
    return bool(reported) and sum(bool(r.get("companyReports")) for r in reported) >= ATTRIBUTED_MIN * len(reported)


def parse_reports(
    row: dict[str, Any], labels: dict[str, str], attributed: bool, batch: frozenset[date]
) -> tuple[Report, ...]:
    """Every company that asked the question, with its rounds and dates.

    ``attributed``: from ``companyReports``, one entry per company and round. A
    company listed without one asked it in a round and month nobody named.
    Otherwise the question's rounds and month stand for each of its companies.
    Two spellings of one employer share a folder and keep the newer date.
    """
    names: dict[str, str] = {}
    for raw in (row.get("company"), *(row.get("companies") or [])):
        if isinstance(raw, str) and (key := company_key(raw, labels)):
            names.setdefault(key, display_name(key, company_label(raw, labels)))
    if not names:
        # No company on record: the question's own rounds and month still stand.
        names, attributed = {"": ""}, False
    found: dict[tuple[str, str | None], Report] = {}
    if attributed:
        for entry in row.get("companyReports") or []:
            raw = entry.get("company") if isinstance(entry, dict) else None
            key = company_key(raw, labels) if isinstance(raw, str) else ""
            if key not in names:
                continue
            round_ = entry.get("round") if entry.get("round") in ROUNDS else None
            report = Report(key, names[key], round_, *parse_catalog_date(entry.get("lastReported")))
            known = found.get((key, round_))
            if known is None or report.recency > known.recency:
                found[key, round_] = report
        for key in names.keys() - {key for key, _ in found}:
            found[key, None] = Report(key, names[key], None, None, False)
    else:
        month = last_month(row, batch)
        rounds = [r for r in ROUNDS if r in (row.get("rounds") or [])] or [None]
        found = {(key, r): Report(key, name, r, month, month is not None) for key, name in names.items() for r in rounds}
    # Among equals the catalog's own order, which puts the primary company first.
    company_rank, round_rank = {key: n for n, key in enumerate(names)}, {r: n for n, r in enumerate((*ROUNDS, None))}
    ranked = sorted(found.values(), key=lambda r: (company_rank[r.key], round_rank[r.round]))
    return tuple(sorted(ranked, key=lambda r: r.recency, reverse=True))


@dataclass(frozen=True)
class QuestionBody:
    """A free question's statement and hints, as the site's export hands them over."""

    slug: str
    type: str
    content_md: str
    hints: tuple[str, ...]


@dataclass(frozen=True)
class Content:
    """The published statements, keyed by catalog slug.

    ``dropped`` counts bodies the export sent that are never rendered: a slug
    the question list does not carry or does not mark free, and every article
    (guides are read on the site). The count is printed so a disagreement
    between the two endpoints is seen rather than silently resolved.
    """

    questions: dict[str, QuestionBody]
    dropped: int = 0


def _str_list(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item.strip() for item in value if isinstance(item, str) and item.strip())


def question_from_payload(
    item: dict[str, Any],
    labels: dict[str, str] | None = None,
    attributed: bool = False,
    batch: frozenset[date] = frozenset(),
) -> Question:
    """Build a :class:`Question` from one API object, refusing a malformed row.

    Strict on the three fields every page is keyed on (slug, title, url) and
    forgiving everywhere else, because a missing difficulty is a fact the
    catalog is allowed not to know while a missing slug means the payload is not
    what this script was written against.
    """
    slug = item.get("slug")
    title = item.get("title")
    url = item.get("url")
    if not isinstance(slug, str) or not slug.strip():
        raise CatalogError(f"catalog row has no slug: {item!r:.200}")
    if not isinstance(title, str) or not title.strip():
        raise CatalogError(f"catalog row {slug} has no title")
    if not isinstance(url, str) or not url.startswith("https://"):
        raise CatalogError(f"catalog row {slug} has no absolute url")

    difficulty = item.get("difficulty")
    if difficulty is not None and difficulty not in ("easy", "medium", "hard"):
        raise CatalogError(f"catalog row {slug} has unsupported difficulty {difficulty!r}")

    if "companyReports" in item and item["companyReports"] is None:
        # The API could not read them. Rendering without would undo every
        # company's own rounds and dates until the next run.
        raise CatalogError(f"catalog row {slug} came without its company reports")

    report_count = item.get("reportCount")
    if isinstance(report_count, bool) or not isinstance(report_count, int) or report_count < 0:
        report_count = None
    added_at = item.get("addedAt") if isinstance(item.get("addedAt"), str) else None
    number = item.get("number")
    type_ = str(item.get("type") or "unknown")
    seniority = _str_list(item.get("seniority"))
    return Question(
        slug=slug.strip(),
        number=number if isinstance(number, int) else 0,
        title=" ".join(title.split()),
        type=type_,
        format=question_format(type_, str(item.get("typeLabel") or "")),
        difficulty=difficulty,
        reports=parse_reports(item, labels or {}, attributed, batch),
        topics=_str_list(item.get("topics")),
        tags=_str_list(item.get("tags")),
        levels=tuple(level for level in LEVELS if level in seniority),
        roles=_str_list(item.get("roleTitles")) or _str_list(item.get("roles")),
        has_solution=bool(item.get("hasSolution")),
        access_tier=str(item.get("accessTier") or "free"),
        url=url,
        added_at=added_at,
        report_count=report_count,
    )


def _read_json(request: urllib.request.Request, timeout: int) -> Any:
    """One JSON document, read again after a transient failure (see RETRIES)."""
    last: Exception | None = None
    for attempt in range(RETRIES):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            last = error
            if error.code != 429 and error.code < 500:
                break
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as error:
            last = error
        if attempt + 1 < RETRIES:
            time.sleep(RETRY_BACKOFF_SECONDS * 2**attempt)
    raise CatalogError(f"could not read {request.full_url}: {last}") from last


def _get_json(url: str, timeout: int) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    payload = _read_json(request, timeout)
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        # The API's documented failure envelope is `{ok: false, error: {...}}`.
        # Reporting its own message beats reporting "unexpected shape", because
        # the two cases an operator hits — an unconfigured catalog (503) and a
        # refused parameter (400) — say so there and nowhere else.
        detail = ""
        if isinstance(payload, dict):
            error_obj = payload.get("error")
            if isinstance(error_obj, dict):
                detail = f": {error_obj.get('code')} {error_obj.get('message')}"
        raise CatalogError(f"{url} did not answer ok{detail}")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise CatalogError(f"{url} answered ok with no data object")
    return data


def fetch_questions(base_url: str, *, timeout: int = 30) -> list[dict[str, Any]]:
    """Every practice question in the bank, as raw API objects.

    Pages until the API says there is no more. ``total`` is checked against what
    actually arrived: a truncated read that looked successful would silently
    delete rows from every generated page on the next commit, which is the one
    failure mode an hourly unattended job must not have.
    """
    rows: list[dict[str, Any]] = []
    page = 1
    total: int | None = None
    while page <= MAX_PAGES:
        data = _get_json(f"{base_url}/api/v1/questions?page={page}&limit={PAGE_LIMIT}", timeout)
        questions = data.get("questions")
        page_info = data.get("page")
        if not isinstance(questions, list) or not isinstance(page_info, dict):
            raise CatalogError("questions page is missing its questions or page object")
        if page_info.get("totalExact") is False:
            # The API says its total is only a floor (a search does that). The
            # sync never searches, so this is a read that was cut short.
            raise CatalogError(f"questions page {page} says its total is not exact")
        rows.extend(item for item in questions if isinstance(item, dict))
        if total is None and isinstance(page_info.get("total"), int):
            total = page_info["total"]
        if not page_info.get("hasMore"):
            break
        if not questions:
            raise CatalogError(f"questions page {page} was empty but claimed more")
        page += 1
        time.sleep(REQUEST_PAUSE_SECONDS)
    else:
        raise CatalogError(f"questions did not terminate within {MAX_PAGES} pages")

    if not rows:
        raise CatalogError("the catalog returned no questions at all")
    if total is not None and len(rows) != total:
        raise CatalogError(f"read {len(rows)} questions but the catalog reports {total}")
    return rows


def fetch_company_labels(base_url: str, *, timeout: int = 30) -> dict[str, str]:
    """Slug → display name for as many companies as the API will hand over.

    `/api/v1/companies` returns a single page capped at the API's own limit and
    takes no offset, so on a bank with more companies than that cap this is the
    BUSIEST ones and not all of them. That is why it seeds a map rather than
    being one: `labels.company_label` falls back to the site's own display rules
    for everything this does not cover. Treated as best-effort on purpose — a
    company list that could not be read costs nicer casing on the long tail, and
    must not cost the sync.
    """
    try:
        data = _get_json(f"{base_url}/api/v1/companies?limit={PAGE_LIMIT}", timeout)
    except CatalogError:
        return {}
    companies = data.get("companies")
    if not isinstance(companies, list):
        return {}
    labels: dict[str, str] = {}
    for entry in companies:
        if not isinstance(entry, dict):
            continue
        name, slug = entry.get("name"), entry.get("slug")
        if isinstance(name, str) and isinstance(slug, str) and name.strip() and slug.strip():
            labels[slug.strip()] = name.strip()
    return labels


def fetch_content(base_url: str, secret: str, *, timeout: int = 60) -> dict[str, Any]:
    """The question bodies from the site's export.

    Not the public API, and not its ``{ok, data}`` envelope: a plain JSON
    object ``{generatedAt, questions, articles}``. Every failure raises — the
    renderer prunes question pages that stop appearing, so an unreadable export
    must stop the sync rather than read as "nothing is free any more".
    """
    url = f"{base_url.rstrip('/')}/api/cron/content-export"
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json", "Authorization": f"Bearer {secret}"},
    )
    payload = _read_json(request, timeout)
    if not isinstance(payload, dict) or not isinstance(payload.get("questions"), list) or not isinstance(
        payload.get("articles"), list
    ):
        raise CatalogError(f"{url} did not answer with a content export")
    return payload


COMMON_QUESTIONS_FILE = Path(__file__).resolve().parent / "common_questions.txt"


def common_question_slugs(path: Path = COMMON_QUESTIONS_FILE) -> frozenset[str]:
    """The allowlist of questions whose statement may be published here."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return frozenset(line.strip() for line in lines if line.strip() and not line.startswith("#"))


def common_only(payload: dict[str, Any], allowed: frozenset[str]) -> dict[str, Any]:
    """The export, cut down to what this repository publishes.

    Only an allowlisted question keeps its body, and no article does: guides
    are read on the site. Applied to the export before anything else sees it,
    so a body that is not published is never rendered, counted or written to a
    snapshot either.
    """
    return {
        **payload,
        "questions": [q for q in payload["questions"] if isinstance(q, dict) and q.get("slug") in allowed],
        "articles": [],
    }


def fetch_catalog(base_url: str = DEFAULT_BASE_URL, *, timeout: int = 30) -> dict[str, Any]:
    """The whole snapshot this repository is rendered from."""
    base = base_url.rstrip("/")
    return {
        "source": base,
        "questions": fetch_questions(base, timeout=timeout),
        "companyLabels": fetch_company_labels(base, timeout=timeout),
        # Absent (None) is "not configured", which renders the index-only pages.
        # Configured, only the allowlisted questions' bodies are kept.
        "content": common_only(fetch_content(base, secret), common_question_slugs())
        if (secret := os.environ.get("CONTENT_EXPORT_SECRET"))
        else None,
    }


@dataclass(frozen=True)
class Catalog:
    """One validated snapshot."""

    questions: list[Question]
    #: The catalog says which company asked in which round. Otherwise a company
    #: is shown with the rounds and the month of the question as a whole.
    attributed: bool = False
    #: The published statements, or ``None`` when the export was not read.
    #: ``None`` renders the metadata-only pages; an empty :class:`Content` is a
    #: real answer ("nothing is published") and is treated as one.
    content: Content | None = None
    #: The question rows and company names exactly as the API sent them, for --snapshot-out.
    rows: list[dict[str, Any]] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)


def load_catalog(payload: Any) -> Catalog:
    """Validate a snapshot and turn it into records."""
    if not isinstance(payload, dict):
        raise CatalogError("catalog snapshot must be a JSON object")
    raw = payload.get("questions")
    if not isinstance(raw, list) or not raw:
        raise CatalogError("catalog snapshot has no questions array")
    sent = payload.get("companyLabels") if isinstance(payload.get("companyLabels"), dict) else {}
    # The API's names are title-cased slugs where the site has no label
    # ("Ebay"); a casing this repository knows better wins.
    labels = {str(k): v for k, v in sent.items() if isinstance(v, str) and str(k).lower() not in COMPANY_LABELS}
    rows = [item for item in raw if isinstance(item, dict)]
    attributed, batch = is_attributed(rows), batch_days(rows)
    questions = [question_from_payload(item, labels, attributed, batch) for item in rows]
    seen: set[str] = set()
    for question in questions:
        if question.slug in seen:
            raise CatalogError(f"catalog snapshot has duplicate slug {question.slug!r}")
        seen.add(question.slug)
    return Catalog(
        questions=questions,
        attributed=attributed,
        content=content_from_payload(payload.get("content"), questions),
        rows=rows,
        labels=sent,
    )


def content_from_payload(raw: Any, questions: list[Question]) -> Content | None:
    """Validate the export against the metadata it will be rendered beside.

    The second fence. The site already exports only free rows and
    :func:`common_only` keeps only the allowlisted ones; a body is kept here
    only if the public question list ALSO says that slug is free. Anything else
    is dropped and counted, and so is every article: no guide text is ever
    published here. A disagreement is resolved toward publishing less.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise CatalogError("content export must be a JSON object")
    raw_questions, raw_articles = raw.get("questions"), raw.get("articles")
    if not isinstance(raw_questions, list) or not isinstance(raw_articles, list):
        raise CatalogError("content export has no questions/articles arrays")
    free = {q.slug: q for q in questions if q.access_tier == "free"}
    bodies: dict[str, QuestionBody] = {}
    dropped = len(raw_articles)
    for item in raw_questions:
        if not isinstance(item, dict):
            raise CatalogError("content export has a malformed question")
        slug, text = item.get("slug"), item.get("contentMd")
        if not isinstance(slug, str) or not isinstance(text, str) or not text.strip():
            raise CatalogError(f"content export question {slug!r} has no body")
        meta = free.get(slug)
        if meta is None or item.get("type") != meta.type:
            dropped += 1
            continue
        bodies[slug] = QuestionBody(slug=slug, type=meta.type, content_md=text.strip(), hints=_str_list(item.get("hints")))
    return Content(questions=bodies, dropped=dropped)


def snapshot(catalog: Catalog, source: str) -> dict[str, Any]:
    """The snapshot a catalog was loaded from (for --snapshot-out), less any
    body that is not published."""
    return {
        "source": source,
        "companyLabels": catalog.labels,
        "content": None
        if catalog.content is None
        else {
            "questions": [
                {"slug": b.slug, "type": b.type, "contentMd": b.content_md, "hints": list(b.hints)}
                for b in sorted(catalog.content.questions.values(), key=lambda b: b.slug)
            ],
            "articles": [],
        },
        "questions": catalog.rows,
    }
