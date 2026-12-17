"""Translate a deliberately small SQLite SELECT dialect into bound SQL."""

from dataclasses import dataclass
from datetime import date
import re

import sqlglot
from sqlglot import exp

from .embedding import Encoder, vector

MAX_SQL_CHARS = 32768
TABLES = {"memories", "current_memories", "episodes", "raw_logs", "memory_episode_links",
          "themes", "theme_edges", "memories_fts", "memories_vec"}
EXTENSIONS = {"semantic_match", "valid_at", "in_related_groups"}
FUNCTIONS = {"count", "avg", "min", "max", "sum", "lower", "upper", "length",
             "coalesce", "abs", "round", "like", "match", "unixepoch", "vec_distance_cosine"}
NODES = {
    exp.Select, exp.With, exp.CTE, exp.Subquery, exp.Union, exp.From, exp.Join,
    exp.Table, exp.TableAlias, exp.Alias, exp.Identifier, exp.Column, exp.Star,
    exp.Where, exp.Group, exp.Order, exp.Ordered, exp.Limit, exp.Offset, exp.Having,
    exp.Distinct, exp.Literal, exp.Boolean, exp.Null, exp.Paren, exp.Neg, exp.Not,
    exp.And, exp.Or, exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Is,
    exp.In, exp.Exists, exp.Like, exp.Match, exp.Between, exp.Add, exp.Sub, exp.Mul,
    exp.Count, exp.Avg, exp.Sum, exp.Min, exp.Max, exp.Lower, exp.Upper, exp.Length,
    exp.Coalesce, exp.Abs, exp.Round,
}


@dataclass(frozen=True)
class Plan:
    sql: str
    params: dict


def validate(tree, *, generated=False):
    if not isinstance(tree, exp.Select):
        raise ValueError("Expected one SELECT")
    ctes = {cte.alias.lower() for cte in tree.find_all(exp.CTE)}
    if ctes & TABLES:
        raise ValueError("CTEs cannot shadow storage tables")
    for node in tree.walk():
        if isinstance(node, exp.Table):
            if (not isinstance(node.this, exp.Identifier) or node.db or node.catalog
                    or node.name.lower() not in TABLES | ctes):
                raise ValueError("Unknown table or table function")
        elif isinstance(node, exp.Identifier):
            if not generated and node.name.lower().startswith("fq_"):
                raise ValueError("The fq_ prefix is reserved")
        elif isinstance(node, exp.Anonymous):
            allowed = {"vec_distance_cosine"} if generated else EXTENSIONS
            if node.name.lower() not in allowed:
                raise ValueError("Unsupported function")
        elif generated and isinstance(node, exp.Placeholder):
            continue
        elif type(node) not in NODES:
            raise ValueError(f"Unsupported SQL node: {node.key}")


def literal(node, kind):
    if not isinstance(node, exp.Literal) or node.is_string != (kind is str):
        raise ValueError("Expected a literal of the specified type")
    if kind is str and not node.this.strip():
        raise ValueError("Empty string")
    return kind(node.this)


def integer(node, low, high):
    value = literal(node, int)
    if not low <= value <= high:
        raise ValueError(f"Expected integer in [{low}, {high}]")
    return value


def source(predicate, column, name):
    parent = predicate.parent
    while isinstance(parent, (exp.And, exp.Paren)):
        parent = parent.parent
    if not isinstance(parent, exp.Where) or not isinstance(parent.parent, exp.Select):
        raise ValueError("Extensions require a top-level WHERE conjunct")
    return resolve_alias(parent.parent, column, name)


def resolve_alias(select, column, name):
    if not isinstance(column, exp.Column) or column.name.lower() != name or column.db:
        raise ValueError(f"Expected qualified {name}")
    relations = []
    if select.args.get("from_"):
        relations.append(select.args["from_"].this)
    relations.extend(join.this for join in select.args.get("joins", []))
    matches = [r for r in relations if r.alias and r.alias.lower() == column.table.lower()]
    if (len(matches) != 1 or not isinstance(matches[0], exp.Table)
            or matches[0].name.lower() not in {"memories", "current_memories"}):
        raise ValueError("Expected an explicit memories or current_memories alias")
    return column.table


def rank_matches(fn, q):
    order = fn.parent
    select = order.parent.parent
    if (not isinstance(select, exp.Select) or not order.args.get("desc")
            or select.args.get("group") or select.args.get("distinct")
            or any(select.find_all(exp.AggFunc))):
        raise ValueError("Use ORDER BY SEMANTIC_MATCH(...) DESC on ungrouped rows")
    alias = resolve_alias(select, fn.expressions[0], "content")
    key = exp.column("id", table=alias, quoted=True)
    # Score only eligible memories, without joining extra columns into SELECT *.
    score = parse(f"SELECT 1 - vec_distance_cosine(fq_v.embedding, {q}) FROM memories_vec fq_v")
    score = score.where(exp.column("rowid", table="fq_v").eq(key))
    fn.replace(score.subquery())
    select.where(key.copy().isin(query=parse("SELECT rowid FROM memories_vec")), copy=False)


def parse(sql):
    try:
        statements = sqlglot.parse(sql, read="sqlite")
    except sqlglot.errors.SqlglotError as exc:
        raise ValueError("Invalid SQL") from exc
    if len(statements) != 1:
        raise ValueError("Expected one statement")
    return statements[0]


def compile_query(sql: str) -> tuple[Plan, dict[str, str]]:
    """Validate and rewrite SQL, leaving query vectors unbound for inspection."""
    if len(sql) > MAX_SQL_CHARS or "\x00" in sql:
        raise ValueError("Invalid SQL input")
    tree = parse(sql)
    validate(tree)
    params = {}
    embeddings = {}
    for i, fn in enumerate(list(tree.find_all(exp.Anonymous))):
        name = fn.name.lower()
        args = fn.expressions
        prefix = f"fq_{i}_"

        def bind(key, value):
            params[prefix + key] = value
            return ":" + prefix + key

        if name == "valid_at" and len(args) == 3:
            start, end, day = args
            if source(fn, start, "valid_from").lower() != source(fn, end, "valid_to").lower():
                raise ValueError("Mismatched validity columns")
            text = literal(day, str)
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
                raise ValueError("Expected YYYY-MM-DD")
            seconds = (date.fromisoformat(text) - date(1970, 1, 1)).days * 86400
            t = exp.Placeholder(this=bind("t", seconds)[1:])
            expired_after = exp.LT(this=t.copy(), expression=end.copy())
            fn.replace(exp.and_(exp.LTE(this=start.copy(), expression=t),
                                exp.or_(end.copy().is_(exp.Null()), expired_after)))
        elif name == "in_related_groups" and len(args) == 4:
            group, seed, edge, hops = args
            source(fn, group, "group_id")
            seed = bind("seed", integer(seed, 0, 2**63 - 1))
            edge = bind("edge", literal(edge, str))
            hops = bind("hops", integer(hops, 0, 4))
            cte = prefix + "groups"
            # Only generated identifiers and placeholder names enter SQL templates.
            extra = parse(f"""
                WITH RECURSIVE {cte}(id, depth) AS (
                    SELECT {seed}, 0
                    UNION
                    SELECT e.to_group_id, g.depth + 1
                    FROM {cte} AS g JOIN theme_edges AS e ON e.from_group_id = g.id
                    WHERE e.edge_type = {edge} AND g.depth < {hops}
                ) SELECT id FROM {cte}
            """)
            clause = extra.args["with_"]
            extra.set("with_", None)
            if tree.args.get("with_"):
                tree.args["with_"].set("recursive", True)
                tree.args["with_"].append("expressions", clause.expressions[0])
            else:
                tree.set("with_", clause)
            fn.replace(group.copy().isin(query=extra))
        elif name == "semantic_match" and len(args) == 2 and isinstance(fn.parent, exp.Ordered):
            q = ":" + embeddings.setdefault(literal(args[1], str), prefix + "q")
            rank_matches(fn, q)
        elif name == "semantic_match" and len(args) in (2, 3):
            pred = fn.parent
            if not isinstance(pred, exp.GT) or pred.this is not fn:
                raise ValueError("Expected SEMANTIC_MATCH(...) > threshold")
            alias = source(pred, args[0], "content")
            text = literal(args[1], str)
            threshold = pred.expression
            score = (-literal(threshold.this, float) if isinstance(threshold, exp.Neg)
                     else literal(threshold, float))
            if not -1 <= score <= 1:
                raise ValueError("Similarity must be in [-1, 1]")
            q = ":" + embeddings.setdefault(text, prefix + "q")
            limit = bind("threshold", score)
            if len(args) == 3:
                k = bind("k", integer(args[2], 1, 100))
                condition = f"embedding MATCH {q} AND k = {k} AND 1 - distance > {limit}"
            else:
                condition = f"1 - vec_distance_cosine(embedding, {q}) > {limit}"
            lookup = parse(f"SELECT rowid FROM memories_vec WHERE {condition}")
            pred.replace(exp.column("id", table=alias, quoted=True).isin(query=lookup))
        else:
            raise ValueError("Wrong extension arity")

    validate(tree, generated=True)
    output = tree.sql(dialect="sqlite", comments=False, unsupported_level=sqlglot.ErrorLevel.RAISE)
    validate(parse(output), generated=True)
    return Plan(output, params), embeddings


def transpile(sql: str, encoder: Encoder | None = None) -> Plan:
    plan, embeddings = compile_query(sql)
    params = plan.params.copy()
    for text, key in embeddings.items():
        if encoder is None:
            raise ValueError("Semantic search requires a local encoder")
        params[key] = vector(encoder.query(text), encoder.dimensions)
    return Plan(plan.sql, params)
