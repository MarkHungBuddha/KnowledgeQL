# KnowledgeQL 快速上手

[English](quickstart.md) · 繁體中文 · [README](../README.zh-TW.md)

**團隊最後選了哪個資料庫？** 先在本機網頁找出目前有效的決策和支持它的原話，再讓 Codex、Claude Code、GitHub Copilot 或 Grok Build 查同一份資料。範例使用模擬資料，只需要 Python 3.12 以上版本，連線 AI 工具時另需一款本機用戶端。免下載模型，KnowledgeQL 也不需要 API 金鑰。

## 1. 建立範例資料庫

請在空白目錄建立新的虛擬環境，並在同一個終端機完成後續步驟。`demo` 會使用套件內建的範例，不會覆寫既有的 `agent-demo.db`。以下指令從 GitHub 快照安裝 v0.2 開發版（commit `ad56eea`，尚未發行），網頁和 MCP 都用這一版。只需要 MCP 時，也可以改裝已發行的 [KnowledgeQL v0.1.0 wheel](https://github.com/MarkHungBuddha/KnowledgeQL/releases/download/v0.1.0/knowledgeql-0.1.0-py3-none-any.whl)。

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

確認查詢結果如下。

```json
{"columns": ["id", "content"], "rows": [[2, "SQLite"]]}
```

## 2. 在本機網頁查範例

**Windows PowerShell**

```powershell
& $py -m knowledgeql browse --demo
```

**macOS / Linux**

```bash
"$py" -m knowledgeql browse --demo
```

瀏覽器會開啟只在 127.0.0.1 提供服務的網頁，終端機也會印出含本次存取碼的網址。這是另一份繁中合成資料，放在暫存資料夾，和 `agent-demo.db` 無關。用關鍵字 `SQLite` 搜尋，點開「本機資料庫改用 SQLite」查看版本沿革和來源摘錄。再到提案清單找 `DuckDB`。

| 核對項目 | 範例內容 |
| --- | --- |
| 現行資料庫 | SQLite，現行決策 |
| 前一版資料庫 | PostgreSQL，已被取代 |
| DuckDB | 仍是提案 |
| 變更依據 | 「本機資料庫改用 SQLite，取代 PostgreSQL。」 |

紀錄沒有寫換掉 PostgreSQL 的原因。看完按 Ctrl+C 停止，範例資料庫會一併刪除。

要開自己的資料庫、匯入和審核，請見 README 的[從本機網頁開始](../README.zh-TW.md#從本機網頁開始v02-開發快照)和[匯入與審核記憶](../README.zh-TW.md#匯入與審核記憶)。

## 3. 選一款工具連線

變數已保存絕對路徑。只需執行所用工具的指令。用戶端會透過 stdio 啟動 KnowledgeQL，不必另開終端機執行伺服器。若已有名為 `knowledgeql` 的伺服器，請替這次的連線另取名稱。

### [Codex](https://developers.openai.com/codex/mcp)

```sh
codex mcp add knowledgeql -- "$py" -m knowledgeql --db "$db" serve
codex mcp list
```

重新開啟 Codex。使用 CLI 時，可輸入 `/mcp` 檢查連線。

### [Claude Code](https://code.claude.com/docs/en/mcp)

先用 `cd` 切換到你使用 Claude Code 的專案目錄。`local` 設定只適用於這台電腦上的該專案。

```sh
claude mcp add --transport stdio --scope local knowledgeql -- "$py" -m knowledgeql --db "$db" serve
claude mcp get knowledgeql
```

### [GitHub Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers)

```sh
copilot mcp add knowledgeql -- "$py" -m knowledgeql --db "$db" serve
```

重新啟動 Copilot CLI，輸入 `/mcp` 檢查。若使用 VS Code，可改用下方設定。

### [Grok Build Terminal UI](https://docs.grok.com/build/features/mcp-servers)

```sh
grok mcp add knowledgeql -- "$py" -m knowledgeql --db "$db" serve
grok mcp doctor knowledgeql
```

請在存放資料庫的電腦上使用 Grok Build。雲端網頁對話無法直接執行這條本機 Python 指令。

### [VS Code Copilot](https://code.visualstudio.com/docs/agents/run/manage-mcp-servers) / [Grok Build Agents Window](https://docs.grok.com/build/agents-window/mcp)

Copilot 原生工作階段使用工作區根目錄的 `.mcp.json`，Grok Build 使用 `.cursor/mcp.json`。若已有 `mcpServers`，請只加入 `knowledgeql` 這一項。用 `echo "$py"` 和 `echo "$db"` 查看兩個實際路徑，再替換下方範例。Windows 請使用正斜線，例如 `C:/projects/KnowledgeQL/.venv/Scripts/python.exe`。不要將個人路徑提交到 Git。用戶端詢問是否信任時，請先核對啟動指令。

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

## 4. 在新對話中貼上這段話

> 請先呼叫 KnowledgeQL 的 describe_schema，再用 query_memory 查出目前有效的資料庫決策。排除提案和已被取代的版本，用查到的 ID 呼叫 get_evidence。請列出決策、記憶編號與原文。若無法使用工具，請直接告訴我，不要猜測。

查詢結果應為 **SQLite，記憶編號 2**。PostgreSQL 已被取代，DuckDB 仍是提案。原始紀錄如下。

> Switch to SQLite. Consider DuckDB. Run offline.

## 換成自己的資料前

- MCP 工具全都只能讀取資料。可用 `explain_query` 檢查轉譯結果。在 `serve` 後加上 `--tools fixed`，就只開放 `search_current`、`get_memory`、`get_history` 和 `get_excerpt`：不接受 SQL，只回傳連結的引文，不回傳整份原始紀錄。上方提示需要預設的完整工具組，因為這份範例的來源只是標籤，沒有可引用的原文片段。請依[匯入與審核流程](../README.zh-TW.md#匯入與審核記憶) 另建資料庫，核准資料後再更新用戶端的資料庫路徑。
- 範例使用二維向量，不能直接搭配 E5。若資料庫已用 E5 建立索引，在 `serve` 前加上 `--model /模型目錄的絕對路徑`。
- **資料庫在本機，查詢結果仍可能傳到雲端。** 工具可能回傳整段原始對話，用戶端也可能將它送給模型供應商。請只連接允許分享的資料庫。
- 使用 WSL、SSH 或容器時，請確認啟動 MCP 程序的環境能存取 Python 和資料庫。
