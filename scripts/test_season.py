#!/usr/bin/env python3
"""Tests for the lists across companies and the link checker. Standard library only; no network."""

from __future__ import annotations

import json
import re
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build import build, group_by_company  # noqa: E402
from catalog import load_catalog, question_from_payload  # noqa: E402
from check_links import check, classify, site_links  # noqa: E402
from company import company_files  # noqa: E402
from labels import FORMATS, LEVELS, ROUNDS  # noqa: E402
from render import COMPANIES_SHOWN, SITE_LINK_QUERY, fresh_legend, question_table, site_link  # noqa: E402
from season import (  # noqa: E402
    CUT_PAGE_ROWS,
    LATEST_PAGE_ROWS,
    LIST_COLUMNS,
    README_AI_CODING_ROWS,
    README_RECENT_ROWS,
    ROLE_PAGE_MIN,
    columns_block,
    companies_block,
    cut_files,
    cuts,
    latest_files,
    nav_block,
    recent_block,
    season_name,
    stats_line,
    title_line,
)
from sync import README_TEMPLATE  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "scripts" / "fixtures" / "catalog-sample.json"
TODAY = date(2026, 9, 11)


def said(last, company="Acme", round_=None):
    """One entry of the API's ``companyReports``."""
    return {"company": company, "round": round_, "lastReported": last}


def q(slug="q-1", *reports, **over):
    payload = {
        "slug": slug,
        "title": f"Question {slug}",
        "url": f"https://trueinterview.io/questions/{slug}",
        "type": "algorithm",
        "typeLabel": "Algorithm",
        "difficulty": "medium",
        "companies": list(dict.fromkeys(r["company"] for r in reports)) or ["Acme"],
        "companyReports": list(reports),
        "hasSolution": True,
        "accessTier": "insider",
        "addedAt": "2026-01-01T00:00:00+00:00",
        **over,
    }
    return question_from_payload(payload, attributed=True)


def fixture():
    catalog = load_catalog(json.loads(FIXTURE.read_text(encoding="utf-8")))
    return catalog, build(catalog, README_TEMPLATE.read_text(encoding="utf-8"), TODAY).files


def rows_of(text):
    return [line for line in text.splitlines() if line.startswith("| [")]


class TestSeasonTitle(unittest.TestCase):
    def test_the_title_names_this_year_and_the_next(self):
        self.assertEqual(season_name(date(2026, 11, 19)), "2026 & 2027")
        self.assertEqual(title_line(date(2027, 1, 2)), "# 2027 & 2028 Tech Interview & OA Questions")


class TestStatsLine(unittest.TestCase):
    def test_every_number_is_counted_from_the_snapshot(self):
        rows = [
            # Entered the bank this week, reported long ago: only the report counts.
            q("old", said("2025-01-01"), addedAt=(TODAY - timedelta(days=3)).isoformat() + "T00:00:00+00:00"),
            q("new", said("2026-09-01")),
            q("undated"),
        ]
        self.assertEqual(
            stats_line(rows, 1, TODAY),
            "**3 questions from 1 company · 1 reported in the last 90 days · updated Sep 11, 2026**",
        )


class TestQuestionTable(unittest.TestCase):
    def test_a_row_is_metadata_and_a_site_link_only(self):
        row = q(
            "lru",
            said("2026-09-02", "Acme", "oa"),
            said("2026-08", "Globex", "onsite"),
            title="LRU Cache",
            seniority=["senior", "intern", "wizard"],
            contentMd="SECRET",
            reportCount=7,
        )
        self.assertEqual(
            question_table([row], LIST_COLUMNS, "latest/README.md").splitlines()[2],
            "| [Acme](../companies/acme/README.md), [Globex](../companies/globex/README.md) | "
            f"[LRU Cache](https://trueinterview.io/questions/lru?{SITE_LINK_QUERY}) | Sep 2, 2026 | OA, Onsite | Coding | "
            "Intern, Senior |",
        )

    def test_every_company_is_listed_most_recent_first_and_the_tail_is_folded(self):
        names = [f"Company{i}" for i in range(COMPANIES_SHOWN + 3)]
        row = q("classic", *(said(f"2026-0{1 + i}", name) for i, name in enumerate(names)))
        cell = question_table([row], ("Company",), "README.md").splitlines()[2]
        self.assertEqual(re.findall(r"\[(\w+)\]", cell), names[::-1])
        self.assertIn("<details><summary>+3 more</summary>", cell)
        # One name behind a click would take more room than the name.
        row = q("known", *(said("2026-01", name) for name in names[: COMPANIES_SHOWN + 1]))
        self.assertNotIn("<details>", question_table([row], ("Company",), "README.md"))

    def test_every_row_has_its_headers_cell_count(self):
        text = question_table([q("a", title="Pipe | [x]"), q("b", said("2026-09-02"))], LIST_COLUMNS, "README.md")
        self.assertEqual(len({line.count("|") for line in text.splitlines()}), 1, text)


class TestRecentAndLatest(unittest.TestCase):
    def test_undated_and_old_rows_never_reach_the_list(self):
        rows = [q("ok", said("2026-09-01")), q("undated"), q("stale", said("2024-01-01"))]
        text = recent_block(rows, TODAY)
        self.assertIn("questions/ok?", text)
        for slug in ("undated", "stale"):
            self.assertNotIn(f"questions/{slug}?", text)
        self.assertIn("No question", recent_block(rows[1:], TODAY))

    def test_the_readme_table_is_capped_and_points_at_the_full_list(self):
        rows = [q(f"r{i:03d}", said("2026-09-01")) for i in range(README_RECENT_ROWS + 5)]
        text = recent_block(rows, TODAY)
        self.assertEqual(len(rows_of(text)), README_RECENT_ROWS)
        self.assertIn(f"[All {README_RECENT_ROWS + 5} from the past 12 months](latest/README.md)", text)

    def test_latest_is_paged_and_every_page_links_its_neighbours(self):
        rows = [q(f"r{i:04d}", said("2026-09-01")) for i in range(LATEST_PAGE_ROWS * 2 + 1)]
        files = latest_files(rows, TODAY)
        self.assertEqual(sorted(files), ["latest/README.md", "latest/page-2.md", "latest/page-3.md"])
        self.assertIn("Page 1 of 3 · [Older →](page-2.md)", files["latest/README.md"])
        self.assertIn("[← Newer](README.md) · Page 2 of 3 · [Older →](page-3.md)", files["latest/page-2.md"])
        self.assertIn("[← Newer](page-2.md) · Page 3 of 3", files["latest/page-3.md"])
        self.assertEqual(sum(len(rows_of(content)) for content in files.values()), len(rows))

    def test_every_latest_page_with_a_mark_explains_it(self):
        rows = [q(f"r{i:04d}", said("2026-09-10")) for i in range(LATEST_PAGE_ROWS + 1)] + [q(f"s{i:04d}", said("2026-02-01")) for i in range(LATEST_PAGE_ROWS)]
        files = latest_files(rows, TODAY)
        legend = f"\n🔥 last 14 days: {LATEST_PAGE_ROWS + 1}\n"
        self.assertEqual([files[p].count(legend) for p in ("latest/README.md", "latest/page-2.md", "latest/page-3.md")], [1, 1, 0])

    def test_an_empty_year_still_renders_one_page(self):
        files = latest_files([q("undated")], TODAY)
        self.assertEqual(list(files), ["latest/README.md"])
        self.assertIn("Nothing in this window.", files["latest/README.md"])


class TestFreshMarks(unittest.TestCase):
    def test_a_recent_report_carries_the_mark_of_the_shortest_window_it_is_in(self):
        days = {"today": 0, "edge": 14, "after": 15, "last": 45, "old": 46}
        rows = [q(name, said((TODAY - timedelta(days=n)).isoformat())) for name, n in days.items()]
        text = question_table([*rows, q("undated")], ("Question", "Last reported"), "README.md", today=TODAY)
        self.assertEqual([re.findall("🔥|🆕", line) for line in rows_of(text)], [["🔥"], ["🔥"], ["🆕"], ["🆕"], [], []])
        self.assertEqual(fresh_legend(rows, TODAY), "🔥 last 14 days: 2 · 🆕 last 45 days: 4")

    def test_a_month_counts_from_its_first_day(self):
        # TODAY is September 11: all of September is inside 14 days, all of August inside 45, July is not.
        rows = [q(month, said(month)) for month in ("2026-09", "2026-08", "2026-07")]
        text = question_table(rows, ("Question", "Last reported"), "README.md", today=TODAY)
        self.assertEqual([line.split(" | ")[1] for line in rows_of(text)], ["🔥 Sep 2026 |", "🆕 Aug 2026 |", "Jul 2026 |"])

    def test_a_page_explains_its_marks_and_a_page_without_one_stays_as_it_was(self):
        fresh = cut_files(cuts([q("a", said("2026-09-10"))]), TODAY)["formats/algorithm.md"]
        stale = cut_files(cuts([q("a", said("2026-01-10"))]), TODAY)["formats/algorithm.md"]
        self.assertIn("\n🔥 last 14 days: 1\n", fresh)
        self.assertNotRegex(stale, "🔥|🆕|last 14 days")
        page = company_files(key="acme", name="Acme", questions=[q("a", said("2026-08-20"))], pages={}, today=TODAY, footer="")
        self.assertIn("\n🆕 last 45 days: 1\n", page["companies/acme/README.md"])
        self.assertNotIn("🆕", page["companies/acme/all.csv"])


class TestCuts(unittest.TestCase):
    def test_a_round_page_has_that_rounds_companies_and_date(self):
        row = q("a", said("2026-09-02", "Acme", "oa"), said("2026-03", "Globex", "onsite"), said("2026-09-09", "Initech"))
        pages = cut_files(cuts([row]), TODAY)
        self.assertIn("/Tech-OA-Questions)", pages["rounds/oa.md"])
        self.assertEqual(sorted(p for p in pages if p.startswith("rounds/")), ["rounds/oa.md", "rounds/onsite.md"])
        self.assertIn("| [Globex](../companies/globex/README.md) |", pages["rounds/onsite.md"])
        self.assertIn("| Mar 2026 |", pages["rounds/onsite.md"])
        self.assertNotIn("Initech", pages["rounds/oa.md"] + pages["rounds/onsite.md"])

    def test_a_round_page_says_when_its_companies_and_month_are_not_that_rounds_own(self):
        pages = {known: cut_files(cuts([q("a", said("2026-09", "Acme", "oa"))]), TODAY, known) for known in (True, False)}
        self.assertIn("The company and the month can come from another round.", pages[False]["rounds/oa.md"])
        self.assertNotIn("can come from", pages[True]["rounds/oa.md"] + pages[False]["formats/algorithm.md"])

    def test_written_questions_have_a_page_per_kind_and_the_old_page_leads_to_them(self):
        rows = [
            q("case", type="blog", typeLabel="Product & Business Case", difficulty=None),
            q("story", type="blog", typeLabel="Behavioral Stories", difficulty=None),
            q("new-kind", type="blog", typeLabel="Something New", difficulty=None),
            q("code"),
        ]
        pages = cut_files(cuts(rows), TODAY)
        formats = {p for p in pages if p.startswith("formats/")}
        self.assertEqual(
            formats,
            {"formats/algorithm.md", "formats/product-case.md", "formats/behavioral.md", "formats/concept.md", "formats/blog.md"},
        )
        self.assertEqual(re.findall(r"\]\(([a-z-]+)\.md\)", pages["formats/blog.md"]), ["product-case", "behavioral", "concept"])
        # Nothing to say about difficulty: no column for it.
        self.assertIn("| Difficulty |", pages["formats/algorithm.md"])
        self.assertNotIn("| Difficulty |", pages["formats/behavioral.md"])

    def test_a_long_page_is_capped_and_says_so(self):
        pages = cut_files(cuts([q(f"r{i:04d}", said("2026-09-01")) for i in range(CUT_PAGE_ROWS + 1)]), TODAY)
        self.assertEqual(len(rows_of(pages["formats/algorithm.md"])), CUT_PAGE_ROWS)
        self.assertIn(f"Showing the {CUT_PAGE_ROWS} most recently reported of {CUT_PAGE_ROWS + 1}", pages["formats/algorithm.md"])

    def test_a_role_gets_a_page_from_a_minimum_and_a_broad_group_never(self):
        rows = [q(f"a{i}", roleTitles=["Data Scientist"], roles=["Data & AI"]) for i in range(ROLE_PAGE_MIN)]
        rows += [q(f"b{i}", roles=["Software"]) for i in range(ROLE_PAGE_MIN)]
        rows += [q("c", roleTitles=["Hardware Engineer"])]
        self.assertEqual([name for name, _label, _rows in cuts(rows)["roles"]], ["data-scientist"])


class TestNavigation(unittest.TestCase):
    def test_every_page_is_linked_with_the_number_of_its_rows(self):
        catalog, files = fixture()
        ordered = [question.as_of(TODAY) for question in catalog.questions]
        nav = nav_block(cuts(ordered), group_by_company(ordered))
        self.assertIn(nav, files["README.md"])
        for path in files:
            if path.startswith(("rounds/", "formats/", "levels/", "roles/")) and path != "formats/blog.md":
                count = int(re.search(rf"\({re.escape(path)}\) ([\d,]+)", nav)[1].replace(",", ""))
                self.assertEqual(len(rows_of(files[path])), min(count, CUT_PAGE_ROWS), path)

    def test_the_company_table_uses_each_companys_own_dates(self):
        row = q("a", said("2026-09-02", "Acme"), said("2024-03", "Globex"))
        groups = {key: (name, [x.reported_by(key) for x in rows]) for key, (name, rows) in group_by_company([row]).items()}
        text = companies_block(groups, TODAY)
        self.assertIn("| [Acme](companies/acme/README.md) | 1 | 1 | Sep 2, 2026 |", text)
        self.assertIn("| [Globex](companies/globex/README.md) | 1 | 0 | Mar 2024 |", text)

    def test_the_readme_says_what_the_date_column_is(self):
        self.assertIn("date at that company", columns_block(True))
        self.assertIn("the month of the most recent report", columns_block(False))


class TestWholeRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog, cls.files = fixture()

    def test_every_site_link_in_a_list_is_a_catalog_questions_tagged_url(self):
        known = {site_link(question.url) for question in self.catalog.questions}
        checked = 0
        for path, content in self.files.items():
            if path.endswith(".md") and not path.startswith(("companies/", "questions/")):
                self.assertLessEqual(set(site_links(content)), known, path)
                checked += len(site_links(content))
        self.assertGreater(checked, 0)

    def test_the_ai_coding_section_lists_only_ai_coding_questions(self):
        section = self.files["README.md"].split("## AI coding rounds")[1].split("\n## ")[0]
        ai = {site_link(question.url) for question in self.catalog.questions if question.type == "ai-coding"}
        self.assertTrue(rows_of(section))
        self.assertLessEqual(len(rows_of(section)), README_AI_CODING_ROWS)
        self.assertLessEqual(set(site_links(section)), ai)

    def test_no_day_is_printed_while_the_catalog_does_not_say_who_reported_what(self):
        # Until then `reported` may be the day a record was edited.
        self.assertFalse(self.catalog.attributed)
        for path, content in self.files.items():
            if path.startswith(("latest/", "rounds/", "formats/", "levels/", "roles/")):
                self.assertNotRegex("\n".join(rows_of(content)), r"\| [A-Z][a-z]{2} \d{1,2}, \d{4} \|", path)

    def test_the_labels_cover_what_the_catalog_sends(self):
        for question in self.catalog.questions:
            self.assertIn(question.format, FORMATS)
            self.assertLessEqual(set(question.levels), set(LEVELS))
            self.assertLessEqual(set(question.rounds), set(ROUNDS))


class TestCompanyTableLinks(unittest.TestCase):
    def test_a_site_link_is_tagged_and_a_csv_link_is_not(self):
        files = company_files(key="acme", name="Acme", questions=[q("a")], pages={}, today=TODAY, footer="")
        self.assertIn(f"(https://trueinterview.io/questions/a?{SITE_LINK_QUERY})", files["companies/acme/README.md"])
        self.assertIn(",https://trueinterview.io/questions/a,", files["companies/acme/all.csv"])

    def test_tagging_keeps_an_existing_query_and_a_fragment(self):
        self.assertEqual(site_link("https://x.io/a?b=1#c"), f"https://x.io/a?b=1&{SITE_LINK_QUERY}#c")


class TestLinkChecker(unittest.TestCase):
    def test_only_site_links_are_collected_once_each(self):
        text = (
            "[a](https://trueinterview.io/questions/a?x=1) [b](companies/a/) "
            "[a2](https://trueinterview.io/questions/a?x=1) [gh](https://github.com/x)"
        )
        self.assertEqual(site_links(text), ["https://trueinterview.io/questions/a?x=1"])

    def test_a_refusal_is_unverified_never_dead_and_never_ok(self):
        self.assertEqual(
            [classify(status) for status in (200, 404, 410, 500, None, 401, 403, 429)],
            ["ok", "dead", "dead", "dead", "dead", "unverified", "unverified", "unverified"],
        )

    def test_a_blip_is_retried_once_before_it_counts_as_dead(self):
        answers = {"u1": [None, 200], "u2": [503, 503], "u3": [404]}
        calls: list[str] = []

        def fetch(url):
            calls.append(url)
            return answers[url].pop(0)

        results = check(["u1", "u2", "u3"], fetch=fetch, pause=0)
        self.assertEqual([url for url, _status in results["ok"]], ["u1"])
        self.assertEqual(results["dead"], [("u2", 503), ("u3", 404)])
        self.assertEqual(calls, ["u1", "u1", "u2", "u2", "u3"])


if __name__ == "__main__":
    unittest.main()
