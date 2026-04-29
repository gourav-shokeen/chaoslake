"""Command-line interface for chaoslake."""
from __future__ import annotations  # must be first

from pathlib import Path
import tempfile
import typer
import yaml
from rich.console import Console
from rich.table import Table

from chaoslake.generator import benchmark_generation, generate_dataset
from chaoslake.introspector import introspect_db
from chaoslake.schema import load_schema

app = typer.Typer(help="Generate synthetic relational datasets from YAML schemas.")
console = Console()


@app.command()
def generate(
    schema: str = typer.Option(
        "chaoslake.yaml",
        "--schema",
        help="Path to the YAML schema file (default: chaoslake.yaml).",
    ),
    output: str = typer.Option("./output", "--output", help="Directory for generated files."),
    format: str = typer.Option("csv", "--format", help="Output format: csv or parquet."),
    seed: int | None = typer.Option(None, "--seed", help="Global random seed for reproducible output."),
    engine: str = typer.Option(
        "auto",
        "--engine",
        help="Generation engine: auto, polars, or duckdb.",
    ),
    verbose: bool = typer.Option(False, "--verbose", help="Enable detailed generation logs."),
) -> None:
    """Generate a dataset from a validated schema."""

    try:
        chaoslake_schema = load_schema(schema)
        if any(table.chaos is not None for table in chaoslake_schema.tables):
            console.print("[yellow]⚠️  Chaos mode active – output will contain deliberately dirty data.[/yellow]")
        generate_dataset(
            chaoslake_schema,
            output_dir=output,
            format=format,
            seed=seed,
            engine=engine,
            verbose=verbose,
        )
    except (ModuleNotFoundError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=2) from exc


@app.command()
def introspect(
    db: str = typer.Option(..., "--db", help="SQLAlchemy connection string."),
    tables: str | None = typer.Option(
        None,
        "--tables",
        help="Comma-separated list of tables to introspect. Defaults to all tables.",
    ),
) -> None:
    """Reflect a database schema and emit Chaoslake YAML to stdout."""

    requested_tables = [item.strip() for item in tables.split(",") if item.strip()] if tables else None
    try:
        schema = introspect_db(db, requested_tables)
    except (ModuleNotFoundError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=2) from exc

    payload = schema.model_dump(mode="json", exclude_none=True)
    typer.echo(yaml.safe_dump(payload, sort_keys=False))


@app.command()
def init():
    """Create a starter chaoslake.yaml in the current directory."""
    from rich.prompt import Confirm, Prompt

    COLUMN_TYPES = ["integer", "float", "string", "name", "email", "datetime"]

    template = """# chaoslake schema
# Edit this file, then run `chaoslake generate`
#
# Chaos controls (optional per table):
#   chaos:
#     null_probability: 0.02        # random nulls
#     duplicate_probability: 0.01   # row duplication
#     drift:                        # concept drift
#       field: amount
#       distribution: gaussian(mean=0, std=10)
#       start_after_row: 5000
#     format_inconsistency:          # messy formats
#       fields: [order_date]
#       style: mixed_us_dates

tables:
  - name: customers
    rows: 1000
    columns:
      - name: id
        type: integer
        primary_key: true
      - name: name
        type: name
      - name: email
        type: email
        unique: true
      - name: signup_date
        type: datetime
        range: [2020-01-01, 2024-01-01]

  - name: orders
    rows: 5000
    columns:
      - name: id
        type: integer
        primary_key: true
      - name: customer_id
        type: foreign_key
        references: customers.id
      - name: order_date
        type: datetime
        range: [2021-01-01, 2024-12-31]
      - name: amount
        type: float
        range: [5, 5000]
        distribution: lognormal
    # chaos:
    #   null_probability: 0.03
    #   duplicate_probability: 0.01
"""

    # ── Ask whether to go interactive ────────────────────────────────────────
    interactive = Confirm.ask(
        "[bold cyan]✨ Generate a custom schema interactively?[/bold cyan]",
    )

    if not interactive:
        # ── Static fallback ───────────────────────────────────────────────────
        path = Path("chaoslake.yaml")
        if path.exists():
            console.print("[red]❌ chaoslake.yaml already exists. Delete it first or rename it.[/red]")
            raise typer.Exit(1)
        path.write_text(template)
        console.print("[green]✔  Created chaoslake.yaml — you can now run `chaoslake generate`[/green]")
        return

    # ── Interactive questionnaire ─────────────────────────────────────────────

    # a. Table name
    table_name = Prompt.ask("[bold]Table name[/bold]", default="main_table")

    # b. Number of rows (validated)
    while True:
        rows_str = Prompt.ask("[bold]Number of rows[/bold]", default="1000")
        try:
            rows = int(rows_str)
            if rows <= 0:
                raise ValueError
            break
        except ValueError:
            console.print("[red]  Must be a positive integer. Try again.[/red]")

    # c. Auto-add a sequential `id` primary key — user never needs to think about it
    console.print("[dim]  ✔ Auto-adding an 'id' primary key column.[/dim]")
    columns: list[dict] = [{"name": "id", "type": "integer", "primary_key": True, "unique": True}]
    while True:
        console.rule("[dim]New column[/dim]")

        # Column name (required)
        while True:
            col_name = Prompt.ask("[bold]  Column name[/bold]").strip()
            if col_name:
                break
            console.print("[red]  Column name cannot be empty.[/red]")

        # Column type (choice)
        type_options = " / ".join(COLUMN_TYPES)
        while True:
            col_type = Prompt.ask(
                f"[bold]  Column type[/bold] [dim]({type_options})[/dim]",
            ).strip().lower()
            if col_type in COLUMN_TYPES:
                break
            console.print(f"[red]  Invalid type. Choose from: {type_options}[/red]")

        col_def: dict = {"name": col_name, "type": col_type}

        # Unique flag (name/email are always non-unique by default)
        if col_type not in ("name", "email"):
            is_unique = Confirm.ask("  [bold]Must values be unique?[/bold]", default=False)
            if is_unique:
                col_def["unique"] = True

        # Range for datetime
        if col_type == "datetime":
            range_str = Prompt.ask(
                "  [bold]Range[/bold] [dim](YYYY-MM-DD,YYYY-MM-DD or Enter to skip)[/dim]",
                default="",
            ).strip()
            if range_str:
                parts = [p.strip() for p in range_str.split(",")]
                if len(parts) == 2:
                    col_def["range"] = parts
                else:
                    console.print("[yellow]  ⚠ Could not parse range — skipped.[/yellow]")

        # Range for float / integer — loop until valid input or user hits Enter to use default
        if col_type in ("float", "integer"):
            default_range_hint = "0,100" if col_type == "integer" else "0.0,1.0"
            while True:
                range_str = Prompt.ask(
                    f"  [bold]Range[/bold] [dim](min,max — e.g. {default_range_hint})[/dim]",
                    default=default_range_hint,
                ).strip()
                parts = [p.strip() for p in range_str.split(",")]
                if len(parts) == 2:
                    try:
                        parsed = [float(p) if "." in p else int(p) for p in parts]
                        col_def["range"] = parsed
                        break
                    except ValueError:
                        console.print(f"[red]  ✘ '{range_str}' — values must be numbers (e.g. 0,100). Try again.[/red]")
                else:
                    console.print(f"[red]  ✘ '{range_str}' — enter exactly two numbers separated by a comma (e.g. {default_range_hint}). Try again.[/red]")

        columns.append(col_def)

        add_more = Confirm.ask("  [bold]Add another column?[/bold]")
        if not add_more:
            break

    # Primary key is always present (auto-added above — no warning needed)

    # d. Chaos block
    chaos_block: dict | None = None
    add_chaos = Confirm.ask("\n[bold]Add data chaos?[/bold]")
    if add_chaos:
        while True:
            null_str = Prompt.ask("  [bold]Null probability[/bold] [dim](0.0–1.0)[/dim]", default="0.02")
            try:
                null_prob = float(null_str)
                if not 0.0 <= null_prob <= 1.0:
                    raise ValueError
                break
            except ValueError:
                console.print("[red]  Must be a float between 0.0 and 1.0.[/red]")

        while True:
            dup_str = Prompt.ask("  [bold]Duplicate probability[/bold] [dim](0.0–1.0)[/dim]", default="0.01")
            try:
                dup_prob = float(dup_str)
                if not 0.0 <= dup_prob <= 1.0:
                    raise ValueError
                break
            except ValueError:
                console.print("[red]  Must be a float between 0.0 and 1.0.[/red]")

        chaos_block = {
            "null_probability": null_prob,
            "duplicate_probability": dup_prob,
        }

    # ── Build schema dict ─────────────────────────────────────────────────────
    table_def: dict = {
        "name": table_name,
        "rows": rows,
        "columns": columns,
    }
    if chaos_block:
        table_def["chaos"] = chaos_block

    schema_dict = {"tables": [table_def]}
    yaml_str = yaml.safe_dump(schema_dict, sort_keys=False, allow_unicode=True)

    # ── Write file ────────────────────────────────────────────────────────────
    path = Path("chaoslake.yaml")
    if path.exists():
        overwrite = Confirm.ask(
            "[yellow]❌ chaoslake.yaml already exists. Overwrite?[/yellow]",
        )
        if not overwrite:
            console.print("[dim]Aborted — no file was written.[/dim]")
            raise typer.Exit(0)

    path.write_text(yaml_str)
    console.print("[green]✔  Created chaoslake.yaml — you can now run `chaoslake generate`[/green]")


@app.command()
def check(
    schema_file: str = typer.Argument(
        "chaoslake.yaml", help="Path to the schema file"
    )
):
    """Validate a schema file without generating data."""
    try:
        load_schema(schema_file)
        console.print("[green]✔  Schema is valid[/green]")
    except Exception as e:
        console.print(f"[red]❌ Schema error: {e}[/red]")
        raise typer.Exit(1)


@app.command()
def quick():
    """Generate a tiny demo dataset (no schema file needed)."""
    demo_yaml = """tables:
  - name: users
    rows: 20
    columns:
      - name: id
        type: integer
        primary_key: true
      - name: name
        type: name
      - name: email
        type: email
        unique: true
  - name: transactions
    rows: 100
    columns:
      - name: id
        type: integer
        primary_key: true
      - name: user_id
        type: foreign_key
        references: users.id
      - name: amount
        type: float
        range: [1, 100]
    chaos:
      null_probability: 0.05
"""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(demo_yaml)
        f.flush()
        schema = load_schema(f.name)
        generate_dataset(schema, "demo_output", "csv")
    console.print("✨ Demo dataset generated in 'demo_output/'")


@app.command(hidden=True)
def bench() -> None:
    """Benchmark the available generation engines."""

    results = benchmark_generation()
    table = Table(title="chaoslake Benchmark")
    table.add_column("Engine")
    table.add_column("Seconds", justify="right")
    table.add_column("Rows / sec", justify="right")

    for result in results:
        table.add_row(
            str(result["engine"]),
            f'{float(result["seconds"]):.2f}',
            f'{float(result["rows_per_second"]):,.0f}',
        )
    console.print(table)


@app.callback()
def main() -> None:
    """Synthetic dataset generation and schema tooling."""


if __name__ == "__main__":
    app()