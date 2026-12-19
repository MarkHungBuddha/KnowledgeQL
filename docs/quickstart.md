# KnowledgeQL quick start

English · [繁體中文](quickstart.zh-TW.md) · [README](../README.md)

**Which database did the team choose?** Find the current decision and the sentence behind it in a local web page, then let Codex, Claude Code, GitHub Copilot or Grok Build query the same data. The demo uses synthetic records. You need Python 3.12+, plus one local client to connect an agent. No model download or KnowledgeQL API key is required.

## 1. Prepare the demo once

Start in an empty directory with a fresh virtual environment. Keep the same terminal open for the remaining steps. The bundled `demo` refuses to overwrite `agent-demo.db`. The commands below install the v0.2 development build from a GitHub snapshot (commit `ad56eea`, not yet released). The web page and MCP both use it. If you only need MCP, you can install the released [KnowledgeQL v0.1.0 wheel](https://github.com/MarkHungBuddha/KnowledgeQL/releases/download/v0.1.0/knowledgeql-0.1.0-py3-none-any.whl) instead.

**Windows PowerShell**

```powershell
python -m venv .venv
$py = (Resolve-Path .venv/Scripts/python.exe).Path
$db = Join-Path $PWD "agent-demo.db"
Remove-Item Env:KNOWLEDGEQL_E5_DIR -ErrorAction SilentlyContinue
& $py -m pip install "https://github.com/MarkHungBuddha/KnowledgeQL/archive/ad56eea0d7e07e7b69e74f6e93eef18a98b004b2.zip"
& $py -m knowledgeql --db "$db" demo
& $py -m knowledgeql --db "$db" query "SELECT id, content FROM current_memories WHERE type = 'DECISION'"
```

**macOS / Linux** · [uv](https://docs.astral.sh/uv/getting-started/installation/)

```bash
uv venv --managed-python --python 3.14 --seed .venv
py="$PWD/.venv/bin/python"
db="$PWD/agent-demo.db"
unset KNOWLEDGEQL_E5_DIR
"$py" -m pip install "https://github.com/MarkHungBuddha/KnowledgeQL/archive/ad56eea0d7e07e7b69e74f6e93eef18a98b004b2.zip"
"$py" -m knowledgeql --db "$db" demo
"$py" -m knowledgeql --db "$db" query "SELECT id, content FROM current_memories WHERE type = 'DECISION'"
```

Check that the query returns

```json
{"columns": ["id", "content"], "rows": [[2, "SQLite"]]}
```

## 2. Look it up in the local web page

**Windows PowerShell**

```powershell
& $py -m knowledgeql browse --demo
```

**macOS / Linux**

```bash
"$py" -m knowledgeql browse --demo
```

Your browser opens a page served only on 127.0.0.1, and the terminal prints the address with a per-launch token. This is a separate synthetic sample in Traditional Chinese, kept in a temporary folder and unrelated to `agent-demo.db`. Try to answer the four questions below. Open a memory to see its version history and source excerpt.

| Question | Expected answer |
| --- | --- |
| Which database is in use now? | SQLite, the current decision |
| What was used before? | PostgreSQL, replaced |
| Has DuckDB been approved? | No, it is still a proposal |
| Which sentence shows the database changed? | 「本機資料庫改用 SQLite，取代 PostgreSQL。」 ("The local database switches to SQLite, replacing PostgreSQL.") |

The record does not say why PostgreSQL was replaced, and the page does not make up a reason. Press Ctrl+C to stop. The sample database is deleted on exit.

To open your own database, import and review, see [Start with the local web page](../README.md#start-with-the-local-web-page-v02-development-snapshot) and [Import and review memories](../README.md#import-and-review-memories) in the README.

## 3. Choose one client

The variables hold absolute paths. Run only the command for your client. It starts KnowledgeQL over stdio, so you do not need a separate server terminal. If `knowledgeql` is already registered, use a different server name.

### [Codex](https://developers.openai.com/codex/mcp)

```sh
codex mcp add knowledgeql -- "$py" -m knowledgeql --db "$db" serve
codex mcp list
```

Reopen Codex. In the CLI, check `/mcp`.

### [Claude Code](https://code.claude.com/docs/en/mcp)

First `cd` into the project where you use Claude Code. Local scope keeps the registration private to that project on this computer.

```sh
claude mcp add --transport stdio --scope local knowledgeql -- "$py" -m knowledgeql --db "$db" serve
claude mcp get knowledgeql
```

### [GitHub Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers)

```sh
copilot mcp add knowledgeql -- "$py" -m knowledgeql --db "$db" serve
```

Start a new Copilot CLI session and check `/mcp`. For VS Code, see below.

### [Grok Build Terminal UI](https://docs.grok.com/build/features/mcp-servers)

```sh
grok mcp add knowledgeql -- "$py" -m knowledgeql --db "$db" serve
grok mcp doctor knowledgeql
```

Use Grok Build on the machine with the database. A hosted web chat cannot launch this local Python command directly.

### [VS Code Copilot](https://code.visualstudio.com/docs/agents/run/manage-mcp-servers) / [Grok Build Agents Window](https://docs.grok.com/build/agents-window/mcp)

Use `.mcp.json` at the workspace root for native Copilot sessions or `.cursor/mcp.json` for Grok Build. Merge the `knowledgeql` entry into any existing `mcpServers`. Replace the two paths with the output of `echo "$py"` and `echo "$db"`. On Windows use forward slashes, for example `C:/projects/KnowledgeQL/.venv/Scripts/python.exe`. Keep personal paths out of Git. Review the launch command before trusting it.

```json
{
  "mcpServers": {
    "knowledgeql": {
      "command": "/absolute/path/KnowledgeQL/.venv/bin/python",
      "args": ["-m", "knowledgeql", "--db", "/absolute/path/KnowledgeQL/agent-demo.db", "serve"]
    }
  }
}
```

## 4. Paste this into a new conversation

> Use KnowledgeQL's describe_schema, then query_memory to find the current database DECISION. Exclude proposals and superseded versions. Call get_evidence with the returned ID. Give me the decision, memory ID and original quote. If tools are unavailable, say so instead of guessing.

Expect **SQLite, memory 2**. PostgreSQL was superseded and DuckDB is a proposal. The original log reads

> Switch to SQLite. Consider DuckDB. Run offline.

## Before using real data

- All MCP tools are read-only. Use `explain_query` to inspect SQL. Add `--tools fixed` after `serve` to expose only `search_current`, `get_memory`, `get_history` and `get_excerpt`, which take no SQL and return linked quotes instead of whole raw logs. The prompt above needs the default tool set, because this sample's source is a label, not a citable quote. Follow the [review workflow](../README.md#import-and-review-memories) to create your own database and update the client path.
- The demo uses two-dimensional vectors. Do not connect E5 to it. For an E5-indexed database add `--model /absolute/path/to/e5` before `serve`.
- **Tool results may reach your client's model provider**, including full original conversations. Only connect data you are allowed to share.
- In WSL, SSH or containers, check that Python and the database are accessible where the MCP process runs.
