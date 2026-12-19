# KnowledgeQL v0.1.0 發布前驗收

[English](validation.md) · 繁體中文 · [安裝方式](../README.zh-TW.md) · [CI 執行紀錄](https://github.com/MarkHungBuddha/KnowledgeQL/actions/workflows/ci.yml)

## 跨平台測試

推送到 main、開啟或更新 PR，或手動觸發時，[工作流程](../.github/workflows/ci.yml) 會在 Ubuntu、Windows 和 macOS 分別測試 CPython 3.12 與 3.14。每組都會安裝套件、檢查相依性、執行預設測試（含 CLI 和 MCP 子程序），再離開專案目錄，用安裝好的指令建立資料庫並查詢結構。部分 macOS 版 Python 無法載入 SQLite 擴充套件，因此使用 uv 管理的 Python。Linux 的檢索測試另會載入 E5。實際 LLM 測試需自行啟動本機服務，未納入 CI。

從乾淨的工作目錄依照[安裝說明](../README.zh-TW.md) 設定環境，再執行以下指令。

```sh
python -m pip check
python -m unittest discover -s tests -v
python -m pip install build
python -m build
```

確認 wheel 內含 `knowledgeql/schema.sql`、`knowledgeql` 指令入口和 [MIT 授權](../LICENSE)。原始碼發行檔也應包含雙語文件、範例 SQL 和基準測試。兩種發行檔都不含模型權重，模型另有授權條款。

## 檢索品質基準

依安裝說明下載指定版本的 [multilingual E5 Small](https://huggingface.co/Xenova/multilingual-e5-small)，在專案根目錄執行以下指令。

```sh
python -m benchmarks.retrieval .venv/e5 --min-hits-at-5 20
```

[合成測試資料](../benchmarks/retrieval.py) 包含 12 筆有效決策、6 筆提案和 6 筆已被取代的舊版本。每筆決策各有一題英文和一題繁中問題。每題只有一個正確 ID，出現在前 k 筆候選結果就算命中。下表記錄在 Windows 本機 CPU 使用量化模型測得的命中題數。

| 題組 | 全庫 KNN 前 1／3／5 筆 | 先篩選再排序，前 1／3／5 筆 |
| --- | --- | --- |
| 英文 12 題 | 4／8／8 | 8／8／11 |
| 繁中 12 題 | 3／7／10 | 7／10／10 |
| 合計 24 題 | 7／15／18 | 15／18／21 |

全庫 KNN 先取最相近的 k 筆，再套用狀態與類型條件。有 15 題的第一筆結果不符條件。只找有效決策時，可先篩選再用 `ORDER BY SEMANTIC_MATCH(m.content, '資料庫') DESC, m.id LIMIT 5` 排序。這會逐筆計算符合條件且有向量的記憶，耗時可能較長。前五筆仍未命中的有英文第 1 題、繁中第 7 和第 8 題。CI 要求先篩選再排序時，前五筆至少命中 20 題。這組小型回歸測試無法代表實際使用時的準確率、延遲或 LLM 拆分品質。

## 安全性審查

- 請只使用可信任的資料庫、模型檔案、CLI 操作者與 MCP 用戶端。限制資料庫目錄和附屬檔案的存取權。CLI 在 POSIX 系統建立資料庫時只授權檔案擁有者讀寫，既有檔案與 Windows 存取權限不會變動。原文與退回的草稿仍以明文保存。
- 查詢上限為 32,768 個字元、128 個欄位，回傳值在轉成 JSON 前合計最多 4 MiB。文字以 UTF-8 位元組計算，BLOB 按長度計算，其他值每格計 8 個位元組。預設最多 1,000 筆。SQLite 定期檢查執行時間，不含語法解析與模型推論。此服務適合在可信任的本機環境使用。
- 匯入時會先檢查檔案是否超過 64 KiB，再移除 UTF-8 BOM。核准時會保留編號為 0 的舊版本連結，核對摘要和群組快照，並在同一筆交易更新證據與索引。審核者仍須核對原意，摘要無法驗證操作者身分。
- CI 對儲存庫只有讀取權限，取出程式碼與設定 Python 的 Action 都固定在指定提交。pip-audit 檢查含本機模型的相依套件，Bandit 檢查程式與下載腳本，發現高嚴重度問題時 CI 會失敗。人工檢查中等嚴重度警示後，確認 SQL 使用固定表名或程式產生的參數名稱，擴充函式的輸入值另行綁定。模型下載使用固定 HTTPS 網址，並核對 SHA-256。掃描工具無法排除未知缺陷。

在獨立環境中執行以下指令可重現掃描結果。

```sh
python -m pip install pip-audit==2.10.1 bandit==1.9.4
pip-audit -r requirements-local.txt
bandit -r knowledgeql scripts
```

最後一行會列出中等嚴重度警示，可能回傳非零結束碼。發布前請逐項核對。公開回報問題時，請勿附上真實記憶內容、資料庫檔案或模型服務憑證。

## v0.2 預覽版驗收

`knowledgeql browse --demo` 的檢查分成自動測試、瀏覽器檢查和使用者試用。前兩項已在 2026-12-20 用 Windows 11、Python 3.14.7 完成，使用者試用尚未進行。

| 項目 | 方法 | 結果 |
| --- | --- | --- |
| 查詢與沿革 | [test_catalog.py](../tests/test_catalog.py)：預設只列現行決策、關鍵字與篩選、三個版本的沿革、封存的提案、各類筆數 | 通過 |
| 來源隔離 | 查 #2 的摘錄時，Python 結果和網頁 API 回應都不含同一份紀錄的其他句子。逐一請求 41 筆記憶的詳細資料、沿革和摘錄，只存在於原始紀錄的句子都沒有出現。v0.1 範例的 `Revision` 不會當成引文 | 通過 |
| 本機網頁 | [test_browse.py](../tests/test_browse.py)：只綁定 127.0.0.1、檢查 Host、存取碼與 Cookie、拒絕跨站請求和寫入方法、靜態檔與安全標頭，沒有 SQL、路徑或原文端點 | 通過 |
| 既有功能 | 60 項測試全數執行，含本機 E5 與 llama.cpp 的 Qwen2.5-0.5B。檢索基準先篩選再排序，前五筆命中 21／24 | 通過，沒有跳過 |
| 乾淨安裝 | 建立 wheel，裝進專案外的新虛擬環境，`pip check` 後在其他目錄執行 `knowledgeql browse --demo`，取回首頁、靜態檔和 API | 通過 |
| 瀏覽器 | 桌面 1440×900、手機 375×812。腳本走訪 72 個頁面與篩選組合，檢查錯誤畫面、失效連結和水平溢位。另以實際點按操作搜尋、篩選、切換主題、版本沿革、鍵盤快捷鍵、上一頁、服務中斷和工作階段失效 | 沒有失效連結或溢位。主控台只有刻意測試不存在編號時的 404 回應，沒有 JavaScript 錯誤 |

用以下問題驗收，括號內是網頁上應看到的結果。

1. 目前決定使用哪個資料庫？（搜尋「資料庫」，決策 #2「本機資料庫改用 SQLite」標示現行）
2. 上一版使用什麼？（#2 的版本沿革列出 #1「本機資料庫採用 PostgreSQL」，2026-01-12 至 2026-06-01，已被取代）
3. DuckDB 是否已經通過？（搜尋「DuckDB」只有提案 #3，標示尚未核准）
4. 哪一段紀錄可以證明這項變更？（#2 的來源摘錄「本機資料庫改用 SQLite，取代 PostgreSQL。」，來源紀錄 #2）
5. 為什麼更換資料庫？（資料不足。#2 的摘錄只寫了決定本身，同主題的資料缺口 #5「改用 SQLite 的原因沒有寫進會議紀錄」沒有來源，搜尋「為什麼」也沒有結果）

**尚待驗收：**[開發計畫](roadmap.zh-TW.md)安排的五人試用還沒進行，目前沒有任何使用者測試結果。
