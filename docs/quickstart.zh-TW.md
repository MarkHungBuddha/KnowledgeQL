# FactQL × Codex, Claude Code, Copilot & Grok

[English](quickstart.md) · 繁體中文 · [README](../README.zh-TW.md)

**團隊最後選了哪個資料庫？** 讓你的 AI 工具找出目前有效的決策，並引用當時的原話。範例使用模擬資料，只需要 Git、Python 3.12 以上版本和一款本機用戶端。免下載模型，FactQL 也不需要 API 金鑰。

## 1. 建立範例資料庫

**請勿執行 `pip install factql`。** [PyPI 上的同名套件](https://pypi.org/project/factql/) 屬於另一個專案。以下步驟會從本機原始碼執行 `pip install -e .`，方便使用範例 SQL。若只需要 CLI，可在獨立環境中[安裝 GitHub 發行檔](../README.zh-TW.md#安裝-v010)。

下載專案。若已有 FactQL，直接進入專案根目錄即可。選擇對應平台的指令，用新的虛擬環境操作，並在同一個終端機完成第二步。建立資料庫的指令不會覆寫既有的 `agent-demo.db`。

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

確認查詢結果如下。

```json
{"columns":["id","content"],"rows":[[2,"SQLite"]]}
```

## 2. 選一款工具連線

變數已保存絕對路徑。只需執行所用工具的指令。用戶端會透過 stdio 啟動 FactQL，不必另開終端機執行伺服器。若已有名為 `factql` 的伺服器，請替這次的連線另取名稱。

### [Codex](https://developers.openai.com/codex/mcp)

```sh
codex mcp add factql -- "$py" -m factql --db "$db" serve
codex mcp list
```

重新開啟 Codex。使用 CLI 時，可輸入 `/mcp` 檢查連線。

### [Claude Code](https://code.claude.com/docs/en/mcp)

先用 `cd` 切換到你使用 Claude Code 的專案目錄。`local` 設定只適用於這台電腦上的該專案。

```sh
claude mcp add --transport stdio --scope local factql -- "$py" -m factql --db "$db" serve
claude mcp get factql
```

### [GitHub Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers)

```sh
copilot mcp add factql -- "$py" -m factql --db "$db" serve
```

重新啟動 Copilot CLI，輸入 `/mcp` 檢查。若使用 VS Code，可改用下方設定。

### [Grok Build Terminal UI](https://docs.grok.com/build/features/mcp-servers)

```sh
grok mcp add factql -- "$py" -m factql --db "$db" serve
grok mcp doctor factql
```

請在存放資料庫的電腦上使用 Grok Build。雲端網頁對話無法直接執行這條本機 Python 指令。

### [VS Code Copilot](https://code.visualstudio.com/docs/agents/run/manage-mcp-servers) / [Grok Build Agents Window](https://docs.grok.com/build/agents-window/mcp)

Copilot 原生工作階段使用工作區根目錄的 `.mcp.json`，Grok Build 使用 `.cursor/mcp.json`。若已有 `mcpServers`，請只加入 `factql` 這一項。用 `echo "$py"` 和 `echo "$db"` 查看兩個實際路徑，再替換下方範例。Windows 請使用正斜線，例如 `C:/projects/FactQL/.venv/Scripts/python.exe`。不要將個人路徑提交到 Git。用戶端詢問是否信任時，請先核對啟動指令。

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

## 3. 在新對話中貼上這段話

> 請先呼叫 FactQL 的 describe_schema，再用 query_memory 查出目前有效的資料庫決策。排除提案和已被取代的版本，用查到的 ID 呼叫 get_evidence。請列出決策、記憶編號與原文。若無法使用工具，請直接告訴我，不要猜測。

正確答案是 **SQLite，記憶編號 2**。PostgreSQL 已被取代，DuckDB 仍是提案。原始紀錄如下。

> Switch to SQLite. Consider DuckDB. Run offline.

## 換成自己的資料前

- 四個 MCP 工具都只能讀取資料。可用 `explain_query` 檢查轉譯結果。請依[匯入與審核流程](../README.zh-TW.md#匯入與審核記憶) 另建資料庫，核准資料後再更新用戶端的資料庫路徑。
- 範例使用二維向量，不能直接搭配 E5。若資料庫已用 E5 建立索引，在 `serve` 前加上 `--model /模型目錄的絕對路徑`。
- **資料庫在本機，查詢結果仍可能傳到雲端。** 工具可能回傳整段原始對話，用戶端也可能將它送給模型供應商。請只連接允許分享的資料庫。
- 使用 WSL、SSH 或容器時，請確認啟動 MCP 程序的環境能存取 Python 和資料庫。
