#!/usr/bin/env python3
"""The catalog reader rides out a transient failure and refuses a real one.

No network: ``urlopen`` and the backoff pause are replaced, so every case runs
in milliseconds and says exactly which reads it made.
"""

from __future__ import annotations

import io
import json
import sys
import unittest
import urllib.error
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import catalog  # noqa: E402

BASE = "https://trueinterview.io"


def ok(data: object) -> io.BytesIO:
    """A response body, as `urlopen` hands one to `json.load`."""
    return io.BytesIO(json.dumps(data).encode("utf-8"))


def http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(BASE, code, "status", None, None)  # type: ignore[arg-type]


def questions_page(rows: list[dict], *, total: int, has_more: bool = False, exact: bool = True) -> io.BytesIO:
    return ok(
        {
            "ok": True,
            "data": {
                "questions": rows,
                "page": {"page": 1, "limit": 50, "total": total, "hasMore": has_more, "totalExact": exact},
            },
        }
    )


class TestRetries(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.object(catalog.time, "sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def urlopen(self, *responses: object) -> mock.MagicMock:
        patcher = mock.patch.object(catalog.urllib.request, "urlopen", side_effect=list(responses))
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_a_503_is_read_again(self) -> None:
        opened = self.urlopen(http_error(503), questions_page([{"slug": "a"}], total=1))
        self.assertEqual(catalog.fetch_questions(BASE), [{"slug": "a"}])
        self.assertEqual(opened.call_count, 2)
        self.sleep.assert_called_once_with(catalog.RETRY_BACKOFF_SECONDS)

    def test_a_dropped_connection_is_read_again(self) -> None:
        opened = self.urlopen(
            urllib.error.URLError(ConnectionResetError(104, "Connection reset by peer")),
            questions_page([{"slug": "a"}], total=1),
        )
        self.assertEqual(catalog.fetch_questions(BASE), [{"slug": "a"}])
        self.assertEqual(opened.call_count, 2)

    def test_a_400_is_raised_at_once(self) -> None:
        opened = self.urlopen(http_error(400))
        with self.assertRaisesRegex(catalog.CatalogError, "HTTP Error 400"):
            catalog.fetch_questions(BASE)
        self.assertEqual(opened.call_count, 1)
        self.sleep.assert_not_called()

    def test_it_gives_up_after_the_last_try(self) -> None:
        opened = self.urlopen(*(http_error(429) for _ in range(catalog.RETRIES)))
        with self.assertRaisesRegex(catalog.CatalogError, "HTTP Error 429"):
            catalog.fetch_questions(BASE)
        self.assertEqual(opened.call_count, catalog.RETRIES)
        # A pause between tries, none after the last one.
        self.assertEqual(
            [c.args[0] for c in self.sleep.call_args_list],
            [catalog.RETRY_BACKOFF_SECONDS * 2**i for i in range(catalog.RETRIES - 1)],
        )

    def test_the_content_export_is_read_again_after_a_503(self) -> None:
        export = {"generatedAt": "2026-12-08T00:00:00Z", "questions": [], "articles": []}
        opened = self.urlopen(http_error(503), ok(export))
        self.assertEqual(catalog.fetch_content(BASE, "secret"), export)
        self.assertEqual(opened.call_count, 2)

    def test_a_wrong_export_secret_is_not_retried(self) -> None:
        opened = self.urlopen(http_error(401))
        with self.assertRaisesRegex(catalog.CatalogError, "HTTP Error 401"):
            catalog.fetch_content(BASE, "wrong")
        self.assertEqual(opened.call_count, 1)


class TestTotals(unittest.TestCase):
    def test_a_total_that_is_only_a_floor_is_refused(self) -> None:
        with mock.patch.object(
            catalog.urllib.request, "urlopen", side_effect=[questions_page([{"slug": "a"}], total=300, exact=False)]
        ):
            with self.assertRaisesRegex(catalog.CatalogError, "not exact"):
                catalog.fetch_questions(BASE)


def row(slug: str = "q", companies: tuple[str, ...] = ("Acme",), **over: object) -> dict:
    return {
        "slug": slug,
        "title": slug,
        "url": f"https://trueinterview.io/questions/{slug}",
        "type": "algorithm",
        "companies": list(companies),
        "rounds": ["oa", "onsite"],
        "roundsSource": "reported",
        **over,
    }


def said(company: str, round_: str | None, last: str | None) -> dict:
    return {"company": company, "round": round_, "lastReported": last}


def load(*rows: dict) -> list[catalog.Question]:
    return catalog.load_catalog({"questions": list(rows)}).questions


def shown(question: catalog.Question) -> list[tuple]:
    return [(r.key, r.round, r.seen and r.seen.isoformat()[: 7 if r.month_only else 10]) for r in question.reports]


class TestCompanyReports(unittest.TestCase):
    """The catalog says which company asked in which round, and when."""

    def test_each_company_keeps_its_own_rounds_and_dates_newest_first(self) -> None:
        [question] = load(
            row(
                companies=("Acme", "Globex"),
                reported="2026-11-19",
                companyReports=[said("Globex", "onsite", "2026-03"), said("Acme", "oa", "2026-08-14"), said("Acme", "onsite", "2026-08")],
            )
        )
        self.assertEqual(
            shown(question), [("acme", "oa", "2026-08-14"), ("acme", "onsite", "2026-08"), ("globex", "onsite", "2026-03")]
        )
        self.assertEqual(shown(question.reported_by("acme"))[0], ("acme", "oa", "2026-08-14"))
        self.assertEqual(question.reported_by("globex").rounds, ("onsite",))
        self.assertEqual([key for key, _name in question.reported_in("onsite").companies], ["acme", "globex"])

    def test_a_company_with_no_report_of_its_own_is_listed_with_nothing_claimed(self) -> None:
        [question] = load(row(companies=("Acme", "Globex"), reported="2026-11-19", companyReports=[said("Acme", "oa", "2026-08-14")]))
        self.assertEqual(shown(question)[-1], ("globex", None, None))
        self.assertEqual(question.rounds, ("oa",))

    def test_a_company_the_question_does_not_name_is_not_added(self) -> None:
        [question] = load(row(companyReports=[said("Acme", "oa", "2026-08-14"), said("Initech", "oa", "2026-09-01")]))
        self.assertEqual([key for key, _name in question.companies], ["acme"])

    def test_two_spellings_of_one_company_keep_the_newer_date(self) -> None:
        [question] = load(
            row(companies=("SpaceX", "Spacex"), companyReports=[said("Spacex", "oa", "2026-08"), said("SpaceX", "oa", "2026-08-14")])
        )
        self.assertEqual(shown(question), [("spacex", "oa", "2026-08-14")])
        self.assertEqual(question.companies, (("spacex", "SpaceX"),))

    def test_an_unknown_round_is_a_report_with_no_round(self) -> None:
        [question] = load(row(companyReports=[said("Acme", "hackathon", "2026-08")]))
        self.assertEqual(shown(question), [("acme", None, "2026-08")])

    def test_a_failed_read_of_the_reports_stops_the_sync(self) -> None:
        with self.assertRaisesRegex(catalog.CatalogError, "without its company reports"):
            load(row("a", companyReports=[said("Acme", "oa", "2026-08")]), row("b", companyReports=None))

    def test_a_date_after_today_is_dropped_and_the_report_kept(self) -> None:
        [question] = load(row(companyReports=[said("Acme", "oa", "2027-01-01"), said("Acme", "onsite", "2026-08")]))
        self.assertEqual(shown(question.as_of(date(2026, 9, 11))), [("acme", "onsite", "2026-08"), ("acme", "oa", None)])


class TestWithoutCompanyReports(unittest.TestCase):
    """Before the field is filled in, the question's rounds and month stand for each company."""

    def test_the_switch_needs_nine_reported_questions_in_ten(self) -> None:
        def attributed(filled: int, of: int, **over: object) -> bool:
            rows = [row(f"q{i}", companyReports=[said("Acme", "oa", "2026-08")] if i < filled else [], **over) for i in range(of)]
            return catalog.load_catalog({"questions": rows}).attributed

        self.assertTrue(attributed(9, 10))
        self.assertFalse(attributed(8, 10))
        # An inferred round is not a report, so it says nothing either way.
        self.assertFalse(attributed(10, 10, roundsSource="derived"))

    def test_only_months_are_taken_from_the_questions_own_fields(self) -> None:
        [question] = load(row(companies=("Acme", "Globex"), reported="2026-08-14", lastReported="2026-07"))
        self.assertEqual({entry[2] for entry in shown(question)}, {"2026-08"})
        self.assertEqual([entry[:2] for entry in shown(question)], [("acme", "oa"), ("acme", "onsite"), ("globex", "oa"), ("globex", "onsite")])

    def test_the_later_of_the_two_months_wins(self) -> None:
        self.assertEqual(shown(load(row(rounds=[], reported="2026-05-03", lastReported="2026-08"))[0]), [("acme", None, "2026-08")])
        self.assertEqual(shown(load(row(rounds=[], lastReported="garbage"))[0]), [("acme", None, None)])

    def test_a_question_with_no_company_keeps_its_rounds_and_month(self) -> None:
        for reports in ({}, {"companyReports": []}):
            others = [row(f"q{i}", companyReports=[said("Acme", "oa", "2026-08")]) for i in range(9)] if reports else []
            question = load(*others, row("alone", companies=(), lastReported="2026-07", **reports))[-1]
            self.assertEqual((question.companies, question.rounds, question.seen), ((), ("oa", "onsite"), date(2026, 7, 1)))
            self.assertEqual(question.reported_in("oa").rounds, ("oa",))

    def test_a_day_shared_by_a_whole_batch_is_not_a_report(self) -> None:
        batch = [row(f"b{i}", reported="2026-11-19", lastReported="2026-11") for i in range(catalog.BATCH_DAY_MIN)]
        questions = load(*batch, row("own", reported="2026-11-19", lastReported="2026-12"), row("real", reported="2026-11-18"))
        self.assertEqual({q.seen for q in questions[:-2]}, {None})
        self.assertEqual([q.seen for q in questions[-2:]], [date(2026, 12, 1), date(2026, 11, 1)])


if __name__ == "__main__":
    unittest.main()
