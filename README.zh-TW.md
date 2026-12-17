# FactQL

[English](README.md) · 繁體中文

FactQL 讓人和 AI Agent 用 SQL 查詢記憶。舉例來說，查「當時決定用哪個資料庫？」時，可以排除提案、找出當天有效的決策，再沿著來源連結核對原文。

目前已完成 SQLite 結構與測試資料。v0.1 的轉譯器與本機模型尚未接上。向量化將在本機執行，查詢文字與記憶都不會送到外部 API。模型尚未選定，測試使用固定的二維向量。

## 在本機執行測試

請使用 Python 3.12 以上版本，確認 SQLite 支援 FTS5 和載入擴充套件。建立虛擬環境後，依作業系統執行對應的啟用指令。

```sh
python -m venv .venv
```

在 Windows PowerShell 執行 `.\.venv\Scripts\Activate.ps1`，在 macOS 或 Linux 執行 `source .venv/bin/activate`。

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

## 查詢入口

Agent 平常查 `current_memories`。這個檢視表只列出狀態為 ACTIVE 且目前有效的記憶，可能包含提案。只看已拍板的決策時，請指定類型。查歷史或稽核時，直接查 `memories` 就能看到所有版本。

```sql
SELECT id, content FROM current_memories WHERE type = 'DECISION';
SELECT id, content, status, supersedes_id FROM memories ORDER BY id;
```

下方的 SQLite 範例可用測試資料執行。FactQL 語法仍是草案。

## 技術選擇

先用 Python、標準庫 sqlite3、[SQLGlot](https://sqlglot.com/sqlglot.html)、[sqlite-vec](https://alexgarcia.xyz/sqlite-vec/features/knn.html) 和 FTS5。SQLGlot 負責解析與改寫語法樹，SQLite 負責篩選、聯結、排序與遞迴。FTS5 留給關鍵字查詢。第二階段讓 CLI 和 FastMCP 共用同一個唯讀入口。

若日後需要單一執行檔，再評估 Go。[sqlite-vec 的 Go 綁定](https://alexgarcia.xyz/sqlite-vec/go.html) 可選 CGO 或 WASM。改用 Go 前，先用相同測例驗證 SQLite 方言、別名解析與 SQL 輸出。發行時也要考慮如何提供本機模型權重。

## 儲存結構

| 層級 | 資料表與用途 |
| --- | --- |
| L1 | `raw_logs` 只追加原文，保留對話與文件 |
| L2 | `episodes` 按事件切分，只有查證時才讀取 |
| L3 | `memories` 每筆記一項主張，`memories_vec.rowid` 對應 `memories.id`，`memory_episode_links` 連回來源片段 |
| L4 | `themes` 定義主題，`memories.group_id` 指向 `themes.id`，`theme_edges` 記錄有方向的主題關係 |

`memories.type` 可為 DECISION、FACT、RULE、PROPOSAL、GAP 或 HYPOTHESIS。`status` 記錄目前狀態 ACTIVE、SUPERSEDED 或 ARCHIVED。新版的 `supersedes_id` 指向舊版。取代或封存時須同步填入舊版的 `valid_to`。

## v0.1 查詢規格草案

擴充函式只放在 WHERE 的頂層 AND 條件中。欄位須帶資料表別名，函式參數按位置填寫。轉譯器驗證欄位來源、常值型別與範圍，再產生不會與原查詢重名的參數和 CTE。無法判定來源就拒絕查詢。下列每組先列 FactQL，再列 SQLite。

### 1. 語意相似度

兩個參數表示查出所有超過門檻的記憶。查詢文字只做一次向量化，結果綁定為 `:q`。向量須非零，模型與維度須與索引一致。相似度為 1 減去餘弦距離，範圍為 −1 到 1。缺少向量的記憶不會命中。

```sql
SELECT m.id FROM memories AS m
WHERE m.type = 'DECISION' AND SEMANTIC_MATCH(m.content, '資料庫') > 0.8;
```

```sql
SELECT m.id FROM memories AS m
WHERE m.type = 'DECISION' AND m.id IN (
  SELECT rowid FROM memories_vec
  WHERE 1 - vec_distance_cosine(embedding, :q) > :threshold
);
```

需要限制候選筆數時，第三個參數 k 指定全庫最近的 k 筆，建議範圍為 1 至 100。向量表須宣告 `distance_metric=cosine`。外層條件在 KNN 之後才套用。即使第 21 筆是符合門檻的決策，前 20 筆都是提案時，以下查詢仍會回傳空集合。外層排序須另寫 ORDER BY。

```sql
SELECT m.id FROM memories AS m
WHERE m.type = 'DECISION' AND SEMANTIC_MATCH(m.content, '資料庫', 20) > 0.8;
```

```sql
SELECT m.id FROM memories AS m
WHERE m.type = 'DECISION' AND m.id IN (
  SELECT rowid FROM memories_vec
  WHERE embedding MATCH :q AND k = :k AND 1 - distance > :threshold
);
```

### 2. 指定生效時間

用 VALID_AT 避開 FROM 後的 AS 別名語法。日期先按 UTC 零時解讀，轉為 Unix 秒綁定至 `:t`。時間欄位也存 Unix 秒。生效區間含起點、不含終點，NULL 終點代表仍有效。在 `memories` 上省略函式時保留所有版本。

```sql
SELECT m.id FROM memories AS m
WHERE VALID_AT(m.valid_from, m.valid_to, '2026-06-01');
```

```sql
SELECT m.id FROM memories AS m
WHERE m.valid_from <= :t AND (m.valid_to IS NULL OR :t < m.valid_to);
```

查歷史時不自動加上 `status = 'ACTIVE'`，以免漏掉當時有效、後來被取代的版本。這只能回答某時點哪些記憶有效。若要重建當時系統已知的內容，還需要記錄資料寫入時間。

### 3. 跨主題查詢

IN_RELATED_GROUPS 依序接受記憶的群組欄位、起始群組、關係類型與跳數。從第 7 組沿 HARD_CONSTRAINT 出邊走最多兩跳，包含起點。建議跳數限 0 至 4。函式只擴大群組範圍，其他 WHERE 條件仍適用。

```sql
SELECT m.id FROM memories AS m
WHERE IN_RELATED_GROUPS(m.group_id, 7, 'HARD_CONSTRAINT', 2);
```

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
3. Phase 0–1 先建表與測試資料，驗證提案排除、版本交界、向量門檻、KNN 漏查、環路與唯讀限制。Phase 2 提供 CLI 和 MCP 工具 `describe_schema`、`query_memory(sql)`。Phase 3 再處理記憶拆分、版本取代偵測與差異審核。
