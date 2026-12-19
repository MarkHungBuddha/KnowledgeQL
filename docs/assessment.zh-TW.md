# KnowledgeQL v0.1.0 實測與下一版建議

2026-12-19 · [檢查版本 474edab](https://github.com/MarkHungBuddha/KnowledgeQL/tree/474edab654d927857db5cb0f78a92b2c99de3eb8) · Windows、Python 3.14.7

建議下一版讓使用者一打開專案，就看得出**目前決定了什麼、哪一版被取代、依據在哪裡**。保留 SQL 和 MCP 給進階使用者與 Agent。一般使用者可以直接瀏覽、搜尋、核對來源、提出更正，不必先想好問題或設定模型。

如果需求只有跟文件對話、手動整理幾筆共用記憶，可以先試 Open WebUI。值得繼續投資 KnowledgeQL 的情境，是團隊常碰到「提過但沒通過」「後來改過」「上個月用的是哪一版」，而且有人要對答案負責。

## 第一個畫面可以長這樣

以下用[內建範例](../knowledgeql/sample.sql#L1-L17)示意。這是介面提案，現版沒有這個畫面。

> **Storage／資料庫**
>
> 目前採用 **SQLite**，自 2026-06-01 起生效。〔決策 #2〕
>
> 上一版採用 PostgreSQL，已由 #2 取代。〔決策 #1〕
>
> DuckDB 仍在提案階段。〔提案 #3〕
>
> 來源摘錄「Switch to SQLite.」　查看沿革　提出更正

使用者切換「現行決策」「提案」「最近變更」就能瀏覽。待審草稿另放在審核頁。範例只記載團隊換了資料庫，沒有寫原因。問「為什麼換？」時，畫面應顯示「現有紀錄沒有說明原因」。

## 六項說法逐一核對

| 討論中的疑慮 | 查到的行為 | 對使用者的影響 |
| --- | --- | --- |
| 原文以明文保存 | **核准前就有明文。** [匯入](../knowledgeql/write.py#L124-L146)時，程式先把文件送給模型，成功後全文進入 `memory_reviews.payload`。[退回](../knowledgeql/write.py#L167-L175)只改狀態與時間。[核准](../knowledgeql/write.py#L198-L231)後另寫 `raw_logs` 和引文，仍保留草稿。 | `query_memory` 讀不到審核表，有檔案讀取權的人可以直接讀表。已核准全文可透過 [SQL](../knowledgeql/transpiler.py#L12-L14) 或 [get_evidence](../knowledgeql/service.py#L63-L81) 取得。只遮住畫面或退回草稿都太晚。 |
| 沒有權限控管 | **缺少多人授權。** 已有[唯讀連線、允許清單與資源限制](../knowledgeql/reader.py#L15-L62)。[新檔](../knowledgeql/write.py#L29-L43)在 POSIX 下限制檔案權限，但 [MCP](../knowledgeql/server.py#L23-L34) 沒有逐人、逐專案或逐筆來源授權。 | `group_id` 是主題分類。取得整份資料庫即可直接讀表。審核用的摘要可核對內容，不能辨識誰核准了它。 |
| LLM 只接本機 | **限內建匯入流程。** [抽取器](../knowledgeql/extraction.py#L48-L102)固定用 HTTP 連到 `127.0.0.1`，連接埠與模型名稱可設。要求 `/v1/chat/completions` 和嚴格 JSON Schema，沒有設定遠端網址、TLS 或 API 金鑰的入口。 | 除了本機代理，也能新增模型介接層。只轉送連接埠未必能處理 TLS、認證或格式差異。查詢端的聊天模型由 MCP 用戶端決定，[向量模型](../knowledgeql/embedding.py#L10-L16)另有介面。 |
| 不能單筆修改 | **正式介面確實做不到。** [CLI](../knowledgeql/cli.py#L94-L124) 以整批為單位核准或退回。[取代](../knowledgeql/write.py#L83-L121)還要求目標屬於同一類型。 | 現有提案不能直接用 `SUPERSEDE` 升為決策。直接改 SQLite 會繞過審核，改內容還會[刪除該筆向量](../knowledgeql/schema.sql#L75-L79)。應補上草稿編輯與正式更正流程。 |
| 語意搜尋會漏查 | **先取 k 筆的問題限於特定寫法。** [三參數條件](../knowledgeql/transpiler.py#L178-L200)先取全庫前 k 筆，外層再篩選。兩參數門檻查詢沒有全庫 k 限制，[排序寫法](../knowledgeql/transpiler.py#L98-L111)已能在符合條件的記憶中排名。 | 新搜尋入口可預設先篩選再排序，保留原有 SQL 語意。現有 [MCP 範例](../knowledgeql/service.py#L36-L47)也應補上排序用法。 |
| 每次都要寫 SQL，比 grep 慢又易錯 | **要看入口。** 一般 `query` 需要 SQL，`evidence ID` 不需要。[現有教學](quickstart.zh-TW.md#L97-L107)已可讓 Agent 代寫。單次啟動 CLI 確實較慢，詳見下方實測。 | 目前缺少直接瀏覽與免寫 SQL 的一般搜尋。沒有使用者操作研究，無法判定兩者出錯率。 |

## 兩個容易忽略的問題

### 查一筆決策，可能讀到另一個主題

範例中 #2 屬於 Storage，#4 屬於 Deployment。兩者共用同一份來源。實查 #2 得到「Switch to SQLite. Consider DuckDB. Run offline.」，其中包含 #4 的規則。就算日後只允許查 Storage，若查證仍回傳整份來源，讀者照樣能看到其他主題。現有 [episodes 和 raw_logs](../knowledgeql/schema.sql#L1-L20) 本身也沒有專案權限欄位。

我用模擬的模型伺服器接收一份含測試網域和 IP 的合成文件。請求包含全文，以及同群組當下有效的全部記憶，連提案 #3 也送出。退回後 `raw_logs` 沒增加，SQLite 的審核表和 `review ID` 仍讀得到全文。另一次核准後，查這筆記憶的來源，結果包含引文之外的 IP。[用戶端也可能將工具結果傳給雲端模型](quickstart.zh-TW.md#L103-L107)。

### 補匯的會議，會被算在哪一天？

[匯入](../knowledgeql/write.py#L132-L138)把當下時間記成 `recorded_at`。[核准](../knowledgeql/write.py#L198-L224)沿用匯入時間填入 `episodes.occurred_at`，用核准時間當新版生效、舊版失效的分界。[VALID_AT](../knowledgeql/transpiler.py#L141-L152) 把日期解讀成 UTC 零時，也就是臺北上午 8 點。

我用程式模擬 12 月匯入並核准一份標示 5 月 4 日的紀錄。查 5 月 5 日找不到該筆決策。若要答「當時採用哪一版」，審核時應能確認會議時間、生效時間與時區，另外保留匯入及核准時間。未知的生效日要標示待確認。補登時若和既有版本重疊，先顯示受影響的區間，再由人確認。查「當時系統已經知道什麼」則還要限制當時可見的版本和證據。

## 實測結果

### 正確答案有多常排在第一筆？

[專案題庫](../benchmarks/retrieval.py#L14-L85)有 12 筆現行決策、6 筆提案、6 筆舊決策。每個正確 ID 用英文、繁中各問一次。用專案指定的量化 multilingual E5 Small 重跑，結果與[發布前驗收](validation.zh-TW.md#L18-L36)一致。

| 題組 | 全庫取候選再篩選，前 1／3／5 筆命中題數 | 先篩選再排序，前 1／3／5 筆命中題數 |
| --- | --- | --- |
| 英文 12 題 | 4／8／8 | 8／8／11 |
| 繁中 12 題 | 3／7／10 | 7／10／10 |
| 共 24 題 | 7／15／18 | 15／18／21 |

前五筆多命中的 3 題都來自英文。繁中第一筆從 3 題進步到 7 題，仍有 5 題的第一筆不對。**不能把第一筆直接當答案。** 這裡只計算正確 ID 有沒有出現，沒有評分回答內容或引用品質。

我另外統計每題回傳幾筆。沿用題庫的相似度門檻（大於 −1），全庫取 1 筆再篩選，有 15 題變成空結果。取 5 筆時沒有空結果，但平均只剩 2.25 筆，仍有 6 題沒找到正解。

新搜尋入口可沿用下列查詢。先篩選現行決策，再依相似度排序。

```sql
SELECT m.id, m.content FROM current_memories AS m
WHERE m.type = 'DECISION'
ORDER BY SEMANTIC_MATCH(m.content, '本機資料存在哪個資料庫？') DESC, m.id
LIMIT 5
```

這段查詢沒有相似度下限。我換成「我們買了幾張機票？」後，明明題庫沒有機票資料，仍然列出五筆。搜尋頁可以列出相近結果，問答功能則要允許「找不到依據」。

繁中短詞也會漏查。[FTS5 採用 trigram](../knowledgeql/schema.sql#L64-L66)，實測在現行決策中用 `MATCH` 搜「備份」「登入」「本機」都查無結果，用子字串比對分別找到 1、1、2 筆。「資料庫」兩種都找到 1 筆。這符合 [SQLite 對少於三個字元的說明](https://sqlite.org/fts5.html#the_trigram_tokenizer)。建議一、兩字的查詢在授權範圍內做字面比對，較長的詞再搭配全文與向量搜尋。

### 慢的是哪一步？

將同一批 24 筆內容另存成一份 Markdown。搜尋字串 `SQLite`，三種方式各暖機一次，再交錯執行 11 次。以下為這台 Windows 電腦的中位數，三者都找到同一行。

| 操作 | 中位數 |
| --- | ---: |
| 每次啟動 ripgrep 15.2，執行 `rg --no-config -F -i SQLite corpus.md` | 13.6 ms |
| 每次啟動 `python -m knowledgeql`，以 `LIKE '%SQLite%'` 搜尋記憶 | 626.1 ms |
| 在已啟動的 Python 程序內呼叫 `KnowledgeQL.query_memory`，執行同一段 SQL | 3.4 ms |

單次 CLI 的時間包含啟動 Python、載入套件及輸出 JSON。第三列沒有跨程序通訊。這是字面搜尋，未測 MCP 往返、模型回答或人找出正確版本要多久。建議讓瀏覽頁重用同一個程序，再量整段操作。

另將題庫與向量複製到不同筆數，逐次重編 ID，半數為現行決策。用已載入的 E5 問「本機資料存在哪個資料庫？」各暖機一次、測 11 次。資料量從 24、2,400 到 24,000 筆時，先篩選再排序的中位數為 7.5、19.3、141.3 ms，全庫取 5 筆再篩選為 7.8、10.3、42.7 ms。重複資料會造成同分，兩法回傳筆數也可能不同。這組只用來觀察運算成本。先用現有排序做小型試用，等真實資料量和延遲足以影響操作，再評估索引。

### 小模型能不能只負責說明結果？

本機 Qwen2.5-0.5B-Instruct Q4_K_M 通過[既有英文模型測試](../tests/test_write.py#L225-L254)。我另以 6 則繁中、2 則英文合成短文呼叫專案的 `extract` 和 `changes`，再用範例資料問 4 個問題。以下是這次觀察到的個案，無法推算其他模型或正式環境的錯誤率。

| 測試 | 觀察 |
| --- | --- |
| 匯入「我們決定使用 SQLite。之後可以考慮 DuckDB。」 | 兩句合為一筆 `DECISION`，逐字引文吻合，通過檢查而進入可送審的狀態。 |
| 已有 PostgreSQL，匯入「決議：本機資料庫採用 SQLite，取代 PostgreSQL。」 | 模型標成 `DUPLICATE` 並引用舊句。程式因新文件裡沒有該引文而擋下，沒有寫入。 |
| 只給現行決策 #2，問「目前決定使用哪個資料庫？」 | 用 JSON 欄位和類型說明時回答「查無資料」。改用中文標示狀態並簡化提示，能答出 SQLite 與編號。 |
| 給 #1、#2 的中文說明，標明 #2 取代 #1，問「SQLite 取代了哪一套資料庫？」 | 模型回答「SQLite 取代了 SQLite。」 |

後兩項是另外模擬的回答流程，現版尚未內建。實測同時調整了提示和資料格式，無法單獨歸因。建議由程式從版本關係直接填入名稱、日期、狀態與來源編號。長篇說明再由模型起草，保留可點開的依據。遇到互相矛盾的決策，列出衝突交給人處理。

<details>
<summary>查看最後一題實際送給模型的文字</summary>

系統提示

```text
請根據資料，用一句繁體中文回答問題，保留名稱和編號。資料不足時請回答「查無資料」。
```

使用者訊息

```text
資料：第1號：已被取代的舊決策，資料庫為PostgreSQL。
第2號：現行決策，資料庫為SQLite。此決策取代第1號。
問題：SQLite 取代了哪一套資料庫？
```

</details>

## RAG 和 Open WebUI 該放在哪裡？

### 論文能支持的結論

- [xMemory v4](https://arxiv.org/abs/2602.02007) 初稿發表於 2026-02-02，5 月 12 日修訂。它把相近對話拆成事實與更新，分組檢索，必要時回頭找來源。在 LoCoMo 搭配 Qwen3-8B 的實驗中，按向量相似度取 20 個原文片段的基準得到答案 F1 36.48，xMemory 得到 43.98。[表 1 與實驗設定](https://arxiv.org/pdf/2602.02007#page=6)沒有比較 SQL 或 KnowledgeQL，也不能拿 F1 跟本專案的前五筆命中題數相比。
- [Raw-RAG，2026 年 10 月](https://arxiv.org/abs/2610.30755) 用原始對話做向量檢索再重新排序，在七組資料集與模型組合中有六組排名第一。[附錄表 34](https://arxiv.org/pdf/2610.30755#page=47)比較了各研究的基準設計，兩篇論文沒有在相同條件下直接比較 Raw-RAG 與 xMemory。值得用經許可、已隱碼的片段做一組對照。
- [LEDGER 表 V](https://arxiv.org/pdf/2611.20927#page=8) 在 512 道合成開發題中，查無結構化事實才補對話、每次都補對話，平均答對率為 94.3% 和 94.4%。送給模型的證據含過期、未來或受干擾的值，分別有 16 題和 193 題。這是證據品質指標，不能解讀成個資外洩次數。驗收時應另查模型實際收到什麼。

現版已經有結構化查詢、全文和向量檢索。把查到的資料交給模型生成回答，就能做檢索增強生成（RAG）。畫面上可以把「已核准的決策」和「可供查證的討論」分開顯示。找不到決策時，即使有相似的會議片段，也只列為相關討論。

### 哪些功能可以直接借用？

[Open WebUI Knowledge](https://docs.openwebui.com/features/knowledge/knowledge-bases/) 可預覽文件、修正索引文字，但從原檔重建索引會覆蓋這類修正。[混合搜尋](https://docs.openwebui.com/features/knowledge/document-settings/)可結合 BM25、向量和重排。[Memory](https://docs.openwebui.com/features/memory/) 支援個人與共享資料夾記憶，能逐筆增修刪。背景審查由模型執行。這些文件未顯示一套等同於人工核准、版本取代、生效區間及逐筆證據追溯的完整流程。

1. **想先試聊天體驗**，用合成資料接兩個唯讀工具，查現況和查沿革。KnowledgeQL 目前使用 [stdio](../knowledgeql/cli.py#L119-L124)，Open WebUI 的[原生 MCP](https://docs.openwebui.com/features/tools/mcp/) 使用 Streamable HTTP。可做受限的 [OpenAPI 工具](https://docs.openwebui.com/features/tools/openapi-servers/)，或在個人電腦用 Tether 啟動 stdio。不要直接把現有 SQL 與全文工具轉成團隊共用的網路服務。
2. **想接公司模型**，先用假資料驗證網址、TLS、認證、模型名稱、嚴格 Schema、長度限制和紀錄保存。Open WebUI 的[模型連線](https://docs.openwebui.com/getting-started/quick-start/connect-a-provider/starting-with-openai-compatible/)只解決聊天端。KnowledgeQL 的匯入仍要另接。比對新舊版本時，只送同專案、已授權且相關的候選，另測候選不足時漏掉多少取代關係。
3. **想開放自備金鑰（BYOK）**，先讓個人工作區選擇。金鑰交給作業系統或[祕密管理服務](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html)保管，畫面分開標示聊天、抽取、向量和重排各自的資料去向。即使 [Tether](https://docs.openwebui.com/ecosystem/tether/) 把金鑰留在本機，模型仍會收到請求內容。公司模式應限用核准的服務，失敗時停止外送。

## 建議開發順序與驗收

| 順序 | 先做什麼 | 怎麼驗收 |
| --- | --- | --- |
| 1．本機瀏覽與查證 | 用合成資料做專案總覽、現況、沿革、來源摘錄。讓畫面與 Agent 共用 `search_current`、`get_history` 等有固定參數的查詢。程式限制範圍、套用時間和類型，再排序。 | 找幾位沒看過資料表的人，請他們指出現行方案、舊版、提案、依據，並辨識一題查不到的原因。記錄正確率、耗時、求助次數。關閉模型仍能完成。 |
| 2．匯入與更正 | 在第一次呼叫模型及儲存草稿前隱碼、預覽。支援純手動新增、拆分與改欄位。改完重驗引文、目標和重複內容，產生新摘要，保留整批交易。已核准的項目另建更正版本，提案轉決策保留原提案連結。 | 能手動拆開 SQLite 決策與 DuckDB 提案，不必重跑模型。舊摘要不能核准新內容。補登會議、時區交界和版本重疊都有測試。 |
| 3．選配聊天與模型 | 先讓程式處理身分和查詢範圍。模型只能提出查詢條件，不能自行擴權、執行任意 SQL 或核准。先用公司允許的服務比較抽取品質，再決定 BYOK 的優先順序。 | 在相同題目、回答模型和輸入長度上限下，比較「隱碼片段檢索加重排」「結構化查詢」「結構化查詢再按需補片段」。另測誤採舊版、誤把提案當決策、引用錯誤、無依據仍作答、人工修正時間及延遲。 |

### 公司試用前要先確認的事

目前沒取得公司規範、logview 設定或實際閘道，不能判定是否合規。確認前只用合成或明確獲准的資料。模型閘道負責管理送往模型的請求，KnowledgeQL 仍須自行檢查使用者有權讀哪些資料。

- 若原始內容不得離開原系統，只留允許的摘錄與來源識別碼，回原系統依權限查證。檢查舊資料庫、退回草稿、索引、備份、日誌和模型請求。既有 [raw_logs 禁止一般更新和刪除](../knowledgeql/schema.sql#L7-L13)，若有刪除要求，需先設計清理或重建流程。[OWASP 日誌指引](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html#data-to-exclude)可供檢查敏感欄位。
- 多人使用時由服務保管資料庫檔，後端驗證身分，每次分別檢查專案、版本、證據和審核權限。共用 Bearer 金鑰無法區分使用者。用兩個不同權限的帳號測試搜尋、直接查 ID、共用來源、跨主題關聯與匯出。禁看的測試字串不得出現在回傳內容、模型請求或日誌。參考 [OWASP 授權指引](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html#validate-the-permissions-on-every-request)。

## 如何重跑專案測試

本次核對了 [E5 檔案雜湊](../scripts/download_e5.py#L9-L13)，`pip check` 通過。啟用本機 E5 與 llama.cpp 後，39 項測試全部通過，沒有跳過。llama.cpp 為 build 13435，模型為 Qwen2.5-0.5B-Instruct Q4_K_M，上下文 8,192，seed 42，temperature 0。以下沿用[安裝說明](../README.zh-TW.md)，假設已啟用虛擬環境、備妥模型，且本機服務在 8080 提供名稱為 `qwen` 的模型。

```powershell
$env:KNOWLEDGEQL_E5_DIR = (Resolve-Path .venv/e5).Path
$env:KNOWLEDGEQL_LLM_PORT = "8080"
$env:KNOWLEDGEQL_LLM = "qwen"
python -m unittest discover -s tests -v
python -m benchmarks.retrieval .venv/e5 --min-hits-at-5 20
```

這兩個指令涵蓋既有測試及 24 題命中數。文中另測的明文留存、補登時間、空結果、繁中短詞、耗時與模型問答使用暫存資料，未列入既有測試。Open WebUI 部分依官方文件核對，未連線測試公司環境。
