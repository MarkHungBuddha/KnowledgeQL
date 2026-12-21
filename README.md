# KnowledgeQL

> [!IMPORTANT]
> **Development ended on December 21, 2026.** The final release was v0.1.0. The source code and documentation for the unreleased v0.2 and v0.3 features remain available for reference.

[MIT License](https://github.com/MarkHungBuddha/KnowledgeQL/blob/main/LICENSE) · [Release checks and security](https://github.com/MarkHungBuddha/KnowledgeQL/blob/main/docs/validation.md) · [CI](https://github.com/MarkHungBuddha/KnowledgeQL/actions/workflows/ci.yml)

English · [繁體中文](https://github.com/MarkHungBuddha/KnowledgeQL/blob/main/README.zh-TW.md) · [Past development plans (Traditional Chinese)](docs/roadmap.zh-TW.md)

**[Quick start](https://github.com/MarkHungBuddha/KnowledgeQL/blob/main/docs/quickstart.md)** · Look up a sample decision and its source in a local web page without downloading a model, or let Codex, Claude Code, GitHub Copilot and Grok Build query the same data.

KnowledgeQL stores a project's decisions, proposals, rules and facts as memories, each linked to the original record. Someone taking over a project can find what is in use now, what came before, which proposals have not passed, and which record supports each memory.

It is for developers who keep project knowledge on their own computer. Most people browse, import and review in a local web page. People who know SQL can use the CLI, and AI agents query through read-only MCP tools. People and agents read the same data, so they get the same versions and sources. The database stays on your computer. Manual imports stay local. Automatic drafting requires your own API key and confirmation before masked text goes to a provider.

## Start with the local web page (v0.2 development snapshot)

The web page is part of v0.2, which has not been released. The v0.1.0 release does not include it. In a Python 3.12+ virtual environment, install the GitHub snapshot and open the sample:

```sh
python -m pip install "https://github.com/MarkHungBuddha/KnowledgeQL/archive/ad56eea0d7e07e7b69e74f6e93eef18a98b004b2.zip"
knowledgeql browse --demo
```

To develop from a checkout, use `python -m pip install -e .` instead. See [Run the tests locally](#run-the-tests-locally).

The command builds a synthetic Traditional Chinese knowledge base in a temporary folder: 8 themes, 41 memories and 29 source records, covering decisions, proposals, rules, facts, knowledge gaps, hypotheses, replaced versions and withdrawn proposals. It serves the page on 127.0.0.1, opens your default browser and prints the address with a per-launch token. Press Ctrl+C to stop; the sample database is deleted on exit. Use `--port 8765` for a fixed port and `--no-open` to skip the browser. No model, API key or online service is needed.

The page lists current decisions by theme, proposals, other memory types, earlier versions and recent changes. Each memory shows its state, its version timeline and the quote that supports it. Search matches keywords in memory text and filters by type, status (current, history, all) and theme. Press `/` or Ctrl+K to search.

| Control | Behaviour |
| --- | --- |
| Network | Listens on 127.0.0.1 only and rejects other `Host` headers |
| Session | Requires the token printed at launch, kept in an HttpOnly, SameSite=Strict cookie for that port |
| Requests | GET and HEAD by default. Imports and draft review each require explicit opt-in and same-origin POST. No endpoint accepts SQL or file paths |
| Sources | Returns only the quote linked to a memory, never the whole raw log. A source label that is not a verbatim part of its record, such as `Revision` in the v0.1 sample, is shown as "no citable excerpt" |

**To open your own database**, replace `project.db` with a trusted local file. Choose one command. Put both `--db` and `--model` before `browse`.

```sh
knowledgeql --db project.db browse
knowledgeql --db project.db --model .venv/e5 browse
```

The first command needs no model. If `KNOWLEDGEQL_E5_DIR` is set, the browser also tries to load that local model. The second command specifies the E5 directory explicitly. With compatible vectors, the selector beside the search field offers semantic ranking (語意排序). Use the same model that built the index. KnowledgeQL can check dimensions but cannot verify the model identity from the file.

- Keyword search is the default. Try 備份 or 登入 in the Chinese sample. One- and two-character queries always use literal matching.
- Semantic search filters by status, type and theme before ranking by cosine similarity. The page shows up to 100 results. Even unrelated items can appear, so check the status and excerpt. The page reports a fallback to keywords if E5 fails, dimensions differ or a filtered memory lacks a vector.
- The page identifies the file by name and format. It opens read-only by default and stays on disk after shutdown. `--demo` always opens the built-in sample. Even with v0.1 and `full`, the browser uses only `get_excerpt` for sources and withholds episodes containing the entire stored record. Old files and backups still contain plaintext. See [Browser imports](#browser-imports) to enable draft creation.

The page uses fixed-parameter queries that Python callers can use too. Each method returns JSON-ready dictionaries and takes no SQL.

| `KnowledgeQL` method | Returns |
| --- | --- |
| `search_current(query="", theme_id=None, memory_type="DECISION")` | Memories in effect now. The default lists current decisions only |
| `search_memories(query, theme_id, memory_type, status)` | `status` is `CURRENT`, `HISTORY` or `ANY`; `memory_type` is a type or `ANY`. Includes per-type and per-status counts. Pass `semantic=True` to use a configured encoder. `mode` reports the actual search method |
| `get_memory(id)` | One memory with its state and current neighbours in the same theme |
| `get_history(id)` | Every version linked through `supersedes_id`, oldest first, and the current one |
| `get_excerpt(id)` | Linked quotes, source IDs and metadata. `status` is `available`, `no_excerpt`, `no_source` or `unavailable` |
| `list_sources()`, `get_source(id)` | Cited sources and the memories citing a source, including version status. Neither returns raw text |
| `list_themes()`, `get_theme(id)`, `recent_changes(limit)`, `overview()` | Theme counts and relations, additions and replacements, and a home-page summary |

Keywords of three or more characters use the FTS5 trigram index. One- and two-character keywords, common in Chinese, use a literal substring match. Every keyword must appear. The [MCP server](#mcp-server) exposes `search_current`, `get_memory`, `get_history` and `get_excerpt` with the same results.

## Import and review memories

**v0.3 development features.** Run `python -m pip install -e .` from this checkout to use manual drafts, draft editing and approval without E5. The v0.2 snapshot above predates these features. Without a model, [create a draft by hand](#create-a-draft-by-hand), approve it and search by keyword.

Both the browser and CLI can stage drafts. Use `--manual` to draft locally without a model. Automatic drafting uses your own API key (BYOK) for OpenAI, Anthropic or Gemini. Approval and rejection are separate actions. MCP remains read-only.

### Set up a provider for automatic drafts

For the system credential store, run these commands from the checkout. Replace `openai` with `anthropic` or `gemini` as needed. Enter the key at the hidden prompt.

```sh
python -m pip install -e ".[byok]"
knowledgeql key set openai
knowledgeql key status
```

Alternatively, set `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` or `GEMINI_API_KEY` (also accepts `GOOGLE_API_KEY`) before launch. Environment variables take precedence. `knowledgeql key delete openai` removes only the system entry. Status reports the key source without displaying the secret or testing the API.

**Check what leaves your computer.** After confirmation the selected provider receives the entire masked document, including meeting minutes, and the masked current memories in that theme, excluding unconfirmed legacy entries. Masking can miss sensitive details. Use manual drafting if the material must stay local. The provider may charge for a request even if it times out. KnowledgeQL sends one request with no automatic retry or fallback. It uses the returned line numbers to extract quotes locally. Check each claim against its quote before approval.

### Browser imports

Use an existing v0.2 database or create a new one with `knowledgeql --db team.db init --theme Storage`. Enable provider selection and manual drafts at launch.

```sh
knowledgeql --db team.db browse --byok --review
```

1. Choose 匯入, select a provider under 建稿方式, choose a theme and paste text or select a UTF-8 file (64 KiB including any BOM). Add literal strings to mask, one per line.
2. Choose 預覽遮蔽結果. The browser sends the source to the local KnowledgeQL process for in-memory masking using the CLI rules. This step makes no model request or database write. Inspect the masked text, candidates, destination and retention policy. Expand the counts for line numbers and lengths. Return to edit (返回修改) or cancel (取消匯入) if needed.
3. Tick the consent box for this request and choose the button naming the provider. The browser resubmits the same bytes with a single-use receipt valid for ten minutes. KnowledgeQL checks the preview again before calling the model. Changes to the input or candidates invalidate confirmation. Only validated output produces a pending draft, which holds the full masked text until review.
4. Open 核對草稿與原文 or select 待審草稿 in the sidebar. Check the masked source, exact quotes, types and proposed changes. If a type, content or quote is wrong, choose 編輯草稿 first; see [Edit a draft](#edit-a-draft). Then choose 核准整批 to approve or 退回整批 to reject, then confirm. Approving a proposal records it as a proposal. Either decision clears the draft body. Alternatively run `knowledgeql --db team.db review 1` with the displayed ID. If the connection drops after confirmation, list pending drafts with `knowledgeql --db team.db review` before retrying.

The launch URL with `--review` grants access to **all pending masked drafts** in that database, including CLI drafts. Use `--byok` alone for import only. Use `--review` alone for review only. Add `--model .venv/e5` before `browse` to generate vectors on approval, or [index missing vectors later](#index-missing-vectors-later). The server checks the reviewed digest for both actions and rechecks the group on approval. Reject and reimport stale drafts.

The browser sends neither a filename nor a path. Sources use the name `web-import.txt` and the SHA-256 of the submitted bytes. Optional `--codes`, `--masks` and `--domains` files are loaded at startup. Restart to reload changes. Manual masks and `--masks` share a limit of 50 entries of 200 characters each. Use `--port` for the web page. Keep the launch URL private because it grants access to enabled features on this computer. Demo mode and v0.1 files stay read-only.

### Create a draft by hand

From this checkout, run `knowledgeql --db team.db browse --manual --review` without a model. With `--byok`, 建稿方式 defaults to 手動建立草稿，不呼叫模型.

Choose 預覽遮蔽結果, check the masked text, choose a type and action, enter the content and copy an exact quote from the masked source. Choose 確認建立草稿 to submit up to 32 changes. Correct validation errors within the original ten-minute preview window. The draft still needs review. You can approve without E5.

For the CLI, preview first and replace `PREVIEW_SHA256` with the returned `confirm` value. If the masked source contains 決定每天備份。, save this example as `changes.json`. Use `-` to read JSON from stdin.

```json
[{"quote":"決定每天備份。","type":"DECISION","content":"每天備份","action":"ADD","target_id":0}]
```

```sh
knowledgeql --db team.db import meeting.txt --manual
knowledgeql --db team.db import meeting.txt --manual --confirm PREVIEW_SHA256 --changes changes.json
```

### Accept a proposal, correct a typo or replace a decision

Select the action when drafting by hand or editing a pending draft. Only a person can choose ACCEPT or CORRECT.

- **提案通過 (ACCEPT)** Select the original proposal and quote the meeting that adopted it. The browser sets the type to DECISION. The archived proposal keeps its text and sources. Both records link to each other. Approving an ordinary new proposal still just records a proposal.
- **更正 (CORRECT)** Fix a transcription error and supply a reason of up to 500 characters. Queries for past effective dates also show the corrected text. Version history shows the earlier wording.
- **取代 (SUPERSEDE)** When the team changes course, select the previous decision and quote the new one. Approval ends the old interval and starts the next version.

Both `--changes` and `revise` accept this format. Here #1 is a proposal and #2 a decision. Both quotes must occur in the masked source.

```json
[
  {"action":"ACCEPT","target_id":1,"type":"DECISION","content":"Use DuckDB","quote":"We approved DuckDB."},
  {"action":"CORRECT","target_id":2,"type":"DECISION","content":"Use SQLite","quote":"The name is SQLite.","reason":"Missing final e"}
]
```

Run `knowledgeql --db team.db history 2` to inspect versions and events. If the theme changed, check the affected IDs, reject the stale draft and reimport.

### Edit a draft

The model can pick the wrong type, merge two points into one, or miss a replacement. Before approving, choose 編輯草稿 on the review page, or use `revise` in the CLI, to change a pending draft:

- Change the type, content and quote. The quote must be copied exactly from the masked source as one continuous passage.
- Choose add, add evidence, correct, replace or accept a proposal. Adding evidence, correcting and replacing require a current memory of the same type. The list shows masked candidates from the preview.
- Split one change in two, merge it with the next, delete it or add another. A merged quote covers both passages and the text between them.

On save the server checks every change as it does on import: the quote matches exactly, nothing repeats, and a replacement target exists and has the same type. Content or a correction reason that looks like a key, IP address, internal URL, customer code or masked text is refused; use the placeholder from the source instead. The checks use the rule files given when the page started, and `--codes`, `--masks` and `--domains` also work with `--review` alone. A failed save leaves the draft unchanged and points to the change that failed. A successful save issues a new digest, and the old one can no longer approve, reject or edit the draft. If the theme changed after the import, the draft can no longer be edited; reject it and import again.

Approval still writes the whole draft in one transaction. The draft counts its edits, and after approval or rejection only the count remains, not the text before or after. Approved corrections persist separately in `memory_events`. Anyone with history access can see the masked before and after text, reason, timestamp and episode ID. Corrections cannot erase old text. Older drafts without candidates can only target memories already selected by the model.

### Backdated effective dates and time zones

A decision made in May may only be recorded in December. Each change in a draft (manual staging, the draft editor, CLI `import` and `revise`) can carry `effective`:

- Omitted or an empty string: takes effect when approved.
- `"unknown"`: the effective date is unknown. The approval time is recorded and the page shows 生效日待確認.
- `"YYYY-MM-DD"`: takes effect at local midnight on that date. Pair it with a UTC offset such as `+08:00` or `+00:00`. The date cannot be later than today.

On the web page the 顯示時區 select supplies the offset: 臺灣時間 is `+08:00` and UTC is `+00:00`. The browser remembers the choice. CLI `import` and `revise` fill missing offsets from `--timezone`, which defaults to `+08:00`. A date is not allowed on a DUPLICATE.

```json
[{"quote": "5 月 4 日起改用 Redis 快取。", "type": "DECISION", "content": "改用 Redis 快取",
  "action": "ADD", "target_id": 0, "effective": "2026-05-04"}]
```

```sh
knowledgeql --db team.db import notes.txt --manual --confirm PREVIEW_SHA256 --changes changes.json --timezone +08:00
```

Four times are kept apart: the event date (the source's discussion or publication date), the import time (收錄於), the effective time (`valid_from`) and the approval time (核准於). Every memory approved from now on records its time basis in the new optional table `memory_times`: effective on approval, a stated date with its offset, or an unknown date. Older memories have no such row, and their page shows 舊資料：生效時間取自寫入時間，尚未確認. A memory with a stated date shows a line such as 生效日依紀錄補登（UTC+08:00）· 核准於 2026-12-20 16:45.

The recent-changes feed is ordered by approval time. A decision approved in December with effect from 4 May appears as 「12-20 核准 · 自 2026-05-04 起生效」. `VALID_AT` keeps UTC date semantics regardless of the display zone.

When a replacement or an acceptance states a date, the old version ends on that date instead of at approval. The date must be after the old version's start, otherwise the change is rejected with reason `overlap`. A correction can change only the effective date and leave the content and vector untouched. If the corrected memory followed an earlier version whose end equals its old start, that earlier end moves too, and the new date must be after the earlier version's start. The event records the old and new start with the reason, and version history shows 生效日由 2026-12-20 改為 2026-03-01. `"unknown"` is not allowed for a correction.

When approval would change any past validity period, the draft lists `affects`: the memory id, which end moves, and the before and after values. Approval is refused until you confirm, and nothing is written before then. Tick 「我已確認上述版本的生效期間要改動」 on the web page, pass `--confirm-overlap` on the CLI, or send `"overlap": true` to the API. Only a literal true counts. Any other value returns 409 `Overlap unconfirmed` with the affected ids. If another draft changes the dates first, other drafts on that theme go stale and need a new review.

```sh
knowledgeql --db team.db approve 2 --digest REVIEWED_SHA256 --confirm-overlap
```

When staging or revising on the web, a malformed date, a date later than today, a missing or invalid offset, or a date on a DUPLICATE returns reason `date`. A conflicting interval returns `overlap`. Responses carry only the position and reason, never the submitted text. Reconstructing everything the system knew at a past moment is out of scope.

### Sources and original documents

During import, optionally specify a title, type, discussion or publication date (`YYYY-MM-DD`), team or author, original URL and location (a page, section or timestamp). The source date is separate from ingestion and effective dates. Masking applies to titles, authors and locations. Check the metadata in the preview, especially identifiers in URLs. Metadata is excluded from model requests. Anything pasted into the body follows normal masking rules.

- **From a decision**, select the source name under its excerpt. If an HTTPS link is available, open it in a new tab with your existing permissions.
- **From a source**, search 來源 by title, date, team or issue key. Each source groups current decisions, pending proposals, other memories and previous or scheduled versions. One memory can cite multiple sources. Each approved batch is a separate source.
- **For local text**, choose the original UTF-8 file (up to 64 KiB) on the source page. When a SHA-256 is available the browser checks the bytes locally before showing the unmasked file. No upload occurs. Changes to line endings or BOM matter. Pasted text is hashed as submitted in UTF-8. Missing legacy metadata is never inferred from raw logs.
- **For collaboration tools**, paste a [Slack message permalink](https://docs.slack.dev/reference/methods/chat.getPermalink/) or [Jira or Confluence link](https://support.atlassian.com/migration/docs/supported-products-and-types-of-links). Common channel and message IDs, issue keys, spaces and page IDs are recognized offline. For other formats, choose the type and enter a location. No workspace sync or automatic fetch occurs. Use an HTTPS permalink without credentials, internal hosts, IP addresses, secrets or unnecessary query parameters. The browser service strips `atlOrigin`.

The following commands preview an import, list cited sources and show one source. Repeat the first command with the same options plus `--confirm` and the digest to stage. Replace 9 with an actual source ID.

```sh
knowledgeql --db team.db import meeting.txt --provider openai --source-type meeting --source-title "Storage review" --source-date 2026-04-08 --source-author "Platform" --source-location "Item 2"
knowledgeql --db team.db sources
knowledgeql --db team.db sources 9
```

Use `--source-url` for the original link. Types for `--source-type` are `meeting`, `chat`, `announcement`, `document`, `slack`, `jira`, `confluence` and `other`. Rejection clears draft metadata. Approval stores it under either retention policy, visible to readers including linked URLs. Existing format 2 files gain the optional `source_metadata` table when a draft with metadata is first approved.

### CLI import and review

From the repository root, use fresh paths for both files. The new database has group 1 and a 384-dimensional index. Existing KnowledgeQL databases get a review table on first successful import. Use an existing group.

```sh
knowledgeql --db team.db init --theme Storage
python -c "from pathlib import Path; Path('meeting.txt').open('x', encoding='utf8').write('We chose SQLite. We might try DuckDB.')"
knowledgeql --db team.db import meeting.txt --group 1 --provider openai
knowledgeql --db team.db import meeting.txt --group 1 --provider openai --confirm PREVIEW_SHA256
knowledgeql --db team.db review
knowledgeql --db team.db review 1
```

The first `import` sends and saves nothing. It prints the masked source, where each masked value was (line and length, never the value), the existing memories that would go with it and the destination URL and model, plus a `confirm` digest. Replace PREVIEW_SHA256 with that digest to send it. If the file, the rules or the group change, the digest no longer matches and nothing is sent; to cancel, just don't run the second command.

Masking happens in memory before anything is sent or stored. Values become placeholders such as `[KEY-1]`, `[IP-1]`, `[URL-1]`, `[CODE-1]` and `[MASK-1]`, and the same value always gets the same placeholder. Built-in rules cover common key and token formats, private keys, JWTs, values after `password=`, `token:` or `密碼：`, mixed letter-and-digit strings of 32 or more characters, IPv4 and IPv6 addresses, and internal addresses: private IPs, localhost, single-label hosts, `.internal`, `.corp`, `.lan`, `.local` and similar suffixes, and UNC paths. Add your own with files of one entry per line, `#` for comments: `--codes` takes customer-code regular expressions, `--masks` exact text to mask and `--domains` internal domain suffixes. Use files rather than command-line text so the values stay out of shell history. Pass the same files to both commands. The rules lean toward masking too much, but they are only patterns: check the preview and add anything they miss to `--masks`.

Drafts, raw logs, memories, the keyword index and the encoder only ever see the masked text; the original values are not stored. If the model output contains anything that looks like a key, an address or a customer code, or one of the original values, nothing is saved.

Import accepts one nonempty UTF-8 document or transcript up to 64 KiB and at most 32 claims. Keep the whole request within the model context. Review the returned ID, source, exact quotes, types, targets, before values and line diffs. An exact quote proves the text exists, not that the claim follows from it.

| Action | What approval does |
| --- | --- |
| ADD | Insert a new active memory |
| DUPLICATE | Link new evidence to the existing memory without changing its content |
| ACCEPT | Archive the proposal and create a separate decision linked to it |
| CORRECT | Record the before and after text and reason, keeping the ID, type and effective interval |
| SUPERSEDE | End the old version and create a linked successor at the same UTC second |

KnowledgeQL compares same-type content within the current group after Unicode NFC and whitespace normalization. The LLM proposes semantic duplicates and explicit replacements. Unknown, repeated or incompatible targets fail validation. If an item is wrong, edit the draft, or run `knowledgeql --db team.db reject 1` and reimport. To edit, save the `changes` from `review 1` as a JSON file, keep `quote`, `type`, `content`, `action` and `target_id` in each (plus `reason` only for corrections), make the changes and run the command below. It applies the same checks as [Edit a draft](#edit-a-draft) and prints the new digest. Use `-` as the file name to read from stdin.

```sh
knowledgeql --db team.db revise 1 changes.json --digest REVIEWED_SHA256
```

Approval is all-or-nothing. Replace 1 with the actual review ID and REVIEWED_SHA256 with the full digest from the reviewed output.

```sh
knowledgeql --db team.db approve 1 --digest REVIEWED_SHA256
knowledgeql --db team.db query "SELECT id, content FROM current_memories WHERE type = 'DECISION'"
knowledgeql --db team.db evidence 1
```

If configured, E5 prepares vectors before the write lock. Inside BEGIN IMMEDIATE the writer rechecks the pending digest and group snapshot. A stale batch must be rejected and reimported. A version must have been active for at least one timestamp tick before replacement. One transaction commits the raw source, quoted episodes, links, versions, FTS5, any generated vectors and review state. Failures roll back the batch. Use the returned memory ID for evidence.

`memory_reviews` is excluded from the query allowlist. Restrict database file access.

### Index missing vectors later

To approve without E5, omit `--model` and unset `KNOWLEDGEQL_E5_DIR`. The approval result’s `pending` field counts new or corrected memories in this batch that still need vectors, including replacements and decisions created from proposals. A correction removes the vector for the old text. Adding evidence leaves existing vectors intact.

Check database-wide progress with the first command. Local E5 indexing requires a writable v0.2 database and a 384-dimensional index. Before running the second, follow [Local semantic search](#local-semantic-search) to install the optional packages and download E5 if needed. Use the same model that built any existing vectors.

```sh
knowledgeql --db team.db index-status
knowledgeql --db team.db --model .venv/e5 rebuild-index
knowledgeql --db team.db index-status
```

`index-status` reports `total`, `indexed` and `pending` counts across the database, including older versions.

The CLI command `rebuild-index` fills only missing vectors and commits each one separately. Rerun it to pick up memories added during indexing. An encoder error stops the command. Once you fix the error, the next run resumes from the remaining gaps.

| Field | What `rebuild-index` counts |
| --- | --- |
| `indexed` | Vectors written in this run |
| `skipped` | Memories skipped because data changed during indexing |
| `pending` | Memories still missing vectors across the database |
| `blocked` | Unconfirmed legacy memories included in `pending`. Indexing never sends these to the model. Review them, run `confirm-legacy` for those you approve, then rerun `rebuild-index`. |

The search page reports vector coverage. If any filtered memory lacks a vector, the browser falls back to keywords. SQL `SEMANTIC_MATCH` only matches indexed memories.

### Retention and clearing

New databases default to the `excerpts` policy: after approval they keep only the checked, masked quotes, the original file name and the SHA-256 of the original file, not the source itself. To also keep the masked source in full, create the database with `knowledgeql --db team.db init --retention full`. The policy is set at creation; `check` reports it and how many raw logs still hold text.

`evidence`, Python `get_evidence` and the MCP tool of the same name add `kept` to every source: `full` means the text is there, `excerpt` means only a quote checked word for word, and `reference` means only a reference, such as the old label "Revision". For the last two `raw_log` is null, and asking for the source never sends the full text. To compare with the original, find your own copy with `reference` and `sha256`.

A pending draft has to keep the masked source so a reviewer can read it. Once approved or rejected, `memory_reviews` keeps only the outcome, time, model, masking counts and the number of claims; the source and the claim text are cleared and `review` cannot show them again. The digest binds approval to the reviewed payload. It does not authenticate the reviewer.

Clearing works at three levels:

| Scope | What happens and its limits |
| --- | --- |
| Rows | Once cleared, neither queries nor `review` can read them |
| Leftovers in the database file | Writes turn on SQLite `secure_delete`, so freed pages are overwritten with zeros and the old text is not left in the file |
| Copies outside the file | The rollback journal of a transaction may stay on disk after it is deleted; file-system snapshots, cloud sync and backups keep the version they saw. Only deleting or rotating those copies removes them |


Run the test command above with `KNOWLEDGEQL_E5_DIR=.venv/e5`, `KNOWLEDGEQL_LLM_PORT=8080` and `KNOWLEDGEQL_LLM=qwen` set in your environment to include experimental local extraction tests. The CLI and browser use BYOK for automatic imports. The default suite uses a loopback test server, fixed vectors and injected database failures.

## Upgrade a v0.1 database

These commands are not in a release yet; install from a checkout to use them. Files created by v0.1.0 carry no format version, so this version treats them as format v0.1 and opens them read-only. Queries, evidence and MCP work as before. `import`, `approve` and `reject` refuse, and `import` stops before it calls the model. To keep importing, convert the file into a new one. Conversion only reads the original; it never changes or deletes it.

```sh
knowledgeql --db team.db check
knowledgeql --db team.db upgrade-plan plan.json
knowledgeql --db team.db upgrade --plan plan.json team-v2.db
knowledgeql --db team-v2.db check
```

`check` reports the format, whether writes are allowed, row counts, review batches and integrity problems. `upgrade-plan` writes JSON that lists every memory with `action` set to `pending`. Set each one to one of these:

| action | After conversion |
| --- | --- |
| keep | Copied and used as before |
| pending | Copied and visible to queries, but not sent to the model, matched or replaced during imports until confirmed |
| drop | Not copied, nor any raw log that only this memory links to |

Conversion stops if a kept memory replaces a dropped one; keep both or drop both. A plan only applies to the file it was written from, so write a new plan after any change to that file. Review batches are not carried over; import any unapproved source again in the new file.

Conversion writes a temporary file in the same folder, compares every table with the original and checks integrity and foreign keys before renaming it to the requested name. If any step fails the temporary file is deleted and the original still opens. An existing output file is never overwritten.

Imports compare new sources against pending memories only after you confirm them:

```sh
knowledgeql --db team-v2.db confirm-legacy 2 3
knowledgeql --db team-v2.db confirm-legacy --all
```

**The old file and its backups still hold plain text.** The original file and any backup or copy of it keep every raw log in plain text; conversion does not change or delete them. What the new file keeps follows `retention` in the plan: the default `excerpts` keeps only quotes found word for word in their raw log plus a reference and SHA-256 for each raw log; `full` keeps the linked raw logs in full. Old labels such as "Revision" become references, not quotes. `check`, `upgrade-plan` and `upgrade` say so on stderr or in the JSON `notice`. Once the new file works, decide how long to keep the original and its backups, and restrict access to them.

v0.1.0 can query the converted file, so you can go back to it. Do not import or approve with v0.1.0 in the new file, because it ignores pending memories.

## Install the v0.1.0 release

If you only need the CLI and MCP, you can also install the v0.1.0 release. Activate a fresh Python 3.12+ virtual environment. The commands below install the [KnowledgeQL v0.1.0 wheel](https://github.com/MarkHungBuddha/KnowledgeQL/releases/download/v0.1.0/knowledgeql-0.1.0-py3-none-any.whl) from GitHub Releases. A [Python source distribution (sdist)](https://github.com/MarkHungBuddha/KnowledgeQL/releases/download/v0.1.0/knowledgeql-0.1.0.tar.gz) is also available.

```sh
python -m pip install "https://github.com/MarkHungBuddha/KnowledgeQL/releases/download/v0.1.0/knowledgeql-0.1.0-py3-none-any.whl"
python -m pip check
knowledgeql --db demo.db init
knowledgeql --db demo.db query "SELECT count(*) FROM current_memories"
```

Expect a count of zero. Create the bundled sample separately with `knowledgeql --db sample.db demo`. Existing databases remain compatible. Launch MCP with `python -m knowledgeql` and use `KNOWLEDGEQL_DB` and `KNOWLEDGEQL_E5_DIR` for configuration.

## CLI quick start

Run these commands once from the repository root with a fresh `sample.db`. The first command creates a small fixture with two-dimensional vectors. Subsequent queries open it read-only. Leave `KNOWLEDGEQL_E5_DIR` unset for this fixture.

```sh
knowledgeql --db sample.db demo
knowledgeql --db sample.db schema
knowledgeql --db sample.db query "SELECT id, content FROM current_memories WHERE type = 'DECISION'"
knowledgeql --db sample.db explain "SELECT m.id FROM memories m WHERE VALID_AT(m.valid_from, m.valid_to, '2026-06-01')"
knowledgeql --db sample.db evidence 2
```

The query returns `{"columns": ["id", "content"], "rows": [[2, "SQLite"]]}`. Run `python -m knowledgeql` in place of `knowledgeql` if needed. Put global options before the command. Use `KNOWLEDGEQL_DB` instead of `--db`, or pass `-` to query or explain to read UTF-8 SQL from stdin. Successful commands print JSON. Errors go to stderr with a nonzero exit code.

## MCP server

Run `knowledgeql --db sample.db serve` over stdio, or let an MCP client start the process. For clients using the following configuration format, replace both paths with absolute paths. On Windows, use a Python executable such as `C:/projects/KnowledgeQL/.venv/Scripts/python.exe`.

```json
{
  "mcpServers": {
    "knowledgeql": {
      "command": "/absolute/path/to/.venv/bin/python",
      "args": ["-m", "knowledgeql", "--db", "/absolute/path/to/sample.db", "serve"]
    }
  }
}
```

| MCP tool | CLI | Result |
| --- | --- | --- |
| `describe_schema()` | `schema` | Tables, columns, examples, memory types and model availability |
| `query_memory(sql)` | `query SQL` | Columns and positional rows, including duplicate column names. BLOBs return only their length in bytes |
| `explain_query(sql)` | `explain SQL` | Rewritten SQLite and parameter types. No execution, query plan or embedding inference |
| `get_evidence(memory_id)` | `evidence ID` | Linked episodes and raw logs, ordered by episode time and ID. Missing memories have `found=false`. Unlinked memories have `found=true` and empty sources |
| `search_current(query="", theme_id=None, memory_type="DECISION", limit=50)` | — | Memories in effect now, as on the local web page. Up to five keywords. The default lists current decisions only; `memory_type` takes another type or `ANY` |
| `get_memory(memory_id)` | — | One memory with its state and current neighbours in the same theme |
| `get_history(memory_id)` | — | Every version linked through `supersedes_id`, oldest first, and `current_id` |
| `get_excerpt(memory_id)` | — | Only the quotes linked to the memory and their source IDs, never the rest of the raw log. `status` is `available`, `no_excerpt`, `no_source` or `unavailable` |

The last four tools take no SQL and return the same JSON as the `KnowledgeQL` methods behind `browse`. Add `--tools fixed` after `serve` to expose only those four, so the client cannot run SQL or read whole raw logs through `query_memory` or `get_evidence`. The default, `--tools all`, exposes all eight.

```json
"args": ["-m", "knowledgeql", "--db", "/absolute/path/to/sample.db", "serve", "--tools", "fixed"]
```

The host selects one database at startup. No network listener is opened. With `--tools all`, connect only trusted clients since queries and evidence can expose original conversations. With `--tools fixed`, clients still read memory text and linked quotes. Treat stored text as untrusted input. For semantic queries, use a database indexed with the matching model and add `--model /absolute/path/to/e5` before `query` or `serve`. The test suite starts real CLI and MCP subprocesses. Setting `KNOWLEDGEQL_E5_DIR` enables the optional model tests on both transports.

## Local semantic search

Install the optional dependencies and download the [quantized multilingual E5 Small model](https://huggingface.co/Xenova/multilingual-e5-small) once. The script checks the SHA-256 of each file at a pinned revision. Inference uses only local files. Set `KNOWLEDGEQL_E5_DIR` to `.venv/e5` before running the tests to include the English and Traditional Chinese integration test.

```sh
python -m pip install -r requirements-local.txt
python scripts/download_e5.py
```

Run this example in the project root with a fresh `demo.db`. Only the setup code needs write access.

```python
from contextlib import closing
import sqlite3
from knowledgeql import initialize
from knowledgeql.embedding import LocalE5, rebuild_index
from knowledgeql.reader import query_memory
from knowledgeql.transpiler import transpile

model = LocalE5(".venv/e5")
with closing(sqlite3.connect("demo.db")) as db:
    initialize(db, model.dimensions)
    with db:
        db.execute("INSERT INTO themes VALUES (7, 'Storage')")
        db.execute("""INSERT INTO memories VALUES
            (1, 'We chose SQLite', 'DECISION', 'ACTIVE', NULL, 0, NULL, 7)""")
        rebuild_index(db, model)

sql = """
SELECT m.id, m.content FROM current_memories AS m
WHERE m.type = 'DECISION'
  AND SEMANTIC_MATCH(m.content, 'Which database?', 5) > 0.5
  AND IN_RELATED_GROUPS(m.group_id, 7, 'HARD_CONSTRAINT', 2)
"""
print(transpile(sql, model).sql)
print(query_memory("demo.db", sql, model))
```

[Multilingual E5](https://huggingface.co/intfloat/multilingual-e5-small) uses separate query and passage prefixes. LocalE5 truncates to 512 tokens, averages token representations and produces 384 dimensions. KnowledgeQL normalizes vectors before binding. Use the same model for indexing and search. To replace all vectors after direct table edits or a model change, use the Python function `knowledgeql.embedding.rebuild_index` above. The CLI command `rebuild-index` only fills gaps. A different dimension needs a new vector table. The two-dimensional test fixture is incompatible with E5.

`transpile` returns SQL and bound parameters for inspection. `query_memory` compiles its input independently and returns tuples. Omit the encoder for queries without SEMANTIC_MATCH. To use another local encoder, implement `dimensions`, `query(text)` and `passage(text)` as in [Encoder](https://github.com/MarkHungBuddha/KnowledgeQL/blob/main/knowledgeql/embedding.py).

## Query entry points

Agents should start with `current_memories`. This view includes ACTIVE memories within their validity window, including open proposals. Filter by type for confirmed decisions. Use `memories` for audits and historical queries across all versions.

<!-- example:entries -->
```sql
SELECT id, content FROM current_memories WHERE type = 'DECISION';
SELECT id, content, status, supersedes_id FROM memories ORDER BY id;
```

The tests run both sides of each rewrite below against the same fixtures.

## Stack

Python's sqlite3 driver connects to SQLite. [SQLGlot](https://sqlglot.com/sqlglot.html) parses and rewrites queries. SQLite handles joins, filtering, sorting and recursion. [sqlite-vec](https://alexgarcia.xyz/sqlite-vec/features/knn.html) handles vector search and FTS5 handles keyword search. The CLI and FastMCP server share a read-only query interface.

If distributing a single executable becomes a priority, evaluate Go with the [CGO or WASM bindings](https://alexgarcia.xyz/sqlite-vec/go.html). Verify SQLite dialect support, alias resolution and generated SQL against the same fixtures before switching. Model weights also need a distribution plan.

## Storage

| Layer | Tables and purpose |
| --- | --- |
| L1 | Append-only `raw_logs` records a source reference and SHA-256, and the text only under the `full` policy |
| L2 | `episodes` holds quotes; `verbatim` marks those checked word for word on storage. Read for verification only |
| L3 | Each row in `memories` holds one claim. `memories_vec.rowid` matches `memories.id`. `memory_episode_links` points to source episodes |
| L4 | `themes` defines topics. `memories.group_id` references `themes.id`. `theme_edges` records directed relationships |

`memories.type` accepts DECISION, FACT, RULE, PROPOSAL, GAP or HYPOTHESIS. Current `status` is ACTIVE, SUPERSEDED or ARCHIVED. A new version points to its predecessor through `supersedes_id`. Set the previous version's `valid_to` when replacing or archiving it.

## v0.1 query syntax

Use extension predicates at the top level of WHERE joined by AND. SEMANTIC_MATCH also supports descending sort order. Qualify columns with aliases and pass arguments by position. The rewriter validates column origins, literal types and ranges, rejects ambiguous references and allocates distinct parameter and CTE names. Each pair shows KnowledgeQL followed by SQLite.

### 1. Semantic similarity

With two arguments, return every match above the threshold. Embed the query once and bind it to `:q`. Use nonzero vectors from the same model and dimension as the index. Similarity equals one minus cosine distance and ranges from −1 to 1. Memories without vectors cannot match.

<!-- example:exact -->
```sql
SELECT m.id FROM memories AS m
WHERE m.type = 'DECISION' AND SEMANTIC_MATCH(m.content, 'database') > 0.8;
```

<!-- example:exact-sql -->
```sql
SELECT m.id FROM memories AS m
WHERE m.type = 'DECISION' AND m.id IN (
  SELECT rowid FROM memories_vec
  WHERE 1 - vec_distance_cosine(embedding, :q) > :threshold
);
```

The optional third argument k limits candidates to the nearest k vectors globally (range 1–100). Declare `distance_metric=cosine` on the vector column. Outer filters apply after KNN. If the nearest 20 entries are proposals and the 21st is a qualifying decision, this query returns no rows. Use an outer ORDER BY to specify result order.

<!-- example:knn -->
```sql
SELECT m.id FROM memories AS m
WHERE m.type = 'DECISION' AND SEMANTIC_MATCH(m.content, 'database', 20) > 0.8;
```

<!-- example:knn-sql -->
```sql
SELECT m.id FROM memories AS m
WHERE m.type = 'DECISION' AND m.id IN (
  SELECT rowid FROM memories_vec
  WHERE embedding MATCH :q AND k = :k AND 1 - distance > :threshold
);
```

For the five closest **eligible** decisions, filter first and rank the remaining rows. This computes exact cosine scores for indexed candidates and can cost more than global KNN. Use an explicit alias and DESC on ungrouped rows without DISTINCT. Missing vectors are excluded. Use a secondary key for ties.

<!-- example:rank -->
```sql
SELECT m.id FROM current_memories AS m
WHERE m.type = 'DECISION'
ORDER BY SEMANTIC_MATCH(m.content, 'database') DESC, m.id LIMIT 5;
```

### 2. Validity at a point in time

VALID_AT avoids ambiguity with AS aliases in FROM. Convert midnight UTC on the given date to Unix seconds and bind it to `:t`. Timestamps use Unix seconds. Intervals include the start and exclude the end. A NULL end is open-ended. Omitting this predicate on `memories` keeps all versions.

<!-- example:valid -->
```sql
SELECT m.id FROM memories AS m
WHERE VALID_AT(m.valid_from, m.valid_to, '2026-06-01');
```

<!-- example:valid-sql -->
```sql
SELECT m.id FROM memories AS m
WHERE m.valid_from <= :t AND (m.valid_to IS NULL OR :t < m.valid_to);
```

Historical queries must avoid an implicit `status = 'ACTIVE'` filter because a decision may have been replaced later. Reconstructing what the system knew at the time would also require transaction history.

### 3. Related groups

IN_RELATED_GROUPS takes the group column, starting group, edge type and hop limit (range 0–4). Follow outgoing HARD_CONSTRAINT edges from group 7 for up to two hops, including the starting group. Other WHERE conditions still apply.

<!-- example:groups -->
```sql
SELECT m.id FROM memories AS m
WHERE IN_RELATED_GROUPS(m.group_id, 7, 'HARD_CONSTRAINT', 2);
```

<!-- example:groups-sql -->
```sql
WITH RECURSIVE fq_groups(id, depth) AS (
  SELECT :seed, 0
  UNION
  SELECT e.to_group_id, g.depth + 1
  FROM fq_groups AS g JOIN theme_edges AS e ON e.from_group_id = g.id
  WHERE e.edge_type = :edge AND g.depth < :hops
)
SELECT m.id FROM memories AS m
WHERE m.group_id IN (SELECT id FROM fq_groups);
```

UNION deduplicates nodes at each depth. The hop limit bounds cycles and IN prevents duplicate memories. Merge generated CTEs into any existing WITH clause.

## Read-only controls and milestones

1. Parse exactly one SELECT with an optional WITH clause. Check nested queries, tables and functions against allowlists before and after rewriting. Reject multiple statements, writes following WITH, ATTACH, PRAGMA and load_extension.
2. Open SQLite with [mode=ro](https://sqlite.org/uri.html), load only the designated sqlite-vec extension during startup and disable extension loading immediately. Use query_only, the [SQLite authorizer](https://sqlite.org/c3ref/set_authorizer.html), execution deadlines and row limits.
3. Phases 0–1 cover storage, fixtures, proposal filtering, version boundaries, vector thresholds, KNN omissions, cycles and read-only enforcement. Phase 2 adds the CLI and MCP tools `describe_schema`, `query_memory`, `explain_query` and `get_evidence`. Phase 3 adds memory extraction, replacement detection and diff review.

Use a trusted database file. The reader accepts a subset of SQLite SELECT, including joins, CTEs, subqueries, common aggregates and FTS5 MATCH. The [AST allowlist](https://github.com/MarkHungBuddha/KnowledgeQL/blob/main/knowledgeql/transpiler.py) reserves `fq_` identifiers and rejects caller-supplied placeholders. Use explicit aliases on base memory tables for extension calls. Input is limited to 32,768 characters. By default the reader raises on more than 1,000 rows and checks a two-second SQLite execution budget via a progress handler. This is a cooperative limit and excludes embedding time. Read-only access still exposes all allowed tables, including raw logs.

## Run the tests locally

From a checkout of [KnowledgeQL](https://github.com/MarkHungBuddha/KnowledgeQL), use Python 3.12+ with SQLite built with FTS5 and loadable extensions. After creating the virtual environment, run the activation command for your platform.

```sh
python -m venv .venv
```

On macOS, use `uv venv --managed-python --python 3.14 --seed .venv` instead of the command above if your Python lacks SQLite extension support. Run `.\.venv\Scripts\Activate.ps1` in Windows PowerShell or `source .venv/bin/activate` on macOS and Linux.

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
```

The default test suite uses fixed vectors and needs no model download.
