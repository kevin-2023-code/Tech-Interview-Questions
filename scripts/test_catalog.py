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


if __name__ == "__main__":
    unittest.main()
