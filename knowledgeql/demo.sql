-- Synthetic Traditional Chinese knowledge base for `knowledgeql browse --demo`.
-- All people, meetings and numbers are fictional. Memories 1-4 mirror sample.sql,
-- but the shared meeting record is split into sentences that can be cited one by one.
-- Edge cases: #5 has no source, #41 has only a non-verbatim legacy episode,
-- #9 and #19 share "保留 30 天" across themes, #33 and #35 both mention Redis.

INSERT INTO themes VALUES
    (1,'資料儲存'),(2,'部署與維運'),(3,'隱私與資料保存'),(4,'帳號與登入'),
    (5,'前端介面'),(6,'快取'),(7,'背景工作'),(8,'發布流程');

INSERT INTO theme_edges VALUES
    (1,2,'HARD_CONSTRAINT'),(2,1,'HARD_CONSTRAINT'),(2,3,'HARD_CONSTRAINT'),
    (4,3,'HARD_CONSTRAINT'),(6,7,'RELATED'),(7,6,'RELATED'),(8,2,'RELATED');

INSERT INTO raw_logs(id, content, recorded_at) VALUES
    (1,'2026-01-12 儲存架構討論
出席：怡君、柏翰、佩珊
結論：本機資料庫先採用 PostgreSQL。
柏翰負責建立開發用資料庫。',unixepoch('2026-01-12')),
    (2,'2026-06-01 儲存架構週會
出席：怡君、柏翰、志明
結論：本機資料庫改用 SQLite，取代 PostgreSQL。
待評估：DuckDB 可作為分析用資料庫，下次再議。
部署：所有服務一律離線執行，不呼叫外部 API。
柏翰下週提供遷移腳本。',unixepoch('2026-06-01')),
    (3,'2026-02-03 維運例會
每週日備份一次資料庫。
佩珊負責設定排程。',unixepoch('2026-02-03')),
    (4,'2026-03-05 資料模型討論
志明提議改用 MongoDB 儲存記憶。
大家同意先做小型實驗。',unixepoch('2026-03-05')),
    (5,'2026-03-10 部署規劃
正式環境部署在公司內部的 Linux 主機。
先用 Docker Compose 部署。',unixepoch('2026-03-10')),
    (6,'2026-03-17 發布流程討論
每兩週發布一次。
版本號採用語意化版本（SemVer）。',unixepoch('2026-03-17')),
    (7,'2026-01-20 隱私原則
使用者資料不得傳到任何第三方服務。
細節由佩珊整理成文件。',unixepoch('2026-01-20')),
    (8,'2026-02-10 帳號功能討論
第一版登入使用帳號與密碼。
忘記密碼流程下次再談。',unixepoch('2026-02-10')),
    (9,'2026-04-08 介面討論
介面只提供臺灣繁體中文。
首頁要在 2 秒內載入完成。',unixepoch('2026-04-08')),
    (10,'2026-04-21 部署檢討
每次部署前，先在預備環境跑一輪冒煙測試。',unixepoch('2026-04-21')),
    (11,'2026-05-06 日誌規範
應用程式日誌保留 30 天。
日誌裡的 Email 與電話號碼要先遮蔽。',unixepoch('2026-05-06')),
    (12,'2026-05-19 效能會議
快取採用 Redis，資料存活 10 分鐘。',unixepoch('2026-05-19')),
    (13,'2026-06-16 帳號功能討論
可以考慮加入簡訊驗證碼。',unixepoch('2026-06-16')),
    (14,'2026-06-23 背景工作設計
背景工作先用 SQLite 資料表當佇列。
每晚重建一次搜尋索引。',unixepoch('2026-06-23')),
    (15,'2026-07-14 維運例會
備份改成每天凌晨 2 點執行。
備份檔至少保留 30 天。',unixepoch('2026-07-14')),
    (16,'2026-07-28 發布流程檢討
發布前需要兩位成員核准。',unixepoch('2026-07-28')),
    (17,'2026-08-04 帳號功能決議
登入改用 Email 一次性驗證碼，不再使用密碼。
登入連續失敗 5 次就鎖定 15 分鐘。
簡訊驗證碼的提案撤回，成本太高。',unixepoch('2026-08-04')),
    (18,'2026-08-18 隱私會議
使用者刪除帳號後，7 天內清除個人資料。
是否要保存操作紀錄，這次沒有結論。',unixepoch('2026-08-18')),
    (19,'2026-09-03 事故檢討
初步懷疑主機記憶體不足，導致 9 月 1 日當機。
需要再觀察兩週。',unixepoch('2026-09-03')),
    (20,'2026-09-08 部署調整
改用 systemd 直接執行服務，不再使用 Docker。',unixepoch('2026-09-08')),
    (21,'2026-10-15 維運討論
有人提議導入 Kubernetes，尚未討論。',unixepoch('2026-10-15')),
    (22,'2026-10-20 使用者回饋整理
從客服回報來看，多數使用者可能是用手機開啟。',unixepoch('2026-10-20')),
    (23,'2026-10-27 背景工作檢討
建議背景工作佇列改用 Redis。',unixepoch('2026-10-27')),
    (24,'2026-11-02 帳號功能討論
提議支援 Google 帳號登入。',unixepoch('2026-11-02')),
    (25,'2026-11-20 維運例會
除了每天凌晨 2 點的備份，另存一份到異地 NAS。',unixepoch('2026-11-20')),
    (26,'2026-12-01 容量檢查
SQLite 資料庫檔目前約 180 MB。',unixepoch('2026-12-01')),
    (27,'2026-12-08 帳號功能決議
登入改用通行密鑰（Passkey），Email 驗證碼保留作為備援。',unixepoch('2026-12-08')),
    (28,'2026-12-15 介面討論
提議支援深色模式。',unixepoch('2026-12-15')),
    (29,'v0.1 匯入：發布前要跑完整測試，並更新 CHANGELOG。',unixepoch('2026-02-24'));

-- Every episode except #33 quotes its raw log verbatim.
INSERT INTO episodes(id, raw_log_id, content, occurred_at) VALUES
    (1,1,'本機資料庫先採用 PostgreSQL。',unixepoch('2026-01-12')),
    (2,2,'本機資料庫改用 SQLite，取代 PostgreSQL。',unixepoch('2026-06-01')),
    (3,2,'DuckDB 可作為分析用資料庫，下次再議。',unixepoch('2026-06-01')),
    (4,2,'所有服務一律離線執行，不呼叫外部 API。',unixepoch('2026-06-01')),
    (5,3,'每週日備份一次資料庫。',unixepoch('2026-02-03')),
    (6,4,'志明提議改用 MongoDB 儲存記憶。',unixepoch('2026-03-05')),
    (7,5,'正式環境部署在公司內部的 Linux 主機。',unixepoch('2026-03-10')),
    (8,5,'先用 Docker Compose 部署。',unixepoch('2026-03-10')),
    (9,6,'每兩週發布一次。',unixepoch('2026-03-17')),
    (10,6,'版本號採用語意化版本（SemVer）。',unixepoch('2026-03-17')),
    (11,7,'使用者資料不得傳到任何第三方服務。',unixepoch('2026-01-20')),
    (12,8,'第一版登入使用帳號與密碼。',unixepoch('2026-02-10')),
    (13,9,'介面只提供臺灣繁體中文。',unixepoch('2026-04-08')),
    (14,9,'首頁要在 2 秒內載入完成。',unixepoch('2026-04-08')),
    (15,10,'每次部署前，先在預備環境跑一輪冒煙測試。',unixepoch('2026-04-21')),
    (16,11,'應用程式日誌保留 30 天。',unixepoch('2026-05-06')),
    (17,11,'日誌裡的 Email 與電話號碼要先遮蔽。',unixepoch('2026-05-06')),
    (18,12,'快取採用 Redis',unixepoch('2026-05-19')),
    (19,12,'資料存活 10 分鐘',unixepoch('2026-05-19')),
    (20,13,'可以考慮加入簡訊驗證碼。',unixepoch('2026-06-16')),
    (21,14,'背景工作先用 SQLite 資料表當佇列。',unixepoch('2026-06-23')),
    (22,14,'每晚重建一次搜尋索引。',unixepoch('2026-06-23')),
    (23,15,'備份改成每天凌晨 2 點執行。',unixepoch('2026-07-14')),
    (24,15,'備份檔至少保留 30 天。',unixepoch('2026-07-14')),
    (25,16,'發布前需要兩位成員核准。',unixepoch('2026-07-28')),
    (26,17,'登入改用 Email 一次性驗證碼，不再使用密碼。',unixepoch('2026-08-04')),
    (27,17,'登入連續失敗 5 次就鎖定 15 分鐘。',unixepoch('2026-08-04')),
    (28,17,'簡訊驗證碼的提案撤回，成本太高。',unixepoch('2026-08-04')),
    (29,18,'使用者刪除帳號後，7 天內清除個人資料。',unixepoch('2026-08-18')),
    (30,18,'是否要保存操作紀錄，這次沒有結論。',unixepoch('2026-08-18')),
    (31,19,'初步懷疑主機記憶體不足，導致 9 月 1 日當機。',unixepoch('2026-09-03')),
    (32,20,'改用 systemd 直接執行服務，不再使用 Docker。',unixepoch('2026-09-08')),
    (33,29,'舊版匯入',unixepoch('2026-02-24')),
    (34,21,'有人提議導入 Kubernetes，尚未討論。',unixepoch('2026-10-15')),
    (35,22,'從客服回報來看，多數使用者可能是用手機開啟。',unixepoch('2026-10-20')),
    (36,23,'建議背景工作佇列改用 Redis。',unixepoch('2026-10-27')),
    (37,24,'提議支援 Google 帳號登入。',unixepoch('2026-11-02')),
    (38,25,'除了每天凌晨 2 點的備份，另存一份到異地 NAS。',unixepoch('2026-11-20')),
    (39,26,'SQLite 資料庫檔目前約 180 MB。',unixepoch('2026-12-01')),
    (40,27,'登入改用通行密鑰（Passkey），Email 驗證碼保留作為備援。',unixepoch('2026-12-08')),
    (41,28,'提議支援深色模式。',unixepoch('2026-12-15'));

INSERT INTO memories VALUES
    -- 資料儲存
    (1,'本機資料庫採用 PostgreSQL','DECISION','SUPERSEDED',NULL,unixepoch('2026-01-12'),unixepoch('2026-06-01'),1),
    (2,'本機資料庫改用 SQLite','DECISION','ACTIVE',1,unixepoch('2026-06-01'),NULL,1),
    (3,'評估 DuckDB 作為分析用資料庫','PROPOSAL','ACTIVE',NULL,unixepoch('2026-06-01'),NULL,1),
    (4,'所有服務一律離線執行，不呼叫外部 API','RULE','ACTIVE',NULL,unixepoch('2026-06-01'),NULL,2),
    (5,'改用 SQLite 的原因沒有寫進會議紀錄','GAP','ACTIVE',NULL,unixepoch('2026-06-02'),NULL,1),
    (6,'每週日備份一次資料庫','DECISION','SUPERSEDED',NULL,unixepoch('2026-02-03'),unixepoch('2026-07-14'),1),
    (7,'每天凌晨 2 點備份資料庫','DECISION','SUPERSEDED',6,unixepoch('2026-07-14'),unixepoch('2026-11-20'),1),
    (8,'每天凌晨 2 點備份資料庫，另存一份到異地 NAS','DECISION','ACTIVE',7,unixepoch('2026-11-20'),NULL,1),
    (9,'備份檔至少保留 30 天','RULE','ACTIVE',NULL,unixepoch('2026-07-14'),NULL,1),
    (10,'改用 MongoDB 儲存記憶','PROPOSAL','ARCHIVED',NULL,unixepoch('2026-03-05'),unixepoch('2026-04-02'),1),
    (11,'SQLite 資料庫檔目前約 180 MB','FACT','ACTIVE',NULL,unixepoch('2026-12-01'),NULL,1),
    -- 部署與維運
    (12,'正式環境部署在公司內部的 Linux 主機','FACT','ACTIVE',NULL,unixepoch('2026-03-10'),NULL,2),
    (13,'用 Docker Compose 部署','DECISION','SUPERSEDED',NULL,unixepoch('2026-03-10'),unixepoch('2026-09-08'),2),
    (14,'改用 systemd 直接執行服務，不再使用 Docker','DECISION','ACTIVE',13,unixepoch('2026-09-08'),NULL,2),
    (15,'每次部署前先在預備環境跑冒煙測試','RULE','ACTIVE',NULL,unixepoch('2026-04-21'),NULL,2),
    (16,'導入 Kubernetes','PROPOSAL','ACTIVE',NULL,unixepoch('2026-10-15'),NULL,2),
    (17,'9 月 1 日當機可能是主機記憶體不足','HYPOTHESIS','ACTIVE',NULL,unixepoch('2026-09-03'),NULL,2),
    -- 隱私與資料保存
    (18,'使用者資料不得傳到第三方服務','RULE','ACTIVE',NULL,unixepoch('2026-01-20'),NULL,3),
    (19,'應用程式日誌保留 30 天','RULE','ACTIVE',NULL,unixepoch('2026-05-06'),NULL,3),
    (20,'日誌中的 Email 與電話號碼要先遮蔽','RULE','ACTIVE',NULL,unixepoch('2026-05-06'),NULL,3),
    (21,'刪除帳號後 7 天內清除個人資料','DECISION','ACTIVE',NULL,unixepoch('2026-08-18'),NULL,3),
    (22,'是否保存操作紀錄尚未決定','GAP','ACTIVE',NULL,unixepoch('2026-08-18'),NULL,3),
    -- 帳號與登入
    (23,'登入使用帳號與密碼','DECISION','SUPERSEDED',NULL,unixepoch('2026-02-10'),unixepoch('2026-08-04'),4),
    (24,'登入改用 Email 一次性驗證碼','DECISION','SUPERSEDED',23,unixepoch('2026-08-04'),unixepoch('2026-12-08'),4),
    (25,'登入改用通行密鑰（Passkey），Email 驗證碼作為備援','DECISION','ACTIVE',24,unixepoch('2026-12-08'),NULL,4),
    (26,'登入連續失敗 5 次後鎖定 15 分鐘','RULE','ACTIVE',NULL,unixepoch('2026-08-04'),NULL,4),
    (27,'支援 Google 帳號登入','PROPOSAL','ACTIVE',NULL,unixepoch('2026-11-02'),NULL,4),
    (28,'加入簡訊驗證碼','PROPOSAL','ARCHIVED',NULL,unixepoch('2026-06-16'),unixepoch('2026-08-04'),4),
    -- 前端介面
    (29,'介面只提供臺灣繁體中文','DECISION','ACTIVE',NULL,unixepoch('2026-04-08'),NULL,5),
    (30,'支援深色模式','PROPOSAL','ACTIVE',NULL,unixepoch('2026-12-15'),NULL,5),
    (31,'首頁要在 2 秒內載入完成','RULE','ACTIVE',NULL,unixepoch('2026-04-08'),NULL,5),
    (32,'多數使用者用手機開啟','HYPOTHESIS','ACTIVE',NULL,unixepoch('2026-10-20'),NULL,5),
    -- 快取
    (33,'快取採用 Redis','DECISION','ACTIVE',NULL,unixepoch('2026-05-19'),NULL,6),
    (34,'快取資料存活 10 分鐘','RULE','ACTIVE',NULL,unixepoch('2026-05-19'),NULL,6),
    -- 背景工作
    (35,'背景工作佇列改用 Redis','PROPOSAL','ACTIVE',NULL,unixepoch('2026-10-27'),NULL,7),
    (36,'背景工作用 SQLite 資料表當佇列','DECISION','ACTIVE',NULL,unixepoch('2026-06-23'),NULL,7),
    (37,'每晚重建一次搜尋索引','DECISION','ACTIVE',NULL,unixepoch('2026-06-23'),NULL,7),
    -- 發布流程
    (38,'每兩週發布一次','DECISION','ACTIVE',NULL,unixepoch('2026-03-17'),NULL,8),
    (39,'版本號採用語意化版本（SemVer）','RULE','ACTIVE',NULL,unixepoch('2026-03-17'),NULL,8),
    (40,'發布前需要兩位成員核准','RULE','ACTIVE',NULL,unixepoch('2026-07-28'),NULL,8),
    (41,'發布前要跑完整測試','RULE','ACTIVE',NULL,unixepoch('2026-02-24'),NULL,8);

INSERT INTO memory_episode_links VALUES
    (1,1),(2,2),(3,3),(4,4),(6,5),(7,23),(8,38),(9,24),(10,6),(11,39),
    (12,7),(13,8),(14,32),(15,15),(16,34),(17,31),
    (18,11),(19,16),(20,17),(21,29),(22,30),
    (23,12),(24,26),(25,40),(26,27),(27,37),(28,20),(28,28),
    (29,13),(30,41),(31,14),(32,35),
    (33,18),(34,19),(35,36),(36,21),(37,22),
    (38,9),(39,10),(40,25),(41,33);
