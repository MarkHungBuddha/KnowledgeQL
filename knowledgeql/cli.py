"""JSON CLI and local stdio server launcher."""

from enum import Enum
import json
from pathlib import Path
import sqlite3
import sys

import typer

from .embedding import LocalE5
from .service import KnowledgeQL
from .transpiler import MAX_SQL_CHARS
from . import redact, upgrade, write

app = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False,
                  help="Query and review local memory, or serve read-only MCP tools.")


@app.callback()
def configure(ctx: typer.Context,
              db: Path | None = typer.Option(None, "--db", envvar="KNOWLEDGEQL_DB",
                                             dir_okay=False, resolve_path=True),
              model: Path | None = typer.Option(None, "--model", envvar="KNOWLEDGEQL_E5_DIR",
                                                file_okay=False)):
    """Set the database and optional local E5 directory before the command."""
    if ctx.invoked_subcommand == "key":
        return
    if ctx.invoked_subcommand == "browse":
        ctx.obj = (db, model)
        return
    if db is None:
        raise typer.BadParameter("Missing option (or set KNOWLEDGEQL_DB)", param_hint="'--db'")
    if ctx.invoked_subcommand not in {"init", "demo"} and not db.is_file():
        raise typer.BadParameter("Database file does not exist", param_hint="--db")
    encoder = None
    if model is not None and ctx.invoked_subcommand in {"query", "serve", "schema", "approve", "rebuild-index"}:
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


class Provider(str, Enum):
    openai = "openai"
    anthropic = "anthropic"
    gemini = "gemini"


keys = typer.Typer(no_args_is_help=True, help="Manage API keys in the system credential store.")
app.add_typer(keys, name="key")


@keys.command("set")
def set_key(provider: Provider):
    """Enter a key interactively. Never put it in command arguments."""
    from getpass import getpass, GetPassWarning
    import warnings
    from .credentials import save_key

    def run():
        if not sys.stdin.isatty():
            raise ValueError("Use an interactive terminal for hidden input")
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            try:
                secret = getpass(f"{provider.value} API key: ")
            except (GetPassWarning, EOFError):
                raise ValueError("Hidden input unavailable") from None
        save_key(provider.value, secret)
        return {"saved": provider.value}
    emit(run)


@keys.command("status")
def key_status():
    """List credential sources without printing secrets or calling a model."""
    from .credentials import key_source
    emit(lambda: {p.value: key_source(p.value) for p in Provider})


@keys.command("delete")
def delete_key(provider: Provider):
    """Remove the system entry. Environment variables are unaffected."""
    from .credentials import delete_key as remove
    def run():
        remove(provider.value)
        return {"removed": provider.value}
    emit(run)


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
def history(ctx: typer.Context, memory_id: int):
    """Show versions, corrections and proposal decisions for a memory."""
    emit(ctx.obj.get_history, memory_id)


@app.command()
def evidence(ctx: typer.Context, memory_id: int):
    """Return linked episodes, and raw logs where the full text was kept."""
    emit(ctx.obj.get_evidence, memory_id)


@app.command()
def demo(ctx: typer.Context):
    """Create a new sample database with synthetic two-dimensional vectors."""
    emit(write.create_database, ctx.obj.path, "General", True)


class Retention(str, Enum):
    excerpts = "excerpts"
    full = "full"


@app.command()
def init(ctx: typer.Context, theme: str = "General",
         retention: Retention = typer.Option(
             Retention.excerpts, "--retention",
             help="excerpts: keep checked quotes and a source reference only. "
                  "full: also keep each masked source in full.")):
    """Create a new database with one theme and a 384-dimensional vector index."""
    emit(write.create_database, ctx.obj.path, theme, False, retention.value)


RULE_FILE = dict(exists=True, dir_okay=False, readable=True)


def _read_changes(changes: Path, zone: str):
    if str(changes) == "-":
        sys.stdin.reconfigure(encoding="utf-8-sig", errors="strict")
        text = sys.stdin.read()
    else:
        text = changes.read_text("utf-8-sig")
    items = json.loads(text)
    # A stated effective date without its own offset is read in --timezone.
    for item in items if isinstance(items, list) else []:
        if (isinstance(item, dict) and item.get("effective") not in (None, "", "unknown")
                and "timezone" not in item):
            item["timezone"] = zone
    return items


TIMEZONE = typer.Option("+08:00", "--timezone",
                        help="UTC offset for effective dates without one, such as +08:00 or +00:00.")


@app.command("import")
def import_file(ctx: typer.Context, file: Path,
                provider: Provider | None = typer.Option(None, help="Send masked data externally on confirmation."),
                manual: bool = typer.Option(False, "--manual", help="Create a draft without a model."),
                changes: Path | None = typer.Option(None, "--changes", dir_okay=False, allow_dash=True),
                group: int = 1,
                source_type: str = "", source_title: str = "", source_date: str = "",
                source_author: str = "", source_url: str = "", source_location: str = "",
                zone: str = TIMEZONE,
                confirm: str | None = typer.Option(
                    None, "--confirm", help="Digest from the preview. Without it nothing is sent."),
                codes: Path | None = typer.Option(
                    None, "--codes", **RULE_FILE, help="Customer-code regular expressions, one per line."),
                masks: Path | None = typer.Option(
                    None, "--masks", **RULE_FILE, help="Exact text to mask, one per line."),
                domains: Path | None = typer.Option(
                    None, "--domains", **RULE_FILE, help="Internal domain suffixes, one per line.")):
    """Preview a masked UTF-8 document, then stage it with --confirm. No memory is published."""
    def run():
        rules = redact.Rules.from_files(codes, masks, domains)
        if manual == (provider is not None):
            raise ValueError("Choose either --manual or --provider NAME")
        remote = provider.value if provider else None
        if (changes is not None) != (manual and confirm is not None):
            raise ValueError("Use --changes FILE only with --manual and --confirm, and supply all three")
        metadata = dict(kind=source_type, title=source_title, date=source_date,
                        author=source_author, url=source_url, location=source_location)
        if confirm is None:
            result = write.preview(ctx.obj.path, file, group, None, 8080, rules, metadata=metadata, provider=remote)
            if manual:
                return result
            typer.echo(f"External provider: {remote}. API charges may apply on confirmation.", err=True)
            typer.echo(f"Nothing was sent. Masked: {result['masked'] or 'none'}. "
                       f"Would send {len(result['candidates'])} existing memories to "
                       f"{result['destination']['url']}.", err=True)
            return result
        return write.stage(ctx.obj.path, file, group, None, 8080, confirm, rules, metadata=metadata, provider=remote,
                           items=_read_changes(changes, zone) if changes is not None else None)
    emit(run)


@app.command()
def sources(ctx: typer.Context, source_id: int | None = typer.Argument(None)):
    """List linked sources or show memories citing one source, without raw text."""
    if source_id is None:
        emit(ctx.obj.list_sources)
    else:
        emit(ctx.obj.get_source, source_id)


@app.command()
def review(ctx: typer.Context, review_id: int | None = typer.Argument(None)):
    """List pending IDs or show one source, diff and approval digest."""
    emit(write.review, ctx.obj.path, review_id)


@app.command()
def revise(ctx: typer.Context, review_id: int,
           changes: Path = typer.Argument(..., dir_okay=False, allow_dash=True,
                                          help="JSON list of changes, or - for stdin."),
           digest: str = typer.Option(..., help="Digest from review, before this edit."),
           zone: str = TIMEZONE,
           codes: Path | None = typer.Option(None, "--codes", **RULE_FILE),
           masks: Path | None = typer.Option(None, "--masks", **RULE_FILE),
           domains: Path | None = typer.Option(None, "--domains", **RULE_FILE)):
    """Replace a pending draft's changes. Use quote, type, content, action, target_id and, for CORRECT,
    reason. effective is optional: unknown, or a date YYYY-MM-DD read in --timezone."""
    def run():
        return write.revise(ctx.obj.path, review_id, digest, _read_changes(changes, zone),
                            redact.Rules.from_files(codes, masks, domains))
    emit(run)


@app.command()
def approve(ctx: typer.Context, review_id: int, digest: str = typer.Option(...),
            confirm_overlap: bool = typer.Option(
                False, "--confirm-overlap",
                help="Allow changes to past validity periods listed under affects in review.")):
    """Commit the exact reviewed batch using its SHA-256 digest."""
    emit(lambda: write.approve(ctx.obj.path, review_id, digest, ctx.obj.encoder,
                               overlap=confirm_overlap))


@app.command("index-status")
def index_status(ctx: typer.Context):
    """Count indexed and pending memories across all versions without loading E5."""
    emit(write.index_status, ctx.obj.path)


@app.command("rebuild-index")
def rebuild_index(ctx: typer.Context):
    """Fill missing vectors with --model. Safe to retry without replacing existing vectors."""
    emit(write.rebuild_index, ctx.obj.path, ctx.obj.encoder)


@app.command()
def reject(ctx: typer.Context, review_id: int):
    """Close a pending review without publishing any memories."""
    emit(write.reject, ctx.obj.path, review_id)


@app.command()
def check(ctx: typer.Context):
    """Report the file format, row counts, problems and whether writes are allowed."""
    emit(upgrade.check, ctx.obj.path)


def notices(result: dict) -> dict:
    for line in result.get("notice", []):
        typer.echo(f"Note: {line}", err=True)
    return result


@app.command("upgrade-plan")
def upgrade_plan(ctx: typer.Context, plan: Path = typer.Argument(..., dir_okay=False)):
    """Write a JSON plan for a v0.1 file. Set each memory to keep, pending or drop."""
    emit(lambda: notices(upgrade.write_plan(ctx.obj.path, plan)))


@app.command("upgrade")
def upgrade_file(ctx: typer.Context, output: Path = typer.Argument(..., dir_okay=False),
                 plan: Path = typer.Option(..., "--plan", dir_okay=False)):
    """Copy a v0.1 file into a new file by the plan. The original file is not changed."""
    emit(lambda: notices(upgrade.convert(ctx.obj.path, upgrade.read_plan(plan), output)))


@app.command("confirm-legacy")
def confirm_legacy(ctx: typer.Context, ids: list[int] | None = typer.Argument(None),
                   everything: bool = typer.Option(False, "--all",
                                                   help="Confirm every converted memory.")):
    """Let imports compare new sources against converted memories again."""
    if bool(ids) == everything:
        raise typer.BadParameter("Give memory IDs or --all")
    emit(upgrade.confirm_legacy, ctx.obj.path, None if everything else ids)


class ToolSet(str, Enum):
    all = "all"
    fixed = "fixed"


@app.command()
def serve(ctx: typer.Context,
          tools: ToolSet = typer.Option(ToolSet.all, "--tools",
                                        help="all: SQL and fixed views. fixed: fixed views only, "
                                             "no SQL and no whole raw logs.")):
    """Run read-only MCP tools over stdio."""
    from .server import create_server

    create_server(ctx.obj, tools.value).run(transport="stdio", show_banner=False)


@app.command()
def browse(ctx: typer.Context, demo: bool = typer.Option(False, "--demo", help="Open the built-in synthetic sample."),
           review: bool = typer.Option(False, "--review", help="Allow reading and deciding pending drafts."),
           manual: bool = typer.Option(False, "--manual", help="Enable draft imports without a model."),
           byok: bool = typer.Option(False, "--byok", help="Offer opt-in hosted draft imports."),
           codes: Path | None = typer.Option(None, "--codes", **RULE_FILE),
           masks: Path | None = typer.Option(None, "--masks", **RULE_FILE),
           domains: Path | None = typer.Option(None, "--domains", **RULE_FILE),
           port: int = typer.Option(0, min=0, max=65535, help="Local port; 0 picks a free one."),
           open_browser: bool = typer.Option(True, "--open/--no-open",
                                             help="Open the page in the default browser.")):
    """Browse a local database (--db FILE browse) or the built-in sample (browse --demo)."""
    from .browse import open_browser_server
    from .web_import import Imports

    db, model = ctx.obj
    if demo:
        db = None  # Never expose an environment-selected file in sample mode.
    elif db is None:
        raise typer.BadParameter("Use --db FILE before browse or add --demo")
    elif not db.is_file():
        raise typer.BadParameter("Database file does not exist", param_hint="--db")
    try:
        if manual and byok:
            raise ValueError("Choose --manual or --byok. BYOK also allows manual imports.")
        if not manual and not byok and not review and (codes or masks or domains):
            raise ValueError("Masking rules require imports or review")
        rules = redact.Rules.from_files(codes, masks, domains)
        imports = Imports(rules, byok=byok) if manual or byok else None
        with open_browser_server(db, model, port, imports=imports, review=review,
                                 rules=rules) as server:
            source = "synthetic sample" if demo else db.name
            access = "draft imports enabled" if imports else "read-only"
            if review:
                access = "draft review enabled" + (" with imports" if imports else "")
            scope = "external requests optional" if byok else "this computer only"
            typer.echo(f"KnowledgeQL ({source}, {access}, {scope})")
            typer.echo(f"Open: {server.url}")
            typer.echo("Press Ctrl+C to stop." + (" The sample is deleted on exit." if demo else ""))
            if open_browser:
                import webbrowser

                webbrowser.open(server.url)
            server.serve_forever()
    except KeyboardInterrupt:
        typer.echo("Stopped.")
    except (ValueError, sqlite3.Error, OSError) as exc:
        typer.echo(f"KnowledgeQL: {exc}", err=True)
        raise typer.Exit(1) from exc
