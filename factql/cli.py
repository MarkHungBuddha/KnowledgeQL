"""JSON CLI and local stdio server launcher."""

import json
from pathlib import Path
import sqlite3
import sys

import typer

from .embedding import LocalE5
from .service import FactQL

app = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False,
                  help="Read a local FactQL database or serve it over MCP stdio.")


@app.callback()
def configure(ctx: typer.Context,
              db: Path = typer.Option(..., "--db", envvar="FACTQL_DB", exists=True,
                                      dir_okay=False, resolve_path=True),
              model: Path | None = typer.Option(None, "--model", envvar="FACTQL_E5_DIR",
                                                file_okay=False)):
    """Set the database and optional local E5 directory before the command."""
    encoder = None
    if model is not None and ctx.invoked_subcommand in {"query", "serve", "schema"}:
        try:
            encoder = LocalE5(model)
        except Exception as exc:
            raise typer.BadParameter(f"Cannot load local E5 model: {exc}", param_hint="--model") from exc
    ctx.obj = FactQL(db, encoder)


def emit(method, *args):
    try:
        result = method(*args)
        payload = json.dumps(result, allow_nan=False, ensure_ascii=False)
        sys.stdout.buffer.write((payload + "\n").encode("utf8"))
    except (ValueError, sqlite3.Error) as exc:
        typer.echo(f"FactQL: {exc}", err=True)
        raise typer.Exit(1) from exc


def sql_input(sql: str) -> str:
    if sql != "-":
        return sql
    try:
        # Read at most one character beyond the query limit.
        sys.stdin.reconfigure(encoding="utf-8-sig", errors="strict")
        return sys.stdin.read(32769)
    except UnicodeDecodeError as exc:
        raise typer.BadParameter("Expected UTF-8 SQL on stdin") from exc


@app.command()
def schema(ctx: typer.Context):
    """List tables, columns and query syntax."""
    emit(ctx.obj.describe_schema)


@app.command()
def query(ctx: typer.Context, sql: str):
    """Execute one FactQL SELECT. Use - to read from stdin."""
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
def serve(ctx: typer.Context):
    """Run the four read-only MCP tools over stdio."""
    from .server import create_server

    create_server(ctx.obj).run(transport="stdio", show_banner=False)
