# FactQL

English · [繁體中文](README.zh-TW.md)

FactQL lets people and AI agents query memory with SQL. To find out which database a team chose on a given date, exclude proposals, select the decision in effect that day, and follow its source links to the original conversation.

The SQLite schema and fixtures are ready. The v0.1 rewriter and local model are still planned. Embeddings will run locally without sending queries or memories to an external API. Model selection is open. Tests use fixed two-dimensional vectors.

## Run the tests locally

Use Python 3.12+ with SQLite built with FTS5 and loadable extensions. After creating the virtual environment, run the activation command for your platform.

```sh
python -m venv .venv
```

Run `.\.venv\Scripts\Activate.ps1` in Windows PowerShell or `source .venv/bin/activate` on macOS and Linux.

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

## Query entry points

Agents should start with `current_memories`. This view includes ACTIVE memories within their validity window, including open proposals. Filter by type for confirmed decisions. Use `memories` for audits and historical queries across all versions.

```sql
SELECT id, content FROM current_memories WHERE type = 'DECISION';
SELECT id, content, status, supersedes_id FROM memories ORDER BY id;
```

The SQLite examples below run against the fixtures. The FactQL syntax is a draft.

## Stack

Python's sqlite3 driver connects to SQLite. [SQLGlot](https://sqlglot.com/sqlglot.html) will parse and rewrite queries. SQLite handles joins, filtering, sorting and recursion. [sqlite-vec](https://alexgarcia.xyz/sqlite-vec/features/knn.html) handles vector search and FTS5 handles keyword search. The CLI and FastMCP server will share a read-only query interface.

If distributing a single executable becomes a priority, evaluate Go with the [CGO or WASM bindings](https://alexgarcia.xyz/sqlite-vec/go.html). Verify SQLite dialect support, alias resolution and generated SQL against the same fixtures before switching. Model weights also need a distribution plan.

## Storage

| Layer | Tables and purpose |
| --- | --- |
| L1 | Append-only `raw_logs` preserves original conversations and documents |
| L2 | `episodes` groups material by event for on-demand verification |
| L3 | Each row in `memories` holds one claim. `memories_vec.rowid` matches `memories.id`. `memory_episode_links` points to source episodes |
| L4 | `themes` defines topics. `memories.group_id` references `themes.id`. `theme_edges` records directed relationships |

`memories.type` accepts DECISION, FACT, RULE, PROPOSAL, GAP or HYPOTHESIS. Current `status` is ACTIVE, SUPERSEDED or ARCHIVED. A new version points to its predecessor through `supersedes_id`. Set the previous version's `valid_to` when replacing or archiving it.

## Draft v0.1 query syntax

Use extension functions as top-level WHERE predicates joined by AND. Qualify columns with aliases and pass arguments by position. The rewriter will validate column origins, literal types and ranges, reject ambiguous references and allocate distinct parameter and CTE names. Each pair shows FactQL followed by SQLite.

### 1. Semantic similarity

With two arguments, return every match above the threshold. Embed the query once and bind it to `:q`. Use nonzero vectors from the same model and dimension as the index. Similarity equals one minus cosine distance and ranges from −1 to 1. Memories without vectors cannot match.

```sql
SELECT m.id FROM memories AS m
WHERE m.type = 'DECISION' AND SEMANTIC_MATCH(m.content, 'database') > 0.8;
```

```sql
SELECT m.id FROM memories AS m
WHERE m.type = 'DECISION' AND m.id IN (
  SELECT rowid FROM memories_vec
  WHERE 1 - vec_distance_cosine(embedding, :q) > :threshold
);
```

The optional third argument k limits candidates to the nearest k vectors globally (proposed range 1–100). Declare `distance_metric=cosine` on the vector column. Outer filters apply after KNN. If the nearest 20 entries are proposals and the 21st is a qualifying decision, this query returns no rows. Use an outer ORDER BY to specify result order.

```sql
SELECT m.id FROM memories AS m
WHERE m.type = 'DECISION' AND SEMANTIC_MATCH(m.content, 'database', 20) > 0.8;
```

```sql
SELECT m.id FROM memories AS m
WHERE m.type = 'DECISION' AND m.id IN (
  SELECT rowid FROM memories_vec
  WHERE embedding MATCH :q AND k = :k AND 1 - distance > :threshold
);
```

### 2. Validity at a point in time

VALID_AT avoids ambiguity with AS aliases in FROM. Convert midnight UTC on the given date to Unix seconds and bind it to `:t`. Timestamps use Unix seconds. Intervals include the start and exclude the end. A NULL end is open-ended. Omitting this predicate on `memories` keeps all versions.

```sql
SELECT m.id FROM memories AS m
WHERE VALID_AT(m.valid_from, m.valid_to, '2026-06-01');
```

```sql
SELECT m.id FROM memories AS m
WHERE m.valid_from <= :t AND (m.valid_to IS NULL OR :t < m.valid_to);
```

Historical queries must avoid an implicit `status = 'ACTIVE'` filter because a decision may have been replaced later. Reconstructing what the system knew at the time would also require transaction history.

### 3. Related groups

IN_RELATED_GROUPS takes the group column, starting group, edge type and hop limit (proposed range 0–4). Follow outgoing HARD_CONSTRAINT edges from group 7 for up to two hops, including the starting group. Other WHERE conditions still apply.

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

UNION deduplicates nodes at each depth. The hop limit bounds cycles and IN prevents duplicate memories. Merge generated CTEs into any existing WITH clause.

## Planned read-only controls and milestones

1. Parse exactly one SELECT with an optional WITH clause. Check nested queries, tables and functions against allowlists before and after rewriting. Reject multiple statements, writes following WITH, ATTACH, PRAGMA and load_extension.
2. Open SQLite with [mode=ro](https://sqlite.org/uri.html), load only the designated sqlite-vec extension during startup and disable extension loading immediately. Use query_only, the [SQLite authorizer](https://sqlite.org/c3ref/set_authorizer.html), execution deadlines and row limits.
3. Phases 0–1 cover storage, fixtures, proposal filtering, version boundaries, vector thresholds, KNN omissions, cycles and read-only enforcement. Phase 2 adds the CLI and MCP tools `describe_schema` and `query_memory(sql)`. Phase 3 adds memory extraction, replacement detection and diff review.
