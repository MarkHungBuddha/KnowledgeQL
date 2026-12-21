# KnowledgeQL

> [!IMPORTANT]
> **KnowledgeQL 已於 2026 年 12 月 21 日終止開發。** 最後一個正式版本是 v0.1.0。v0.2 和 v0.3 的功能未正式發行，相關原始碼與文件保留供參考。

[MIT 授權](https://github.com/MarkHungBuddha/KnowledgeQL/blob/main/LICENSE) · [發布前驗收與安全性審查](https://github.com/MarkHungBuddha/KnowledgeQL/blob/main/docs/validation.zh-TW.md) · [CI](https://github.com/MarkHungBuddha/KnowledgeQL/actions/workflows/ci.yml)

[English](https://github.com/MarkHungBuddha/KnowledgeQL/blob/main/README.md) · 繁體中文 · [開發計畫（歷史紀錄）](docs/roadmap.zh-TW.md)

**[快速上手](https://github.com/MarkHungBuddha/KnowledgeQL/blob/main/docs/quickstart.zh-TW.md)** · 免下載模型，在本機網頁查範例的決策和原文，或讓 Codex、Claude Code、GitHub Copilot 與 Grok Build 查同一份資料。

KnowledgeQL 把專案裡的決策、提案、規則和事實存成記憶，每筆都連回當時的原文。接手專案的人能查出現在採用什麼、之前用什麼、哪個方案還沒通過，以及根據哪段紀錄。

適合在自己電腦上管理專案知識的開發者。一般使用者在本機網頁瀏覽、匯入和審核，熟悉 SQL 的人用 CLI，AI Agent 透過唯讀的 MCP 工具查詢。人和 Agent 查的是同一份資料，版本和來源一致。資料庫存在本機。手動建稿不會外送資料。自動建稿需自備 API 金鑰，確認後才會把遮蔽過的資料送給指定的供應商。

## 從本機網頁開始（v0.2 開發快照）

網頁屬於 v0.2，尚未發行，v0.1.0 發行版沒有這個功能。請在 Python 3.12 以上版本的虛擬環境中，從 GitHub 快照安裝後開啟範例：

```sh
python -m pip install "https://github.com/MarkHungBuddha/KnowledgeQL/archive/ad56eea0d7e07e7b69e74f6e93eef18a98b004b2.zip"
knowledgeql browse --demo
```

在專案目錄開發時，可改用 `python -m pip install -e .`，詳見[在本機執行測試](#在本機執行測試)。

指令會在暫存資料夾建立一份繁中合成知識庫，共 8 個主題、41 筆記憶和 29 份原始紀錄，涵蓋決策、提案、規則、事實、資料缺口、假設、被取代的舊版和撤回的提案。網頁只在 127.0.0.1 提供服務，啟動後會開啟預設瀏覽器，並在終端機印出含本次啟動存取碼的網址。按 Ctrl+C 停止，範例資料庫會一併刪除。加上 `--port 8765` 可固定連接埠，`--no-open` 則不自動開啟瀏覽器。不需要模型、API 金鑰或任何線上服務。

網頁依主題列出現行決策，也能瀏覽提案、其他類型的記憶、舊版本與最近變更。每筆記憶都會標出狀態、版本沿革和支持它的那句原文。搜尋比對記憶內容中的關鍵字，可依類型、狀態（現行、歷史、全部）和主題篩選。按 `/` 或 Ctrl+K 可直接搜尋。

| 項目 | 做法 |
| --- | --- |
| 網路 | 只監聽 127.0.0.1，拒絕其他 `Host` 標頭 |
| 工作階段 | 需要啟動時印出的存取碼，存成該連接埠專用的 HttpOnly、SameSite=Strict Cookie |
| 請求 | 預設只接受 GET 和 HEAD。匯入和審核須分別啟用，兩者都只接受同源 POST。沒有任何端點接受 SQL 或檔案路徑 |
| 來源 | 只回傳與記憶連結的那句引文，不回傳整份原始紀錄。若來源片段不是原文的逐字內容（例如 v0.1 範例的 `Revision`），畫面會標示「尚無可引用的摘錄」 |

**開啟自己的資料庫**時，請把 `project.db` 換成可信任的本機檔案。以下兩種啟動方式擇一，`--db` 和 `--model` 都放在 `browse` 前面。

```sh
knowledgeql --db project.db browse
knowledgeql --db project.db --model .venv/e5 browse
```

第一行只用關鍵字，不必下載模型。若已設定 `KNOWLEDGEQL_E5_DIR`，程式也會嘗試載入該目錄的模型。第二行指定本機 E5 目錄。資料庫已有相容向量時，可在搜尋框旁切換「語意排序」。請使用建立索引時的模型，程式只能檢查向量維度，無法從檔案確認模型身分。

- 預設用關鍵字搜尋。輸入「備份」或「登入」就能查到繁中範例的現行決策。即使選了語意排序，一、兩個字仍逐字比對。
- 語意排序先篩選狀態、類型與主題，再依餘弦相似度排列，最多列出前 100 筆。搜尋結果可能與問題無關，請點開核對狀態和摘錄。模型無法使用、向量維度不符或篩選後有項目缺少向量時，畫面會說明已改用關鍵字搜尋。
- 網頁會顯示檔名與格式，預設唯讀，關閉時會保留原檔。`--demo` 一律開啟內建範例。v0.1 和 `full` 檔案也只透過 `get_excerpt` 提供摘錄，片段包含整份原文時不顯示。舊檔與備份仍有明文。要匯入草稿，請見[網頁匯入](#網頁匯入)。

網頁背後是固定參數的查詢，Python 也能直接呼叫。每個方法都回傳可轉成 JSON 的字典，不接受 SQL。

| `KnowledgeQL` 方法 | 回傳內容 |
| --- | --- |
| `search_current(query="", theme_id=None, memory_type="DECISION")` | 目前有效的記憶。預設只列現行決策 |
| `search_memories(query, theme_id, memory_type, status)` | `status` 可為 `CURRENT`、`HISTORY` 或 `ANY`，`memory_type` 可指定類型或 `ANY`。另附各類型和各狀態的筆數。可加 `semantic=True` 使用已設定的編碼器，`mode` 回報實際搜尋方式 |
| `get_memory(id)` | 單筆記憶、狀態，以及同主題的其他現行記憶 |
| `get_history(id)` | 沿 `supersedes_id` 連起來的所有版本，由舊到新排列，並指出現行版本 |
| `get_excerpt(id)` | 連結的引文、來源編號和來源資訊。`status` 為 `available`、`no_excerpt`、`no_source` 或 `unavailable` |
| `list_sources()`、`get_source(id)` | 已有記憶引用的來源，以及引用某一來源的記憶和版本狀態。均不回傳原始紀錄全文 |
| `list_themes()`、`get_theme(id)`、`recent_changes(limit)`、`overview()` | 主題筆數與關聯、新增和取代紀錄，以及首頁摘要 |

三個字以上的關鍵字使用 FTS5 trigram 索引，一、兩個字的關鍵字（中文很常見）改用字面比對。多個關鍵字都要出現才算符合。[MCP 伺服器](#mcp-伺服器)也提供 `search_current`、`get_memory`、`get_history` 和 `get_excerpt`，結果和網頁相同。

## 匯入與審核記憶

**v0.3 開發版**　要使用手動建稿、編輯草稿或先核准再補建向量，請在這份原始碼的根目錄執行 `python -m pip install -e .`。上方的 v0.2 快照尚未包含這些功能。沒有安裝任何模型時，可直接[手動建立草稿](#手動建立草稿)，核准後就能用關鍵字搜尋。

網頁和 CLI 都能建立待審草稿。手動建稿用 `--manual`，不用模型。自動建稿需自備 API 金鑰（BYOK），可選 OpenAI、Anthropic 或 Gemini。核准和退回都要另外操作，MCP 工具維持唯讀。

### 設定自動建稿用的金鑰

要把金鑰存進系統金鑰庫，請在專案根目錄執行以下指令。依需要把 `openai` 換成 `anthropic` 或 `gemini`。等終端機提示再輸入金鑰，輸入時畫面不會顯示金鑰。

```sh
python -m pip install -e ".[byok]"
knowledgeql key set openai
knowledgeql key status
```

也可以在啟動前設定環境變數 `OPENAI_API_KEY`、`ANTHROPIC_API_KEY` 或 `GEMINI_API_KEY`（也接受 `GOOGLE_API_KEY`）。程式會優先使用環境變數。`knowledgeql key delete openai` 只會刪除系統金鑰庫裡的金鑰。`key status` 只列出金鑰來源，不顯示金鑰，也不會連線測試。

**送出前請核對資料。** 你確認後，指定的供應商會收到遮蔽後的全文，包括會議紀錄，以及同主題目前有效且已遮蔽的記憶，尚未確認的舊資料會排除。規則可能漏遮敏感內容，資料不能外送時請用手動建稿。請求即使逾時也可能計費。KnowledgeQL 只送一次，失敗時不會自動重試或改送其他模型。模型回傳行號後，程式在本機擷取引文。核准前請逐筆確認草稿是否符合原意。

### 網頁匯入

請先準備 v0.2 資料庫。若要從空白資料庫開始，可用新檔名執行 `knowledgeql --db team.db init --theme Storage`。以下指令會啟用手動建稿、雲端建稿和草稿審核。

```sh
knowledgeql --db team.db browse --byok --review
```

1. 點「匯入」，在「建稿方式」選擇供應商，再選主題，貼上文字或選取 UTF-8 文字檔。來源上限為 64 KiB，包含 BOM。要補遮人名、客戶名稱等文字，請在「另外遮蔽的文字」每行填一項。
2. 點「預覽遮蔽結果」。瀏覽器把原始內容送到本機 KnowledgeQL，在記憶體中套用與 CLI 相同的規則。此時不呼叫模型，也不寫入資料庫。請核對遮蔽後的原文、既有記憶、目的地和保存政策。展開遮蔽統計可看行號與字數。需要補遮就點「返回修改」，也可取消匯入。
3. 勾選同意這次外送資料，再點標有供應商名稱的建稿按鈕。瀏覽器會再送一次相同內容到本機服務。確認碼限用一次，10 分鐘內有效。程式重新檢查預覽，內容或候選有變動就停止。模型回覆通過檢查後才會建立草稿。待審期間會保留遮蔽後的全文。
4. 點「核對草稿與原文」，或從導覽選單進入「待審草稿」。逐筆核對遮蔽後的原文、摘錄、類型和預計變更。類型、內容或摘錄不對時，先點「編輯草稿」修改，見[編輯草稿](#編輯草稿)。確認無誤後點「核准整批」或「退回整批」，最後按確認。核准提案只會把它收錄為提案。核准或退回後，系統會清除草稿本文。
5. 也可以用 `knowledgeql --db team.db review 1` 查閱草稿，將 1 換成畫面顯示的編號。若送出後斷線，先用 `knowledgeql --db team.db review` 查詢待審清單，以免重複匯入。

加上 `--review` 後，持有啟動網址的人能查看和審核這份資料庫的**所有待審草稿**，包括 CLI 建立的草稿和遮蔽後的全文。只想匯入就省略 `--review`。只想審核就用 `--review`，省略 `--byok`。要在核准時一併建立向量，可在 `browse` 前加上 `--model .venv/e5`，也可以[稍後補建向量索引](#稍後補建向量索引)。核准和退回都會核對草稿摘要值。核准時若主題內容已變更，請退回再重新匯入。

網頁匯入統一使用檔案參照 `web-import.txt`，並保留來源位元組的 SHA-256。瀏覽器不傳檔名或路徑。啟動時可另外指定 `--codes`、`--masks`、`--domains`，規則檔改動後需重啟。網頁補遮和 `--masks` 合計最多 50 項，每項最多 200 字。`--port` 指定網頁的連接埠。請勿分享啟動網址，取得網址的人可在本機使用已啟用的功能。`--demo` 和 v0.1 舊檔不開放匯入。

### 手動建立草稿

在這份原始碼中執行 `knowledgeql --db team.db browse --manual --review`，不需要模型。若已用 `--byok` 開啟網頁，「建稿方式」預設為「手動建立草稿，不呼叫模型」。

點「預覽遮蔽結果」，核對原文後選擇類型和動作，填寫內容，再從遮蔽後的原文複製一段作為摘錄。每份草稿最多 32 筆。點「確認建立草稿」後，若有一筆沒通過檢查，可在原本的 10 分鐘內修正再送。建稿後仍須審核。核准時不必載入 E5。

CLI 先預覽，再用回傳的 `confirm` 取代下方的 `PREVIEW_SHA256`。例如，若遮蔽後的原文含有「決定每天備份。」，可將下列 JSON 存成 `changes.json`。檔名用 `-` 可從標準輸入讀取。

```json
[{"quote":"決定每天備份。","type":"DECISION","content":"每天備份","action":"ADD","target_id":0}]
```

```sh
knowledgeql --db team.db import meeting.txt --manual
knowledgeql --db team.db import meeting.txt --manual --confirm PREVIEW_SHA256 --changes changes.json
```

### 提案通過、更正與取代

在「匯入」手動建稿，或在待審草稿點「編輯草稿」，逐筆選擇動作。模型不會自行選擇「提案通過」或「更正」。

- **提案通過**　例如團隊本週決定採用上週提出的 DuckDB 方案。選擇原提案，摘錄本週通過的決議，填寫決策內容。網頁會把類型設為決策。原提案保留原文與來源，封存後可從歷史版本查到。單純核准一筆新增提案，仍只會收錄提案。
- **更正**　例如把漏字的 SQLit 改成 SQLite。請填寫更正原因，最多 500 字。查過去的生效日也會看到更正後的內容，可到「版本沿革」核對更正前的文字。
- **取代**　例如團隊決定從 SQLite 改用 PostgreSQL。選原決策，填入新的做法與摘錄，核准後舊版結束、新版生效。

CLI 的 `--changes` 和 `revise` 使用相同格式。下例假設提案是 #1、要更正的決策是 #2，兩段摘錄都出自這次匯入的遮蔽後原文。

```json
[
  {"action":"ACCEPT","target_id":1,"type":"DECISION","content":"採用 DuckDB","quote":"團隊決定採用 DuckDB。"},
  {"action":"CORRECT","target_id":2,"type":"DECISION","content":"使用 SQLite","quote":"原紀錄應為 SQLite。","reason":"漏打字母 e"}
]
```

用 `knowledgeql --db team.db history 2` 查看版本和修訂紀錄。若主題已變更，請先核對有異動的編號，再退回過期草稿並重新匯入。

### 編輯草稿

模型可能判錯類型、把兩件事寫成一筆，或漏掉取代關係。核准前可以在網頁點「編輯草稿」，或用 CLI 的 `revise` 修改待審草稿：

- 改類型、內容和原文摘錄。摘錄必須逐字出自遮蔽後的原文，而且是連續的一段。
- 新增、補上來源、更正、取代或記錄提案通過。選單只列出預覽時已遮蔽的候選記憶。補上來源、更正和取代都要選同類型的現行記憶。
- 拆成兩筆、和下一筆合併、刪除一筆或新增一筆。合併時，摘錄會涵蓋兩段原文和中間的文字。

儲存時，伺服器會用匯入時的標準重新檢查每一筆：摘錄是否逐字相符、有沒有重複、取代對象是否存在且類型相同。內容或更正原因看起來含有金鑰、IP、內部網址、客戶代碼或要遮蔽的文字時也會拒收，請改用原文裡的遮蔽代碼。檢查依啟動網頁時的規則檔，只加 `--review` 時也能指定 `--codes`、`--masks`、`--domains`。沒通過時草稿完全不變，畫面會標出是第幾筆。通過後會產生新的審核摘要，舊摘要不能再用來核准、退回或修改。主題內容在匯入後有變動時不能修改，請退回後重新匯入。

核准時仍是整份草稿在同一筆交易中寫入。草稿會記下修改次數，核准或退回後只留次數，不留修改前後的內容。已核准的更正另存於 `memory_events`，包含遮蔽後的前後內容、原因、時間和摘錄編號，讀取版本沿革的人都看得到。更正無法刪除舊文字。較早建立的草稿沒有保存候選記憶，只能選模型原本指定的記憶。

### 補登生效日與時區

決策可能是 5 月定的，12 月才有人補進來。手動建稿、編輯草稿和 CLI 的每一筆變更都可以填 `effective`：

- 省略或空字串：核准時生效。
- `"unknown"`：生效日不明。系統記下核准時間，頁面標為「生效日待確認」。
- `"YYYY-MM-DD"`：從該日當地午夜起生效。日期須搭配 UTC 偏移，例如 `+08:00` 或 `+00:00`，而且不能晚於今天。

網頁用「顯示時區」選單決定偏移，臺灣時間是 `+08:00`，UTC 是 `+00:00`，瀏覽器會記住上次的選擇。CLI 的 `import` 和 `revise` 以 `--timezone` 補上缺少的偏移，預設 `+08:00`。重複項目不能帶日期。

```json
[{"quote": "5 月 4 日起改用 Redis 快取。", "type": "DECISION", "content": "改用 Redis 快取",
  "action": "ADD", "target_id": 0, "effective": "2026-05-04"}]
```

```sh
knowledgeql --db team.db import notes.txt --manual --confirm PREVIEW_SHA256 --changes changes.json --timezone +08:00
```

系統分開保存四種時間：事件發生的日期（來源的討論或發布日期）、匯入時間（收錄於）、生效時間（`valid_from`）和核准時間（核准於）。之後核准的每一筆記憶都會在新增的選用資料表 `memory_times` 記下時間依據：核准時生效、使用者指定日期（連同偏移）或日期不明。較早的資料沒有這筆紀錄，記憶頁顯示「舊資料：生效時間取自寫入時間，尚未確認」。已指定日期的記憶頁會顯示「生效日依紀錄補登（UTC+08:00）· 核准於 2026-12-20 16:45」這類說明。

最近變更依核准時間排序。12 月核准、從 5 月 4 日起生效的決策，會列為「12-20 核准 · 自 2026-05-04 起生效」。`VALID_AT` 仍以 UTC 日期計算，不受顯示時區影響。

取代和提案通過若指定日期，舊版就在該日結束，不再等到核准。日期必須晚於舊版的開始日，否則該筆被拒收，原因是 `overlap`。更正可以只改生效日，內容不變，向量也保留。被更正的記憶若是接續前一版，而且前一版的結束日等於它原本的開始日，前一版的結束日會一起移動，新日期須晚於前一版的開始日。事件紀錄會留下修改前後的開始日和原因，版本沿革顯示「生效日由 2026-12-20 改為 2026-03-01」。更正不能使用 `"unknown"`。

只要核准會改動任何過去的生效區間，草稿就會列出 `affects`：記憶編號、哪一端的日期要移動，以及修改前後的值。確認前不能核准，也不會寫入任何資料。網頁要勾選「我已確認上述版本的生效期間要改動」，CLI 加 `--confirm-overlap`，API 的請求內容帶 `"overlap": true`。只認字面的 true，其他值回 409 `Overlap unconfirmed` 並列出受影響的編號。若另一份草稿先改了日期，同一主題的其他草稿會失效，須重新審核。

```sh
knowledgeql --db team.db approve 2 --digest REVIEWED_SHA256 --confirm-overlap
```

網頁建稿或修改時，日期格式錯誤、晚於今天、偏移缺漏或無效，或在重複項目上填日期，伺服器回報原因 `date`。區間衝突回報 `overlap`。回應只帶位置與原因，不含輸入的文字。完整重建「當時系統知道什麼」不在這次範圍內。

### 來源管理與原文追溯

在「匯入」填入來源名稱、類型、討論或發布日期、團隊或發布者、原文連結與位置。各欄都可留白。日期用 `YYYY-MM-DD`，和收錄日期、決策生效日分開記錄。名稱、團隊、位置會套用遮蔽規則。預覽時請檢查來源資訊，尤其是網址中的識別碼。來源欄位不會附在模型請求中，但貼進來源文字的內容仍按一般規則處理。

- **從決策找原文**　打開記憶，在「來源摘錄」點來源名稱可查相關記憶。有 HTTPS 連結時，點「開啟原文」會另開分頁，仍須具備原平台的存取權限。
- **從討論查結果**　打開「來源」，輸入會議名稱、日期、團隊或議題編號。點開一份來源，分別查看現行決策、尚未核准的提案、其他記憶及歷史版本。範例的 #29 連回 4 月 8 日的「介面討論」，同一場會議還訂了首頁載入時間的規則。一筆記憶可引用多份來源，每次核准的匯入各自保留一筆來源。
- **核對本機文字檔**　有 SHA-256 時可選取當初的 UTF-8 文字檔（上限 64 KiB）。瀏覽器在本機比對檔案位元組，相符才顯示你選取的未遮蔽原文。檔案不會上傳。換行或 BOM 不同就無法通過。只有貼上文字時，比對的是送出文字的 UTF-8 位元組。舊檔缺少的資料不會從原文猜測。
- **引用工作平台**　貼上 [Slack 訊息永久連結](https://docs.slack.dev/reference/methods/chat.getPermalink/)或 [Jira 與 Confluence 連結](https://support.atlassian.com/migration/docs/supported-products-and-types-of-links)。程式在本機辨認常見的頻道與訊息編號、Jira 議題編號或 Confluence 空間與頁面編號。其他格式可手選類型並填位置。程式不抓取網頁，也不同步工作區。請使用無須攜帶權杖的 HTTPS 網址，移除多餘的查詢參數。含帳密、內部主機、IP 或疑似敏感字串的連結會遭拒，`atlOrigin` 會自動移除。

CLI 可用以下指令預覽、列出來源或查指定編號。確認時重複第一行的所有參數並加上 `--confirm` 和確認碼。請把範例的 9 換成實際來源編號。

```sh
knowledgeql --db team.db import meeting.txt --provider openai --source-type meeting --source-title "Storage review" --source-date 2026-04-08 --source-author "Platform" --source-location "Item 2"
knowledgeql --db team.db sources
knowledgeql --db team.db sources 9
```

`--source-url` 可指定原文連結。`--source-type` 可填 `meeting`、`chat`、`announcement`、`document`、`slack`、`jira`、`confluence` 或 `other`。來源資訊會存入待審草稿，退回即清除。核准後，兩種保存政策都會保留來源資訊，能讀取記憶的人也能看到連結。格式 2 舊檔在第一次核准帶有來源資訊的草稿時才新增 `source_metadata` 表。

### CLI 匯入與審核

在專案根目錄執行以下指令。請確認兩個檔案都尚未建立。新資料庫會建立群組 1 和 384 維索引。既有 KnowledgeQL 資料庫會在首次成功匯入時新增審核表，請指定現有群組。

```sh
knowledgeql --db team.db init --theme Storage
python -c "from pathlib import Path; Path('meeting.txt').open('x', encoding='utf8').write('We chose SQLite. We might try DuckDB.')"
knowledgeql --db team.db import meeting.txt --group 1 --provider openai
knowledgeql --db team.db import meeting.txt --group 1 --provider openai --confirm PREVIEW_SHA256
knowledgeql --db team.db review
knowledgeql --db team.db review 1
```

第一次執行 `import` 不會送出或儲存任何資料，只會列出遮蔽後的原文、每處遮蔽的位置（行號和字數，不顯示原值）、會一起送出的既有記憶、目的地網址和模型，以及確認碼 `confirm`。把 PREVIEW_SHA256 換成這個確認碼，才會真正送出。檔案、規則或群組有變動時，確認碼就對不上，程式不會送出任何資料。要取消，不執行第二道指令即可。

遮蔽在送出或儲存之前完成，全程只在記憶體中處理。原值會換成 `[KEY-1]`、`[IP-1]`、`[URL-1]`、`[CODE-1]`、`[MASK-1]` 這類代號，同一個值一律用同一個代號。內建規則涵蓋常見的金鑰與權杖格式、私鑰、JWT、`password=`、`token:`、`密碼：` 後面的值、32 字元以上英數混合的字串、IPv4 和 IPv6 位址，以及內部位址：私有 IP、localhost、單段主機名稱、`.internal`、`.corp`、`.lan`、`.local` 等後綴和 UNC 路徑。自訂規則寫在檔案裡，一行一筆，`#` 開頭是註解：`--codes` 放客戶代碼的正規表示式，`--masks` 放要遮蔽的固定文字，`--domains` 放內部網域後綴。規則用檔案提供，敏感字串才不會留在 shell 歷史。兩道指令要帶相同的規則檔。規則偏向多遮，但終究只是比對樣式，請檢查預覽，漏掉的內容加進 `--masks`。

草稿、原始紀錄、記憶、關鍵字索引和向量模型都只會拿到遮蔽後的文字，原值不會存檔。模型輸出如果出現疑似金鑰、位址、客戶代碼或任何原值，整批都不會儲存。

每次匯入一份非空白的 UTF-8 文件或對話紀錄，上限 64 KiB，最多拆成 32 筆記憶。原文和既有記憶加總後須能放進模型的上下文。請核對審核編號、原文、逐字引文、類型、目標編號、舊值和逐行差異。引文能確認文字出處，主張是否符合原意仍要人工判斷。

| 動作 | 核准後的變更 |
| --- | --- |
| ADD | 新增有效記憶 |
| DUPLICATE | 將新證據連回原有記憶，保留原內容 |
| ACCEPT | 提案通過。選原提案，另建一筆決策並封存提案，兩筆可互查 |
| CORRECT | 更正誤植。保留編號、類型和生效期間，記錄修改前後的內容與原因 |
| SUPERSEDE | 結束舊版本，讓指向舊版的新記憶在同一秒生效 |

KnowledgeQL 會先統一 Unicode NFC 和空白字元，再比對同群組、同類型的記憶。語意重複和明確取代關係由 LLM 提議。目標不存在、重複指定或類型不符時，會停止匯入。每批只能整批核准或退回。以下指令中的 `1` 都要換成實際審核編號。若有一筆不正確，可以先修改草稿，也可以執行 `knowledgeql --db team.db reject 1` 後重新匯入。修改時，把 `review 1` 輸出的 `changes` 存成 JSON 檔，每筆保留 `quote`、`type`、`content`、`action`、`target_id`，只有更正需要另填 `reason`，改好後執行下列指令。檢查規則與網頁的[編輯草稿](#編輯草稿)相同，成功後會回傳新的 digest。檔名改成 `-` 可從標準輸入讀取。

```sh
knowledgeql --db team.db revise 1 changes.json --digest REVIEWED_SHA256
```

核准時請將 1 換成實際審核編號，並將 REVIEWED_SHA256 換成審核畫面中的完整 digest。

```sh
knowledgeql --db team.db approve 1 --digest REVIEWED_SHA256
knowledgeql --db team.db query "SELECT id, content FROM current_memories WHERE type = 'DECISION'"
knowledgeql --db team.db evidence 1
```

若有指定 E5，程式會在取得寫入鎖前先算好向量。核准時會在 `BEGIN IMMEDIATE` 交易內重新核對待審狀態、摘要和群組內容。群組若已變動，請退回並重新匯入。舊版本生效後，至少要等到下一個時間戳記才能取代。原文、引文片段、來源連結、記憶版本、FTS5、已算好的向量和審核狀態會在同一筆交易中寫入。任一步驟失敗，整筆交易都會復原。查證時請使用核准後回傳的記憶編號。

`memory_reviews` 不在查詢介面的允許清單內。請限制資料庫檔案的存取權限。

### 稍後補建向量索引

核准時若不想載入 E5，請省略 `--model` 並取消設定 `KNOWLEDGEQL_E5_DIR`。核准結果中的 `pending` 只計算這批新增或更正後仍缺向量的記憶，包含取代後的新版和提案通過後建立的決策。更正時會移除舊內容的向量，補上來源則不會改動既有向量。

第一行可查全庫進度。本機 E5 補建需要可寫入的 v0.2 資料庫和 384 維索引。第一次使用 E5 時，請先依[本機語意搜尋](#本機語意搜尋)安裝選用套件並下載模型，再執行第二行。若已有向量，請沿用建立索引時的模型。

```sh
knowledgeql --db team.db index-status
knowledgeql --db team.db --model .venv/e5 rebuild-index
knowledgeql --db team.db index-status
```

`index-status` 會列出全庫記憶總數 `total`、已有向量的筆數 `indexed` 和待補筆數 `pending`，包含歷史版本。

`rebuild-index` 只補缺少的向量，逐筆寫入。補建期間新增的記憶可等下次執行再補。模型出錯時指令會停止，已完成的部分會保留。排除問題後可直接重跑。補建結果各欄位的意義如下。

| 欄位 | 筆數 |
| --- | --- |
| `indexed` | 這次成功補建的向量 |
| `skipped` | 計算期間資料有變動，這次略過的記憶 |
| `pending` | 全庫仍缺向量的記憶 |
| `blocked` | `pending` 中尚未確認的舊資料。補建時不會送給模型，請先核對，確認可用後再執行 `confirm-legacy` 和 `rebuild-index` |

搜尋頁會顯示向量涵蓋範圍。篩選後只要有一筆缺少向量，網頁就會改用關鍵字搜尋。SQL 的 `SEMANTIC_MATCH` 只比對已有向量的記憶。

### 保存政策與清除

新資料庫預設的保存政策是 `excerpts`：核准後只保存核對過的遮蔽摘錄、原始檔名，以及原始檔案的 SHA-256，原文本身不存。要連同遮蔽後的全文一起保存，建立時加上 `knowledgeql --db team.db init --retention full`。政策在建立時決定，`check` 會列出目前的政策和仍有全文的原始紀錄筆數。

`evidence`、Python 的 `get_evidence` 和 MCP 的同名工具，每筆來源都會附上 `kept`：`full` 表示有全文，`excerpt` 表示只有逐字核對過的摘錄，`reference` 表示只剩來源參照（例如舊版的標籤「Revision」）。後兩種的 `raw_log` 是 null，查來源時也不會補送全文。要對照原文，請用 `reference` 和 `sha256` 找出自己保存的原始檔。

待審的草稿必須保留遮蔽後的原文，審核時才看得到。核准或退回之後，`memory_reviews` 只留下結果、時間、模型、遮蔽統計和主張筆數，原文和主張內容都會清掉，`review` 也讀不回來。摘要用來核對審核內容，無法驗證審核者身分。

清掉資料有三種不同的程度：

| 範圍 | 做法與限制 |
| --- | --- |
| 資料列 | 清掉後查詢和 `review` 都讀不到 |
| 資料庫檔案內的殘留 | 寫入時開啟 SQLite 的 `secure_delete`，釋放的頁面會被覆寫成零，所以檔案裡找不到舊內容 |
| 檔案以外的副本 | 交易進行中的 rollback journal 刪除後仍可能留在磁碟上；檔案系統快照、雲端同步和備份也會保留當時的版本。這些只能靠刪除或輪替備份處理 |


本機模型建稿只保留在實驗測試中。若要執行這些測試，請設定環境變數 `KNOWLEDGEQL_E5_DIR=.venv/e5`、`KNOWLEDGEQL_LLM_PORT=8080` 和 `KNOWLEDGEQL_LLM=qwen`，再執行上方測試指令。預設測試會啟動本機模擬伺服器，使用固定向量並刻意觸發資料庫錯誤來檢查交易能否復原。

## 升級 v0.1 資料庫

這一節的指令還沒有正式發行，要從原始碼安裝才能使用。v0.1.0 建立的資料庫沒有格式版本，新版會把它視為 v0.1 格式，只開放讀取。查詢、查證和 MCP 照常運作；`import`、`approve`、`reject` 會直接拒絕，`import` 在呼叫模型之前就會停止。要繼續匯入，請轉換成新檔。轉換只讀取原檔，不會修改或刪除原檔。

```sh
knowledgeql --db team.db check
knowledgeql --db team.db upgrade-plan plan.json
knowledgeql --db team.db upgrade --plan plan.json team-v2.db
knowledgeql --db team-v2.db check
```

`check` 會列出格式、能否寫入、各表筆數、審核批次和完整性問題。`upgrade-plan` 產生的 JSON 列出每一筆記憶，`action` 預設是 `pending`，請逐筆改成下列其中一種。

| action | 轉換後 |
| --- | --- |
| keep | 複製，用法和以前一樣 |
| pending | 複製，查詢看得到，但匯入時不會送給模型，也不能被比對或取代，直到確認為止 |
| drop | 不複製。只連結到這筆記憶的原始紀錄也不複製 |

保留的記憶如果取代了被 drop 的記憶，轉換會停止，請兩筆都保留或都 drop。計畫只適用於產生它的檔案，原檔在之後有任何變動，都要重新產生計畫。審核批次不會帶到新檔，轉換前還沒核准的匯入請在新檔重新執行。

轉換會先寫到同一資料夾的暫存檔，逐表比對內容、檢查完整性和外鍵，全部通過才改成指定的檔名。中途失敗時會刪除暫存檔，原檔照常可以開啟。指定的新檔已經存在時不會覆寫。

確認過的 pending 記憶，匯入時才會再拿來比對：

```sh
knowledgeql --db team-v2.db confirm-legacy 2 3
knowledgeql --db team-v2.db confirm-legacy --all
```

**舊檔和備份仍有明文。** 原檔和它的任何備份或複本都以明文保存全部原始紀錄，轉換不會改動或刪除它們。新檔依計畫裡的 `retention` 決定：預設 `excerpts` 只留逐字出現在原文的片段，以及每份原始紀錄的參照和 SHA-256；改成 `full` 才會完整保留連結到的原始紀錄。舊版的標籤（例如「Revision」）不會變成摘錄，只當作來源參照。`check`、`upgrade-plan` 和 `upgrade` 都會在 stderr 或 JSON 的 `notice` 說明這兩點。確認新檔可用後，請自行決定原檔和備份要留多久，並限制存取權限。

v0.1.0 也能查詢轉換後的新檔，需要退回舊版時可以直接讀取。請不要用 v0.1.0 對新檔匯入或核准，舊版不會遵守 pending 的限制。

## 安裝 v0.1.0 發行版

只需要 CLI 和 MCP 時，也可以安裝已發行的 v0.1.0。請先建立並啟用 Python 3.12 以上版本的虛擬環境。以下指令會從 GitHub Release 安裝 [KnowledgeQL v0.1.0 wheel](https://github.com/MarkHungBuddha/KnowledgeQL/releases/download/v0.1.0/knowledgeql-0.1.0-py3-none-any.whl)。也可下載 [Python 原始碼發行檔（sdist）](https://github.com/MarkHungBuddha/KnowledgeQL/releases/download/v0.1.0/knowledgeql-0.1.0.tar.gz)。

```sh
python -m pip install "https://github.com/MarkHungBuddha/KnowledgeQL/releases/download/v0.1.0/knowledgeql-0.1.0-py3-none-any.whl"
python -m pip check
knowledgeql --db demo.db init
knowledgeql --db demo.db query "SELECT count(*) FROM current_memories"
```

新資料庫的記憶筆數應為 0。若要查詢內建範例，請用另一個檔名執行 `knowledgeql --db sample.db demo`。既有資料庫可繼續使用。MCP 用戶端請使用 `python -m knowledgeql` 啟動，環境變數為 `KNOWLEDGEQL_DB` 和 `KNOWLEDGEQL_E5_DIR`。

## 試用 CLI

請在專案根目錄執行以下指令。第一次執行前，請確認 `sample.db` 尚未建立。第一行會建立含二維向量的測試資料庫，後續 CLI 指令都以唯讀模式開啟。試用這組資料時，若已設定 `KNOWLEDGEQL_E5_DIR`，請先取消設定。

```sh
knowledgeql --db sample.db demo
knowledgeql --db sample.db schema
knowledgeql --db sample.db query "SELECT id, content FROM current_memories WHERE type = 'DECISION'"
knowledgeql --db sample.db explain "SELECT m.id FROM memories m WHERE VALID_AT(m.valid_from, m.valid_to, '2026-06-01')"
knowledgeql --db sample.db evidence 2
```

查詢會回傳 `{"columns": ["id", "content"], "rows": [[2, "SQLite"]]}`。也可以用 `python -m knowledgeql` 取代 `knowledgeql`。共用選項要放在子指令之前。可用環境變數 `KNOWLEDGEQL_DB` 取代 `--db`。若要從標準輸入讀取 UTF-8 SQL，請在 query 或 explain 後面加上 `-`。成功時輸出 JSON，失敗時會將錯誤訊息寫入標準錯誤輸出，並回傳非零結束碼。

## MCP 伺服器

執行 `knowledgeql --db sample.db serve` 就能透過標準輸入與輸出（stdio）通訊，也可以讓 MCP 用戶端啟動伺服器。若用戶端採用以下設定格式，請將兩個路徑改成實際的絕對路徑。Windows 的 Python 路徑可寫成 `C:/projects/KnowledgeQL/.venv/Scripts/python.exe`。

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

| MCP 工具 | CLI | 回傳內容 |
| --- | --- | --- |
| `describe_schema()` | `schema` | 資料表、欄位、範例、記憶類型與模型設定狀態 |
| `query_memory(sql)` | `query SQL` | 欄名與依欄位順序排列的資料列，同名欄位也會保留。BLOB 只回傳位元組數 |
| `explain_query(sql)` | `explain SQL` | 轉譯後的 SQLite 語句與參數型別。不執行查詢、不產生執行計畫，也不計算向量 |
| `get_evidence(memory_id)` | `evidence ID` | 依事件時間與 ID 排序的片段和原文。找不到記憶時回傳 `found=false`，有記憶但未連結來源時則回傳 `found=true` 和空的來源清單 |
| `search_current(query="", theme_id=None, memory_type="DECISION", limit=50)` | — | 目前有效的記憶，和本機網頁看到的相同。最多五個關鍵字。預設只列現行決策，`memory_type` 可改成其他類型或 `ANY` |
| `get_memory(memory_id)` | — | 單筆記憶、狀態，以及同主題的其他現行記憶 |
| `get_history(memory_id)` | — | 沿 `supersedes_id` 連起來的所有版本，由舊到新排列，並以 `current_id` 指出現行版本 |
| `get_excerpt(memory_id)` | — | 只回傳與記憶連結的引文和來源編號，不含同一份原始紀錄的其他內容。`status` 為 `available`、`no_excerpt`、`no_source` 或 `unavailable` |

後四個工具不接受 SQL，回傳的 JSON 和 `browse` 背後的 `KnowledgeQL` 方法相同。在 `serve` 後加上 `--tools fixed`，就只開放這四個工具，用戶端無法透過 `query_memory` 或 `get_evidence` 執行 SQL、讀取整份原始紀錄。預設值 `--tools all` 會開放全部八個工具。

```json
"args": ["-m", "knowledgeql", "--db", "/absolute/path/to/sample.db", "serve", "--tools", "fixed"]
```

伺服器啟動時會固定使用一個資料庫，不開放網路連線。使用 `--tools all` 時，查詢和查證工具都能讀取原始對話，請只讓信任的用戶端連線。改用 `--tools fixed` 時，用戶端仍看得到記憶內容和連結的引文。原文可能包含指令，請當作資料閱讀。若要進行語意搜尋，請使用已用相同模型建立索引的資料庫，並在 `query` 或 `serve` 前加上 `--model /absolute/path/to/e5`。整合測試會啟動 CLI 和 MCP 子程序，設定 `KNOWLEDGEQL_E5_DIR` 後也會透過這兩個介面測試實際模型。

## 本機語意搜尋

先安裝選用套件，再下載一次[量化版 multilingual E5 Small](https://huggingface.co/Xenova/multilingual-e5-small)。下載腳本會核對固定版本中每個檔案的 SHA-256。推論只讀取本機檔案。執行測試前將環境變數 `KNOWLEDGEQL_E5_DIR` 設為 `.venv/e5`，就會一併測試繁中和英文查詢。

```sh
python -m pip install -r requirements-local.txt
python scripts/download_e5.py
```

在專案根目錄執行以下範例，請使用尚未建立的 `demo.db`。只有建表和建立索引時需要寫入權限。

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
            (1, '我們決定使用 SQLite', 'DECISION', 'ACTIVE', NULL, 0, NULL, 7)""")
        rebuild_index(db, model)

sql = """
SELECT m.id, m.content FROM current_memories AS m
WHERE m.type = 'DECISION'
  AND SEMANTIC_MATCH(m.content, '選了哪個資料庫？', 5) > 0.5
  AND IN_RELATED_GROUPS(m.group_id, 7, 'HARD_CONSTRAINT', 2)
"""
print(transpile(sql, model).sql)
print(query_memory("demo.db", sql, model))
```

[Multilingual E5](https://huggingface.co/intfloat/multilingual-e5-small) 會分別為查詢和記憶加上不同前綴。LocalE5 最多保留 512 個 token，取各 token 向量的平均值，產生 384 維向量。KnowledgeQL 會先正規化向量，再綁定參數。建索引和查詢須使用同一個模型。若要更換模型或在直接修改資料表後重建全部向量，請使用上例的 Python 函式 `knowledgeql.embedding.rebuild_index`。CLI 的 `rebuild-index` 只補缺漏。若維度不同，須另建向量表。測試資料的二維向量無法直接用於 E5。

`transpile` 會回傳 SQL 和綁定參數，方便檢查。`query_memory` 會自行轉譯輸入，回傳由 tuple 組成的清單。沒有使用 SEMANTIC_MATCH 時可省略模型。若要換成本機其他模型，請依照 [Encoder](https://github.com/MarkHungBuddha/KnowledgeQL/blob/main/knowledgeql/embedding.py) 實作 `dimensions`、`query(text)` 和 `passage(text)`。

## 查詢入口

Agent 平常查 `current_memories`。這個檢視表只列出狀態為 ACTIVE 且目前有效的記憶，可能包含提案。只看已拍板的決策時，請指定類型。查歷史或稽核時，直接查 `memories` 就能看到所有版本。

<!-- example:entries -->
```sql
SELECT id, content FROM current_memories WHERE type = 'DECISION';
SELECT id, content, status, supersedes_id FROM memories ORDER BY id;
```

測試會用同一批資料執行下方每組 KnowledgeQL 與 SQLite 範例，比對兩者的結果。

## 技術選擇

先用 Python、標準庫 sqlite3、[SQLGlot](https://sqlglot.com/sqlglot.html)、[sqlite-vec](https://alexgarcia.xyz/sqlite-vec/features/knn.html) 和 FTS5。SQLGlot 負責解析與改寫語法樹，SQLite 負責篩選、聯結、排序與遞迴。FTS5 留給關鍵字查詢。CLI 和 FastMCP 共用同一個唯讀入口。

若日後需要單一執行檔，再評估 Go。[sqlite-vec 的 Go 綁定](https://alexgarcia.xyz/sqlite-vec/go.html) 可選 CGO 或 WASM。改用 Go 前，先用相同測例驗證 SQLite 方言、別名解析與 SQL 輸出。發行時也要考慮如何提供本機模型權重。

## 儲存結構

| 層級 | 資料表與用途 |
| --- | --- |
| L1 | `raw_logs` 只追加，記錄來源參照和 SHA-256；保存政策為 `full` 時才存全文 |
| L2 | `episodes` 保存引文片段，`verbatim` 表示儲存時已逐字核對，只有查證時才讀取 |
| L3 | `memories` 每筆記一項主張，`memories_vec.rowid` 對應 `memories.id`，`memory_episode_links` 連回來源片段 |
| L4 | `themes` 定義主題，`memories.group_id` 指向 `themes.id`，`theme_edges` 記錄有方向的主題關係 |

`memories.type` 可為 DECISION、FACT、RULE、PROPOSAL、GAP 或 HYPOTHESIS。`status` 記錄目前狀態 ACTIVE、SUPERSEDED 或 ARCHIVED。新版的 `supersedes_id` 指向舊版。取代或封存時須同步填入舊版的 `valid_to`。

## v0.1 查詢規格

篩選用的擴充函式放在 WHERE 的頂層 AND 條件中。SEMANTIC_MATCH 也可用於降冪排序。欄位須帶資料表別名，函式參數按位置填寫。轉譯器驗證欄位來源、常值型別與範圍，再產生不會與原查詢重名的參數和 CTE。無法判定來源就拒絕查詢。下列每組先列 KnowledgeQL，再列 SQLite。

### 1. 語意相似度

兩個參數表示查出所有超過門檻的記憶。查詢文字只做一次向量化，結果綁定為 `:q`。向量須非零，模型與維度須與索引一致。相似度為 1 減去餘弦距離，範圍為 −1 到 1。缺少向量的記憶不會命中。

<!-- example:exact -->
```sql
SELECT m.id FROM memories AS m
WHERE m.type = 'DECISION' AND SEMANTIC_MATCH(m.content, '資料庫') > 0.8;
```

<!-- example:exact-sql -->
```sql
SELECT m.id FROM memories AS m
WHERE m.type = 'DECISION' AND m.id IN (
  SELECT rowid FROM memories_vec
  WHERE 1 - vec_distance_cosine(embedding, :q) > :threshold
);
```

需要限制候選筆數時，第三個參數 k 指定全庫最近的 k 筆，範圍為 1 至 100。向量表須宣告 `distance_metric=cosine`。外層條件在 KNN 之後才套用。即使第 21 筆是符合門檻的決策，前 20 筆都是提案時，以下查詢仍會回傳空集合。外層排序須另寫 ORDER BY。

<!-- example:knn -->
```sql
SELECT m.id FROM memories AS m
WHERE m.type = 'DECISION' AND SEMANTIC_MATCH(m.content, '資料庫', 20) > 0.8;
```

<!-- example:knn-sql -->
```sql
SELECT m.id FROM memories AS m
WHERE m.type = 'DECISION' AND m.id IN (
  SELECT rowid FROM memories_vec
  WHERE embedding MATCH :q AND k = :k AND 1 - distance > :threshold
);
```

若要找出**符合條件的決策**中最相近的五筆，可先篩選再排序。這會逐筆計算候選向量的餘弦相似度，成本可能高於全庫 KNN。請指定別名和 DESC，勿搭配聚合、分組或 DISTINCT。缺少向量的記憶會被排除。同分時可用第二個排序欄位決定順序。

<!-- example:rank -->
```sql
SELECT m.id FROM current_memories AS m
WHERE m.type = 'DECISION'
ORDER BY SEMANTIC_MATCH(m.content, '資料庫') DESC, m.id LIMIT 5;
```

### 2. 指定生效時間

用 VALID_AT 避開 FROM 後的 AS 別名語法。日期先按 UTC 零時解讀，轉為 Unix 秒綁定至 `:t`。時間欄位也存 Unix 秒。生效區間含起點、不含終點，NULL 終點代表仍有效。在 `memories` 上省略函式時保留所有版本。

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

查歷史時不自動加上 `status = 'ACTIVE'`，以免漏掉當時有效、後來被取代的版本。這項查詢只能列出指定時間有效的記憶。若要重建當時系統已知的內容，還需要記錄資料寫入時間。

### 3. 跨主題查詢

IN_RELATED_GROUPS 依序接受記憶的群組欄位、起始群組、關係類型與跳數。從第 7 組沿 HARD_CONSTRAINT 出邊走最多兩跳，包含起點。跳數限 0 至 4。函式只擴大群組範圍，其他 WHERE 條件仍適用。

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

UNION 合併同一深度的重複節點，跳數上限讓環路停下來，IN 避免同一筆記憶重複出現。原查詢若已有 WITH，將新的 CTE 併入同一份清單。

## 唯讀與驗收

1. 解析完整輸入，只接受一條 SELECT，允許前置 WITH。逐層檢查 CTE、子查詢、資料表與函式白名單，改寫後再檢查一次。拒絕多語句、WITH 後接寫入、ATTACH、PRAGMA 和 load_extension。
2. 以 [mode=ro](https://sqlite.org/uri.html) 開啟資料庫，啟動時只載入指定的 sqlite-vec，隨即關閉擴充載入。啟用 query_only，搭配 [SQLite authorizer](https://sqlite.org/c3ref/set_authorizer.html)、執行時間和回傳筆數上限。
3. Phase 0–1 先建表與測試資料，驗證提案排除、版本交界、向量門檻、KNN 漏查、環路與唯讀限制。Phase 2 提供 CLI 和 MCP 工具 `describe_schema`、`query_memory`、`explain_query` 和 `get_evidence`。Phase 3 支援記憶拆分、版本取代偵測與差異審核。

請使用來源可信的資料庫檔案。唯讀介面支援部分 SQLite SELECT 語法，包括聯結、CTE、子查詢、常用聚合函式與 FTS5 MATCH。[AST 白名單](https://github.com/MarkHungBuddha/KnowledgeQL/blob/main/knowledgeql/transpiler.py) 保留 `fq_` 開頭的識別字，不接受使用者提供的參數預留位置。使用擴充函式時，請替記憶資料表明確指定別名。輸入上限為 32,768 個字元。預設超過 1,000 筆就會回報錯誤。SQLite 會定期檢查執行時間是否超過兩秒，實際中止時間可能較晚，向量化時間另計。唯讀介面仍可讀取白名單內的所有資料表，包括原始紀錄。

## 在本機執行測試

請在 [KnowledgeQL](https://github.com/MarkHungBuddha/KnowledgeQL) 專案根目錄使用 Python 3.12 以上版本，確認 SQLite 支援 FTS5 和載入擴充套件。建立虛擬環境後，依作業系統執行對應的啟用指令。

```sh
python -m venv .venv
```

若 macOS 的 Python 無法載入 SQLite 擴充套件，請改用 `uv venv --managed-python --python 3.14 --seed .venv` 建立虛擬環境。啟用環境時，在 Windows PowerShell 執行 `.\.venv\Scripts\Activate.ps1`，在 macOS 或 Linux 執行 `source .venv/bin/activate`。

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
```

預設測試使用固定向量，不需要下載模型。
