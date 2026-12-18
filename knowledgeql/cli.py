"""JSON CLI and local stdio server launcher."""

import json
from pathlib import Path
import sqlite3
import sys

import typer

from .embedding import LocalE5
from .service import KnowledgeQL
from .transpiler import MAX_SQL_CHARS
from . import write

app = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False,
                  help="Query and review local memory, or serve read-only MCP tools.")


@app.callback()
def configure(ctx: typer.Context,
              db: Path = typer.Option(..., "--db", envvar="KNOWLEDGEQL_DB",
                                      dir_okay=False, resolve_path=True),
              model: Path | None = typer.Option(None, "--model", envvar="KNOWLEDGEQL_E5_DIR",
                                                file_okay=False)):
    """Set the database and optional local E5 directory before the command."""
    if ctx.invoked_subcommand not in {"init", "demo"} and not db.is_file():
        raise typer.BadParameter("Database file does not exist", param_hint="--db")
    encoder = None
    if model is not None and ctx.invoked_subcommand in {"query", "serve", "schema", "approve"}:
        try:
            encoder = LocalE5(model)
        except Exception as exc:
            raise typer.BadParameter(f"Cannot load local E5 model: {exc}", param_hint="--model") from exc
    ctx.obj = KnowledgeQL(db, encoder)


def emit(method, *args):
    try:
        result = method(*args)
        payload = json.dumps(result, allow_nan=False, ensure_ascii=False)
        sys.stdout.buffer.write((payload + "\n").encode("utf8"))
    except (ValueError, sqlite3.Error, OSError, OverflowError) as exc:
        typer.echo(f"KnowledgeQL: {exc}", err=True)
        raise typer.Exit(1) from exc


def sql_input(sql: str) -> str:
    if sql != "-":
        return sql
    try:
        # Read at most one character beyond the query limit.
        sys.stdin.reconfigure(encoding="utf-8-sig", errors="strict")
        return sys.stdin.read(MAX_SQL_CHARS + 1)
    except UnicodeDecodeError as exc:
        raise typer.BadParameter("Expected UTF-8 SQL on stdin") from exc


@app.command()
def schema(ctx: typer.Context):
    """List tables, columns and query syntax."""
    emit(ctx.obj.describe_schema)


@app.command()
def query(ctx: typer.Context, sql: str):
    """Execute one KnowledgeQL SELECT. Use - to read from stdin."""
    emit(ctx.obj.query_memory, sql_input(sql))


@app.command()
def explain(ctx: typer.Context, sql: str):
    """Show the SQLite rewrite without execution. Use - to read from stdin."""
    emit(ctx.obj.explain_query, sql_input(sql))


@app.command()
def evidence(ctx: typer.Context, memory_id: int):
    """Return linked episodes and raw logs."""
    emit(ctx.obj.get_evidence, memory_id)


@app.command()
def demo(ctx: typer.Context):
    """Create a new sample database with synthetic two-dimensional vectors."""
    emit(write.create_database, ctx.obj.path, "General", True)


@app.command()
def init(ctx: typer.Context, theme: str = "General"):
    """Create a new database with one theme and a 384-dimensional vector index."""
    emit(write.create_database, ctx.obj.path, theme)


@app.command("import")
def import_file(ctx: typer.Context, file: Path, llm: str = typer.Option(...),
                group: int = 1, port: int = 8080):
    """Stage a UTF-8 document using a local chat server. No memory is published."""
    emit(write.stage, ctx.obj.path, file, group, llm, port)


@app.command()
def review(ctx: typer.Context, review_id: int | None = typer.Argument(None)):
    """List pending IDs or show one source, diff and approval digest."""
    emit(write.review, ctx.obj.path, review_id)


@app.command()
def approve(ctx: typer.Context, review_id: int, digest: str = typer.Option(...)):
    """Commit the exact reviewed batch using its SHA-256 digest."""
    emit(write.approve, ctx.obj.path, review_id, digest, ctx.obj.encoder)


@app.command()
def reject(ctx: typer.Context, review_id: int):
    """Close a pending review without publishing any memories."""
    emit(write.reject, ctx.obj.path, review_id)


@app.command()
def serve(ctx: typer.Context):
    """Run the four read-only MCP tools over stdio."""
    from .server import create_server

    create_server(ctx.obj).run(transport="stdio", show_banner=False)
