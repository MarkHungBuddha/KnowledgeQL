# FactQL × Codex, Claude Code, Copilot & Grok

English · [繁體中文](quickstart.zh-TW.md) · [README](../README.md)

**Which database did the team choose?** Ask your coding agent to find the current decision and quote the source. The demo uses synthetic records. You need Git, Python 3.12+ and one local client. No model download or FactQL API key is required.

## 1. Prepare the demo once

**Avoid `pip install factql`.** The [similarly named PyPI project](https://pypi.org/project/factql/) is unrelated. These steps install the local checkout with `pip install -e .` so the sample SQL is available. If you only need the CLI, [install the GitHub wheel](../README.md#install-v010) in a separate environment.

Clone the repository or open your existing checkout. Choose one platform and use the same terminal through step 2. Use a fresh virtual environment. The database creation command refuses to overwrite `agent-demo.db`.

```sh
git clone https://github.com/MarkHungBuddha/FactQL.git
cd FactQL
```

**Windows PowerShell**

```powershell
python -m venv .venv
$py = (Resolve-Path .venv/Scripts/python.exe).Path
$db = Join-Path $PWD "agent-demo.db"
Remove-Item Env:FACTQL_E5_DIR -ErrorAction SilentlyContinue
& $py -m pip install -e .
& $py -c "import pathlib,sqlite3,factql; p=pathlib.Path('agent-demo.db'); p.touch(mode=0o600,exist_ok=False); c=sqlite3.connect(p); factql.initialize(c,2); c.executescript(pathlib.Path('tests/sample.sql').read_text(encoding='utf8')); c.close()"
& $py -m factql --db "$db" query "SELECT id, content FROM current_memories WHERE type = 'DECISION'"
```

**macOS / Linux** · [uv](https://docs.astral.sh/uv/getting-started/installation/)

```bash
uv venv --managed-python --python 3.14 --seed .venv
py="$PWD/.venv/bin/python"
db="$PWD/agent-demo.db"
unset FACTQL_E5_DIR
"$py" -m pip install -e .
"$py" -c "import pathlib,sqlite3,factql; p=pathlib.Path('agent-demo.db'); p.touch(mode=0o600,exist_ok=False); c=sqlite3.connect(p); factql.initialize(c,2); c.executescript(pathlib.Path('tests/sample.sql').read_text(encoding='utf8')); c.close()"
"$py" -m factql --db "$db" query "SELECT id, content FROM current_memories WHERE type = 'DECISION'"
```

Check that the query returns

```json
{"columns":["id","content"],"rows":[[2,"SQLite"]]}
```

## 2. Choose one client

The variables hold absolute paths. Run only the command for your client. It starts FactQL over stdio, so you do not need a separate server terminal. If `factql` is already registered, use a different server name.

### [Codex](https://developers.openai.com/codex/mcp)

```sh
codex mcp add factql -- "$py" -m factql --db "$db" serve
codex mcp list
```

Reopen Codex. In the CLI, check `/mcp`.

### [Claude Code](https://code.claude.com/docs/en/mcp)

First `cd` into the project where you use Claude Code. Local scope keeps the registration private to that project on this computer.

```sh
claude mcp add --transport stdio --scope local factql -- "$py" -m factql --db "$db" serve
claude mcp get factql
```

### [GitHub Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers)

```sh
copilot mcp add factql -- "$py" -m factql --db "$db" serve
```

Start a new Copilot CLI session and check `/mcp`. For VS Code, see below.

### [Grok Build Terminal UI](https://docs.grok.com/build/features/mcp-servers)

```sh
grok mcp add factql -- "$py" -m factql --db "$db" serve
grok mcp doctor factql
```

Use Grok Build on the machine with the database. A hosted web chat cannot launch this local Python command directly.

### [VS Code Copilot](https://code.visualstudio.com/docs/agents/run/manage-mcp-servers) / [Grok Build Agents Window](https://docs.grok.com/build/agents-window/mcp)

Use `.mcp.json` at the workspace root for native Copilot sessions or `.cursor/mcp.json` for Grok Build. Merge the `factql` entry into any existing `mcpServers`. Replace the two paths with the output of `echo "$py"` and `echo "$db"`. On Windows use forward slashes, for example `C:/projects/FactQL/.venv/Scripts/python.exe`. Keep personal paths out of Git. Review the launch command before trusting it.

```json
{
  "mcpServers": {
    "factql": {
      "command": "/absolute/path/FactQL/.venv/bin/python",
      "args": ["-m", "factql", "--db", "/absolute/path/FactQL/agent-demo.db", "serve"]
    }
  }
}
```

## 3. Paste this into a new conversation

> Use FactQL's describe_schema, then query_memory to find the current database DECISION. Exclude proposals and superseded versions. Call get_evidence with the returned ID. Give me the decision, memory ID and original quote. If tools are unavailable, say so instead of guessing.

Expect **SQLite, memory 2**. PostgreSQL was superseded and DuckDB is a proposal. The original log reads

> Switch to SQLite. Consider DuckDB. Run offline.

## Before using real data

- The four MCP tools are read-only. Use `explain_query` to inspect SQL. Follow the [review workflow](../README.md#import-and-review-memories) to create your own database and update the client path.
- The demo uses two-dimensional vectors. Do not connect E5 to it. For an E5-indexed database add `--model /absolute/path/to/e5` before `serve`.
- **Tool results may reach your client's model provider**, including full original conversations. Only connect data you are allowed to share.
- In WSL, SSH or containers, check that Python and the database are accessible where the MCP process runs.
