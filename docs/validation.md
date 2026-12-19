# KnowledgeQL v0.1.0 release checks

English · [繁體中文](validation.zh-TW.md) · [Setup](../README.md) · [CI runs](https://github.com/MarkHungBuddha/KnowledgeQL/actions/workflows/ci.yml)

## Test matrix

The [workflow](../.github/workflows/ci.yml) runs on main pushes, pull requests and manual dispatch. It tests CPython 3.12 and 3.14 on Ubuntu, Windows and macOS. Each combination installs the package, checks dependencies, runs the default suite (including CLI and MCP subprocesses), then initializes and queries the installed package outside the checkout. macOS uses uv-managed Python because some CPython builds omit SQLite extension loading. The Linux retrieval job also runs the E5 tests. The local LLM checks require a separately started server and run outside CI.

From a clean checkout follow the [installation steps](../README.md), then run:

```sh
python -m pip check
python -m unittest discover -s tests -v
python -m pip install build
python -m build
```

Inspect the wheel for `knowledgeql/schema.sql`, the `knowledgeql` console entry point and the [MIT license](../LICENSE). Check the source distribution for the bilingual documentation, sample SQL and benchmark. Model weights stay outside both artifacts and have their own licenses.

## Retrieval baseline

Use the pinned [multilingual E5 Small](https://huggingface.co/Xenova/multilingual-e5-small) files from the setup guide. Run from the project root.

```sh
python -m benchmarks.retrieval .venv/e5 --min-hits-at-5 20
```

The [synthetic corpus](../benchmarks/retrieval.py) pairs 12 current decisions with 6 proposals and 6 superseded versions. Each decision has an English and a Traditional Chinese question. A hit means the single expected ID appears among the first k candidates. Counts below are from a local Windows CPU run with the quantized model.

| Questions | Global KNN @1 / @3 / @5 | Filter first @1 / @3 / @5 |
| --- | --- | --- |
| English (12) | 4 / 8 / 8 | 8 / 8 / 11 |
| Traditional Chinese (12) | 3 / 7 / 10 | 7 / 10 / 10 |
| All (24) | 7 / 15 / 18 | 15 / 18 / 21 |

Global KNN takes k neighbors before applying status and type filters. In 15 cases the nearest item was ineligible. For eligible decisions use `ORDER BY SEMANTIC_MATCH(m.content, 'database') DESC, m.id LIMIT 5` after filtering. It scores all eligible indexed rows and can cost more. Three filtered misses at five remain (English case 1, Chinese cases 7 and 8). The CI floor is 20 filtered hits out of 24. This small regression fixture does not measure production accuracy, latency or LLM extraction quality.

## Security review

- The trusted boundary includes the database, local model files, CLI operator and MCP client. Restrict access to the database directory and its sidecar files. New CLI databases request owner-only permissions on POSIX. Existing files and Windows ACLs are unchanged. Original text and rejected drafts remain in plaintext.
- The reader limits SQL to 32,768 characters, projections to 128 columns and accumulated result values to 4 MiB before JSON encoding. Text counts as UTF-8, BLOBs by length, other cells as eight bytes. The default row cap is 1,000. SQLite's cooperative time limit excludes parsing and inference. The service is intended for trusted local use.
- Import checks the 64 KiB limit before stripping a UTF-8 BOM. Approval preserves predecessor ID zero, verifies the reviewed digest and snapshot and updates evidence and indexes atomically. Reviewers must check source meaning. The digest does not authenticate the operator.
- CI uses read-only repository permissions, pinned checkout and Python setup commits, pip-audit on the local-model dependency set and Bandit on the package and downloader (high severity blocks CI). Manual review of medium findings covered SQL assembled from fixed table names or generated placeholders and a fixed HTTPS model URL with SHA-256 verification. Raw extension arguments are bound separately. Scanners cannot exclude unknown defects.

Reproduce the scans in a separate environment:

```sh
python -m pip install pip-audit==2.10.1 bandit==1.9.4
pip-audit -r requirements-local.txt
bandit -r knowledgeql scripts
```

The last command includes medium findings and may exit nonzero. Review each finding before release. Do not include real memory text, database files or model credentials in public reports.

## v0.2 preview checks

Checks for `knowledgeql browse --demo` fall into automated tests, browser checks and user trials. The first two ran on 2026-12-20 on Windows 11 with Python 3.14.7. User trials have not started.

| Area | Method | Result |
| --- | --- | --- |
| Queries and history | [test_catalog.py](../tests/test_catalog.py): current decisions by default, keywords and filters, a three-version chain, withdrawn proposals, facet counts | Pass |
| Source isolation | The excerpt for #2, from Python and from the web API, contains no other sentence of the shared record. Detail, history and excerpt responses for all 41 memories contain no line that exists only in a raw log. The v0.1 sample label `Revision` is never cited | Pass |
| Local web server | [test_browse.py](../tests/test_browse.py): loopback binding, Host check, token and cookie, cross-site and write requests refused, static files and security headers, no SQL, path or raw-log endpoint | Pass |
| Existing behaviour | All 60 tests, including local E5 and Qwen2.5-0.5B on llama.cpp. Retrieval benchmark, filter then rank: 21/24 in the top five | Pass, none skipped |
| Clean install | Build a wheel, install it in a new virtual environment outside the checkout, run `pip check`, start `knowledgeql browse --demo` from another folder and fetch the page, static files and API | Pass |
| Browser | Desktop 1440×900 and phone 375×812. A script visited 72 pages and filter combinations for error screens, dead links and horizontal overflow. Search, filters, themes, version history, keyboard shortcuts, back navigation, a stopped server and an expired session were also tried by hand | No dead links or overflow. The console shows only the 404 responses from the deliberate missing-ID check, no JavaScript errors |

Acceptance questions, with what the page should show:

1. Which database is current? (Search 資料庫: decision #2 本機資料庫改用 SQLite, marked current)
2. What did the previous version use? (#2's history lists #1 本機資料庫採用 PostgreSQL, 2026-01-12 to 2026-06-01, replaced)
3. Was DuckDB approved? (Search DuckDB: only proposal #3, marked not approved)
4. Which record proves the change? (#2's excerpt 本機資料庫改用 SQLite，取代 PostgreSQL。 from record #2)
5. Why did the database change? (Not recorded. #2's excerpt states only the decision, and gap #5 in the same theme says the reason was not written down and has no source. Searching 為什麼 returns nothing)

**Pending:** the five-person trial in the [roadmap](roadmap.zh-TW.md) has not run. There are no user test results yet.

## v0.2 B1: old and new database formats

Checked on 2026-12-20 with Windows 11 and Python 3.14.7. The tests are in [test_upgrade.py](../tests/test_upgrade.py); the v0.1.0 schema and sample are frozen from the `v0.1.0` tag in [tests/fixtures/v0_1_0](../tests/fixtures/v0_1_0/).

| Check | Method | Result |
| --- | --- | --- |
| Version | v0.1.0 files have `user_version` 0 and `check` reports v0.1, not writable; new and converted files have 2 | Pass |
| Counts and links | Keeping every v0.1.0 sample memory gives equal counts per table, row-for-row equal memories, episodes, raw logs, links, theme edges and vectors, and unchanged replacement chains and evidence | Pass |
| Per-memory choices | On the 41-memory demo, dropping one archived proposal removes only it and the raw log only it cites; dropping a replaced version while keeping its successor is refused | Pass |
| Failure midway | A simulated disk error on the fourth table, and a failed post-copy check, leave no output or temporary file; the original's hash is unchanged and it still opens | Pass |
| Old file read-only | v0.1 files refuse `import`, `reject` and `confirm-legacy`; `import` never calls the model; query results and the file hash are unchanged | Pass |
| Model requests | Unconfirmed converted memories are absent from requests to the local model until confirmed | Pass |
| Plain-text notice | `check`, `upgrade-plan` and `upgrade` state on stderr or in JSON that the old file and its backups still hold plain text; pending drafts are not copied | Pass |
| Released package | A virtual environment with the v0.1.0 wheel creates a file with `demo`; after conversion v0.1.0 queries the new file with the same result. Needs `KNOWLEDGEQL_V010_PYTHON`; CI does not run it yet | Pass (local) |

All 76 tests pass with 5 skipped: E5, local-model and released-package tests need extra setup. With `KNOWLEDGEQL_V010_PYTHON` set, the released-package test passes too.

## v0.2 B2: import preview

Checked on 2026-12-20 with Windows 11 and Python 3.14.7. The tests are in [test_import_preview.py](../tests/test_import_preview.py). They plant six values: a key, an internal IP, an internal URL, a customer code, text masked by hand and an IP inside an existing memory.

| Check | Method | Result |
| --- | --- | --- |
| Cancel | Preview only, or confirm with a wrong digest or different rules: the local model server gets 0 requests, 0 drafts, and the database file bytes are unchanged | Pass |
| Preview | Shows the masked source, counts per kind, positions (line and length), the 3 existing candidates and the destination URL; no planted value appears anywhere in it | Pass |
| Confirmed send | Model requests, drafts, encoder input, errors and logging contain no planted value; in the database file only the memory that existed before the import still holds its original value | Pass |
| Existing candidates | The IP in an existing memory reaches the request as `[IP-2]` | Pass |
| Model output | A reply containing an original value, a new private IP or a candidate's original value is not saved, and the error does not repeat it | Pass |
| CLI | Rule files, a first run that only previews and a confirmed second run; dropping a rule file refuses to send; stdout, stderr and requests hold no planted value | Pass |
| Local model | Two-step import, approval and query with Qwen2.5-0.5B on llama.cpp and E5 | Pass |

All 85 tests pass with none skipped (local E5, Qwen and the released v0.1.0 package included).

**Limits:** the rules are patterns and cannot catch everything, such as names or project titles with no fixed format; add those with `--masks`. The web page has no import yet; a future web import must use the same [redact.py](../knowledgeql/redact.py).

## v0.2 B3: retention and verification

Checked on 2026-12-20 with Windows 11 and Python 3.14.7. The tests are in [test_retention.py](../tests/test_retention.py). Their source has two sentences; only the first is quoted and the second exists only in the source.

| Check | Method | Result |
| --- | --- | --- |
| Excerpts by default | After approval in a new database the raw log text is NULL, with only the file name and the original file's SHA-256. `evidence`, `get_excerpt`, `get_memory` and SQL over `raw_logs` and `episodes` never contain the second sentence, and neither do the database file bytes | Pass |
| Full retention | A `--retention full` database keeps the masked source and reports `kept` as `full` | Pass |
| Rejection | While pending the source is readable; after rejection `review` shows only the outcome, time and count, and neither the source, the quote nor the claim text can be read back or found in the file; approval clears them too | Pass |
| Reference only | After converting the v0.1 sample, "Revision" is reported as `reference`, not as a quote, and the source text is not in the new file; the original is unchanged | Pass |
| Verbatim excerpts | After converting the 41-memory demo, #2's quote stays quotable as `excerpt`; label-only #41 is `no_excerpt`; sentences found only in raw logs are not in the new file | Pass |
| Old format | Evidence from v0.1 files still returns the full text, reported as `full` | Pass |

All 92 tests pass. The difference between clearing rows, leftovers inside the file and copies outside it is in the [README](../README.md#retention-and-clearing).
