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

Checks for `knowledgeql browse --demo` fall into automated tests, browser checks and user trials. The first two ran on 2026-12-20 on Windows 11 with Python 3.14.7. The trial result is at the end of this section.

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

**Five-person trial:** on 2026-12-20 the user reported that the five-person trial in the [roadmap](roadmap.zh-TW.md) passed. Per-person completion times, mistakes and requests for help are not recorded in this document.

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
| Released package | A virtual environment with the v0.1.0 wheel creates a file with `demo`; after conversion v0.1.0 queries the new file with the same result. Needs `KNOWLEDGEQL_V010_PYTHON`; B4 added it to CI, which ran it on 2026-12-20 in [GitHub Actions](https://github.com/MarkHungBuddha/KnowledgeQL/actions/runs/50542875872) | Pass (local, CI) |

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

## v0.2 B4: search and compatibility

Checked on 2026-12-20 with Windows 11, Python 3.14.7 and synthetic data. The automated tests are in [test_browse.py](../tests/test_browse.py). A development wheel was also installed in a separate folder and the page checked in a browser. After fixes for whole-record protection and chained filters, the server was started again from the checkout and rechecked.

| Check | Result |
| --- | --- |
| Short terms and retention | The Traditional Chinese sample was converted to both `excerpts` and `full`. 備 and 備份 find #8, 登入 finds #25. The HTTP response for #2's excerpt contains neither DuckDB nor the migration script from the same record. |
| v0.1 files | A file made with the v0.1.0 wheel can be searched without E5, and #1 to #2 history shows. The home page shows the file name, v0.1, read-only, keyword search and the plain-text notice. Without a `verbatim` column, "Revision" is still recognised as a label only. |
| Whole-record protection | With a test file whose episode is the whole raw log, `get_excerpt` reports `whole_record` for both v0.1 and converted `full` files. The response does not contain the text, and the page says why it is not shown. |
| Filter, then rank | With fixed vectors and a limit of 1, type, status and theme each exclude a higher-ranked item that does not match. A missing model folder, a dimension mismatch, a failed inference or candidates without vectors fall back to keyword search. |
| Desktop 1440×900 | The default search for 備份 lists decision #8 and rule #9. After switching to local E5 and searching 資料庫備份, choosing 決策 and 資料儲存 in quick succession keeps both filters and lists only current #8 and #2. |
| Phone 375×812 | With semantic ranking, searching 登入 explains that short terms still match literally. #25 is a current decision and #27 an unapproved proposal. #25 shows its excerpt and three versions. Switching 資料庫備份 to past versions keeps the type and theme and lists #6, #7 and #1. No checked search or detail page overflows horizontally. |

**Close is not the same as correct.** With local E5, searching 資料如何備援 ranks login fallback #25 first. The page labels it a search result and asks readers to check its status and source. On the 24-case retrieval benchmark, filter then rank finds the right first result in 15 cases and a right result in the top five in 21, above the floor of 20.

Of 98 tests, 93 pass and 5 are skipped. With E5, Qwen and the v0.1.0 Python set, all 98 pass. Bandit (`-lll`) reports no high-severity issue and `node --check knowledgeql/web/app.js` passes. [CI](../.github/workflows/ci.yml) adds an Ubuntu, Python 3.14 environment that installs the v0.1.0 wheel with a pinned SHA-256 and runs `ReleaseFileTests`. That test has run locally on its own and passed in [GitHub Actions](https://github.com/MarkHungBuddha/KnowledgeQL/actions/runs/50542875872) on 2026-12-20.

The page stayed read-only for B4. An optional web import was added afterwards.

## v0.2 web import

Checked on 2026-12-20 with Windows 11, Python 3.14.7 and synthetic data. The web page and the CLI share the preview and staging steps in [write.py](../knowledgeql/write.py). The HTTP tests are in [test_web_import.py](../tests/test_web_import.py).

| Check | Result |
| --- | --- |
| Read-only by default | With imports disabled, import POSTs return 405. The bundled sample and v0.1 files refuse to enable imports. |
| Request limits | Imports are refused on a wrong Host, Origin, session, same-origin check or custom header. Extra file paths, SQL, models, destinations and rule files are refused, as are invalid UTF-8, empty files, NUL bytes and sources over 64 KiB. |
| Masking and cancel | The source holds a key, an IP, an internal URL, a customer code and text masked by hand, and an existing memory holds an IP. The preview shows only placeholders. After cancelling, the model has received 0 requests and the database bytes are unchanged. |
| Confirm and draft | Changing the text, the extra masks or the theme data, or using an expired digest, never calls the model. Sending the same digest twice creates one pending draft. The source and memories the model receives match the masked preview. When the model returns a planted value, the database is unchanged and the response does not repeat it. |
| Browser, desktop 1440×900 | Previewed 6 candidates in 資料儲存. Went back, masked SQLite as well, saw all three candidates use the same placeholder, then cancelled. Pasted text into 匯入練習, confirmed, and local Qwen created draft #2. |
| Browser, phone 375×812 | Chose a synthetic text file, checked the destination, retention and 0 candidates in 匯入練習, confirmed, and local Qwen created draft #1. Neither size overflows horizontally. CLI `review` lists #1 and #2, both unapproved. |

Of 104 tests, 99 pass and 5 are skipped. With local E5, Qwen and the v0.1.0 Python set, all 104 pass. Retrieval benchmark, filter then rank: 15/24 first, 21/24 in the top five. Bandit (`-lll`) reports no high-severity issue. `app.js` and `import.js` pass `node --check`.

## v0.2 B5: sources and original documents

Checked on 2026-12-20 with Windows 11, Python 3.14.7 and synthetic data. The automated tests are in [test_sources.py](../tests/test_sources.py), [test_web_import.py](../tests/test_web_import.py) and [test_browse.py](../tests/test_browse.py).

| Check | Result |
| --- | --- |
| Preview and review | Title, team and location go through the masking rules. Changing source details invalidates the digest. Model requests carry no extra source details. Rejecting clears the draft's source details, and a failure during approval rolls back the whole transaction. |
| Sources and memories | One source can link a decision and a proposal, and one memory can cite two sources. Source lists and detail pages never contain raw log text. v0.1 files and format 2 files without the source metadata table can be queried, with missing fields left blank. |
| Original links | Links that are not HTTPS, or carry credentials, internal hosts, IPs or likely secrets, are refused. Synthetic Slack, Jira and Confluence links check format detection, and new-tab links use the right target and `noopener noreferrer`. No external platform was signed in to, and access to a real workspace was not tested. |
| Browser, desktop 1440×900 | From #29, opened the 介面討論 source dated 8 April and found decision #29 and rule #31. Choosing a file whose SHA-256 does not match source #2 shows nothing; the original file for #9 matches and shows its text. A Jira issue key found one source. |
| Browser, phone 375×812 | On the sources page, told apart a current decision, an unapproved proposal and a rule, then went back to the SQLite decision. In an import, previewed a Confluence page, went back to change it to a Slack permalink, and local Qwen created the draft. No checked page overflows horizontally at either size. |
| After approval | In a test database, checked draft #1 from the CLI and approved it; local E5 built the vectors. Slack channel C1234 finds source #30, listing decision #42 and proposal #43 separately. The message URL from #42 matches the one submitted. |
| Install | A development wheel installed in a separate folder has all static files. The sample lists 29 sources, #29 shows its discussion date and source #2 has three memories. |

Of 112 tests, 107 pass and 5 are skipped. With E5, Qwen and the v0.1.0 Python set, all 112 pass. Retrieval benchmark, filter then rank: 15/24 first, 21/24 in the top five. Bandit (`-lll`) reports no high-severity issue. All three web JavaScript modules pass `node --check`.

## v0.2 web review (2026-12-20)

- Reproduced a failed import with local Qwen in a separate test database. For 年底前完成資料遷移到mongodb, with or without a final newline, the quote came back with one extra period. After the fix the excerpt matches the source exactly. Tests also confirm the repair is not applied to a repeated line, part of a line, a different case or different surrounding text.
- In the built-in browser at 1440×900, created a draft from meeting notes, cancelled once after checking, then approved #1. Local E5 built the vectors. Memory #42 leads back to source #30's excerpt and is still a proposal.
- At 375×812, opened the two pending drafts from the navigation, confirmed rejecting #2, and the list then showed only #1. No checked list or review page overflows horizontally at either size.
- Also checked: review off by default, origin and session checks, wrong digests, resubmission, stale drafts, no E5, the first vector, and that a decided draft's text cannot be read again. The full suite with local Qwen on port 8082, E5 and the v0.1.0 Python passes all 116 tests. Bandit reports no high-severity issue and the three JavaScript modules pass the syntax check. Retrieval benchmark, filter then rank: 15/24 first, 21/24 in the top five.

## v0.2 development snapshot install (2026-12-20)

The README and quick start now install the development build from a GitHub snapshot. The source archive for commit `ad56eea` was installed in a separate virtual environment and only the installed package was checked.

- `pip check` reports no problem and the web static files are all present.
- The quick start's `demo` query returns #2 SQLite, `evidence 2` returns the full raw log, and `check` reports format v0.2 with retention `full`.
- `browse --demo --no-open` listens only on 127.0.0.1. The address with the token redirects and sets the cookie, and the home page then returns 200.
- The CLI prints JSON with spaces after commas and colons, as v0.1.0 did. The sample output in the README and quick start now matches.

With local Qwen, E5 and the v0.1.0 Python set, all 116 tests pass.

## v0.3 draft editing (2026-12-20)

Checked on Windows 11 with Python 3.14.7 and synthetic data. The automated tests are in [test_revise.py](../tests/test_revise.py) and [test_web_import.py](../tests/test_web_import.py).

| Check | Result |
| --- | --- |
| Split and approve | One proposal is split into a decision and a proposal. The digest from before the edit can no longer approve, reject or edit. Approving with the new digest stores both with the right types; keyword search finds them and the excerpt is the exact source text. After approval the draft keeps only the edit count, not the text. |
| Every change rechecked | A quote that does not match, repeated content, an add with a target, a replacement of the wrong type or a missing memory, content with an IP address, extra fields, more than 32 changes and an empty list are all refused, with the position and reason. A refused edit leaves the draft and digest unchanged. Content using a placeholder saves, and the server's customer-code rule applies. |
| Replacements and stale drafts | Replacing #2 and adding evidence to #3 save, and the diff shows the old content. After a memory is added to the theme, edits are refused as stale and the draft can still be rejected. |
| Older drafts | A draft without stored candidates can name only the memories the model chose. |
| Web endpoint | Without `--review` it returns 405. Wrong headers, extra fields and wrong digests are refused. Errors carry only the position and reason, never the submitted text. Candidates show only masked text, and the IP in an existing memory never appears in a response. |
| CLI | `revise` reads a JSON file or stdin, names the failing change and prints the new digest and edit count. |
| Built-in browser, desktop 1024×768 | In a separate database, local Qwen turned two lines of meeting notes into one proposal. Split it in two and made the first a decision. A quote with an extra full stop was blocked on the page, pointing to change 1. After fixing it the save went through and the page showed one edit. Adding a private IP to change 2 was refused by the server, pointing to change 2. After discarding that edit, approval built vectors with local E5 and memory #1 is a current decision. Another two-change draft was merged into one with a quote covering both lines, saved, then rejected. |
| Built-in browser, phone 375×812 | Changed an added decision into a replacement; the list offered only #1, the one decision. No horizontal overflow. After approval #3 replaces #1 and the history shows two versions. |

Two other Qwen imports failed the checks and created no draft: one quote did not match the source, and one marked a rule as a duplicate of decision #1. The draft for the phone check was therefore created by a script.

Of 122 tests, 117 pass and 5 are skipped. With local Qwen, E5 and the v0.1.0 Python set, all 122 pass. All three web JavaScript modules pass `node --check`. Bandit was not run locally this time; the CI audit job runs it.

## v0.3 Manual drafts

HTTP tests recorded no model calls for manual imports. Manual and model previews cannot exchange receipts. Successful submissions cannot be replayed. Invalid quotes, manually masked text and incompatible targets return the position and reason and allow correction before expiry. The CLI read two changes from stdin and cleared the draft body on approval.

In the built-in browser with a temporary database, the server flagged an IP in item one. Removing it allowed staging a daily backup decision. Editing it after checking the quote showed one revision. Approval was disabled without E5. All 125 tests passed locally with Qwen, E5, v0.1.0 Python and `GITHUB_ACTIONS=true`.

## v0.3 Proposal acceptance, corrections and replacements

The built-in browser used a temporary database, manual drafts and local E5 with synthetic data.

| Action | Observed result |
| --- | --- |
| Accept | Only proposal #1 was selectable. The type was fixed to decision. Approval archived #1, created decision #3 and linked both records in history. The feed showed a single acceptance. |
| Correct | In the same batch, SQLit became SQLite in decision #2. The form required a reason. History showed one version, both spellings and the reason, with the original ID. |
| Replace | A later draft replaced #2 with PostgreSQL. Approval created #4. Both versions and the earlier correction remained visible. |

Automated checks covered unchanged effective intervals on correction, FTS and vector updates, repeated acceptance, masked reasons and CLI history from the proposal. A forced failure on the final evidence link rolled back content, proposal state, indexes, events and review state together. Reversing a correction still invalidated an older draft. Stale responses reported affected IDs without new text.

All 130 tests passed with local Qwen, E5, v0.1.0 Python and `GITHUB_ACTIONS=true`. All three browser modules passed `node --check`.

## v0.3 Approval without E5 and deferred vector indexing

Two loopback-only browser sessions used one temporary database. The first enabled manual drafts and review without E5. The second was read-only with local E5. Neither used a chat model.

| Action | Observed result |
| --- | --- |
| Approve without E5 | Split 決定使用 SQLite。可以考慮 DuckDB。 into a decision and a proposal. Approval reported two pending vectors. Keyword searches immediately found decision #1 and proposal #2. |
| Search before indexing | The E5 session showed zero of two indexed. Semantic search for SQLite explained the switch to keywords and returned #1. |
| Backfill and repeat | CLI `index-status` reported two pending. `rebuild-index` filled both and left zero pending. A second run wrote zero vectors. |
| Search after indexing | The same E5 session ranked both results by similarity for 資料庫選擇. Both the search page and the other session's overview showed full coverage. |

Missing vector rows identify pending memories, including earlier versions. Automated tests cover correction, evidence-only updates, acceptance, replacement, rollback, 66 missing vectors across batches, partial failure and retry, competing updates during inference, dimension mismatches, unconfirmed legacy rows and ranking within a fully indexed subset.

Installed a locally built wheel in a temporary directory and ran the CLI outside the checkout. Verified browser assets, manual staging and approval without a model, status and local E5 backfill. Filtered retrieval scored 15/24 at one and 21/24 at five, above the 20/24 threshold at five.

Without `onnxruntime`, `tokenizers`, a configured chat model or the legacy Python interpreter, 137 of 143 tests passed and six skipped. With local Qwen, E5, v0.1.0 Python and `GITHUB_ACTIONS=true`, all 143 passed. All three JavaScript modules passed `node --check`. Bandit reported zero high-severity findings at the CI threshold (`-lll`) and 29 medium findings (28 SQL string construction warnings and one use of `urlopen` in the model download script).

## v0.3 Backdated effective dates and time zones

Automated tests are in `tests/test_effective.py`, 11 in all. After a December backfill of a decision effective 4 May, `VALID_AT` finds it on 2026-05-05 and not on 05-03, while its approval time and recent-changes entry stay in December. Further tests cover the time basis for default, unknown and legacy rows; invalid dates naming the item (reason `date`); a backdated replacement requiring confirmation with nothing written before it; accepting a past proposal; a date-only correction moving the predecessor's end, keeping the vector and recording the old and new start; a correction that cannot start before the version it followed; a redate making other drafts on the theme stale; older development-build event tables gaining the new columns; CLI `--timezone` and `--confirm-overlap`; and web approval accepting only a literal true.

The built-in browser used a temporary database with no models loaded. At desktop 1024×768, a new draft with 指定日期 2026-05-04 showed a note that it uses 臺灣時間 UTC+08:00. After approval the memory page showed 自 2026-05-04 起生效 and 核准於 2026-12-20, and the recent-changes feed showed 「12-20 核准 · 自 2026-05-04 起生效」. A CLI draft correcting #1 to 2026-03-01 showed 「#1 的開始日由 2026-12-20 改為 2026-03-01」. 確認核准 stayed disabled until the checkbox was ticked, and the history listed the date change after approval. At phone size 375×812, replacing #2 (effective 05-04) with 04-01 was rejected and the item showed the overlap message. With 06-01 the review page listed 「#2 的結束日改為 2026-06-01」 without horizontal overflow.

Reconstructing what the system knew at a past moment is not part of this change.

With local Qwen, E5, the v0.1.0 Python and `GITHUB_ACTIONS=true`, all 154 tests pass. Without a chat model, 2 of the 154 are skipped. The three web JS modules pass `node --check`, and `git diff --check` is clean.

## Development build — draft imports

The CLI and local web page offer manual drafting and optional hosted drafting with a user-supplied key. The earlier Markdown minutes experiment remains available in the local extraction code. Its timings do not measure hosted imports. The browser tests use a temporary database and simulated providers. They check the masked preview, destination, confirmation, and refusal to send data without consent. No live provider was contacted.

With local E5 and the v0.1.0 interpreter, 180 of 182 tests passed. The two optional tests that need a running local chat model were skipped. The three browser modules passed the JavaScript syntax check. Filtered E5 search found the expected record in the first five results in 21 of 24 cases.
