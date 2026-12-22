# Design

This repository is generated. `scripts/sync.py` reads the public metadata API at
<https://trueinterview.io/api/v1> and writes `README.md` and every file under `companies/`,
`data/`, `formats/`, `latest/`, `levels/`, `questions/`, `roles/` and `rounds/`. The prose of the
README is in `scripts/readme-template.md`.

## Layout

```
README.md                         landing page: counts, navigation, all companies, the 200 most
                                  recently reported questions, AI coding rounds
latest/README.md, page-N.md       every question reported in the past year, newest first
rounds/<round>.md                 the same table for one interview round
formats/<format>.md               ... for one kind of question
levels/<level>.md                 ... for one level
roles/<role>.md                   ... for one role
companies/<key>/README.md         the company's questions as one table, most recently reported first
companies/<key>/thirty-days.csv   questions last reported in the past 30 days
companies/<key>/three-months.csv  ... in the past 90 days
companies/<key>/six-months.csv    ... in the past 180 days
companies/<key>/all.csv           every question reported at the company
questions/README.md               index of the questions published with a statement
questions/<format>/<name>/README.md   one such question: statement and hints
data/questions.csv, .jsonl        the whole bank, one row per question, sorted by slug
data/paths.json                   the folder each published question was given
scripts/                          the generator and its tests
```

One question is one row, with every company that asked it. It is in the folder of each of those
companies, so per-company counts sum to more than the size of the bank.

## Rules the generator holds

- **Titles, metadata and links only.** No statement, hint, solution or guide text is written
  outside `questions/`. Every row of a list across companies links to the question's page on the
  site.
- **Statements are published for an allowlist only.** `scripts/common_questions.txt` lists the
  well-known questions. Their statement and hints are read from a separate export that needs the
  `CONTENT_EXPORT_SECRET` secret; `catalog.common_only` discards everything else in that export,
  every article included, before anything else sees it. With the secret unset no question page
  is rendered at all. Solutions are never published.
- **A published path never moves.** A question's folder is recorded in `data/paths.json` the
  first time it is rendered and kept from then on, and a retired path is never reused.
- **Rounds and dates belong to a company.** The API's `companyReports` has one entry per company
  and round, with the date of the latest report. A company's page shows that company's rounds and
  dates, a round's page that round's companies and dates, every other list the most recent of all
  (`catalog.Report`). A company the question names without an entry is listed with no round and no
  date.
- **Until that field is filled in, only months are printed.** The question's own `reported` can be
  the day its record was edited, and nothing in the row says so. While fewer than nine in ten of
  the questions with a reported round have `companyReports` (`catalog.is_attributed`), each of its
  companies is shown with the question's rounds and the later month of `reported` and
  `lastReported`; a day shared by 60 or more questions is a bulk edit and is dropped.
- **An unknown date is never printed as a date.** A question with no reported date is listed last,
  and in `all.csv` only. A date after the snapshot is a typo upstream: it is dropped, and the
  question is named in the run's log. A date with only a month counts from the first of it.
- **The day a question entered the bank is not a report date.** It is in `data/` as `added_at` and
  printed on no page.
- **The count columns are ones the data supports.** `Companies Reporting` is the number of distinct
  companies the question was reported at. `Reports` is the API's `reportCount`, the counter the
  site's own lists rank on; an unknown count is empty, never 0. Both are in the CSV files only.
- **CSV columns keep their place.** A new one is added at the end.
- **Site links from tables carry a source tag.** `render.site_link` appends
  `utm_source=github&utm_medium=repo&utm_campaign=tech-interview-questions`. The CSV and JSONL
  exports keep the bare canonical URL.
- **Rendering is pure and deterministic.** `build.build` takes records and a date and returns a
  path-to-text map. The same snapshot renders to the same bytes, so a second pass changes nothing.

## Safety checks in `sync.py`

Everything is rendered and checked in memory before the filesystem is touched.

- **Paths.** Every rendered path must match a strict pattern and sit inside `GENERATED_DIRS`
  Pruning is limited to the same directories.
- **Size budget.** Every page must stay under `PAGE_MAX_BYTES`, far below the 512,000 bytes GitHub
  will render. A company table is capped at `TABLE_MAX_ROWS` rows; `all.csv` has no cap. The other
  lists are capped in rows in `season.py`.
- **Links.** `scripts/check_links.py` sends one `HEAD` for each of the first 80 site links in
  `README.md` once a day and fails the run on a dead one. A refusal (401, 403, 429) is reported as
  unverified, neither dead nor ok.
- **Question pages.** A run without the secret refuses to start if question pages are already
  published, rather than deleting them. A run that would remove more than a fifth of them stops.
- **Failed reads.** Any API failure aborts the run with nothing written.

## Modules

| Module | Role |
| :-- | :-- |
| `catalog.py` | The only network code in the sync. Reads the API into plain records and validates them. |
| `build.py` | Assembles every generated file from one snapshot. |
| `company.py` | The company folder: the table and the four CSV files. |
| `season.py` | The lists across companies: the README blocks, `latest/`, `rounds/`, `formats/`, `levels/`, `roles/`. |
| `check_links.py` | The daily link check. The only other network code. |
| `content.py` | Question pages, their index, stable paths, link rewriting. |
| `render.py` | Shared helpers: escaping, ordering, tables, the `data/` exports. |
| `labels.py` | Display names and folder keys for companies, formats, rounds, levels, difficulties. |
| `sync.py` | Command line: fetch, render, check, write, prune. |

## Running it

```bash
python3 -m unittest discover scripts            # offline, against scripts/fixtures
python3 scripts/sync.py                         # fetch live and write
python3 scripts/sync.py --snapshot-out s.json   # also save what was fetched
python3 scripts/sync.py --catalog-file s.json --check   # verify nothing is stale
```

`.github/workflows/sync.yml` runs the tests, the sync and the `--check` pass on a schedule and
commits the result. `.github/workflows/verify.yml` runs the tests and a fixture render on pull
requests.
