"""Core dataset generation engine."""

from __future__ import annotations

import random
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import polars as pl
from faker import Faker
from rich.console import Console
from rich.progress import BarColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn
from rich.table import Table

from chaoslake.base import (
    DateTimeGenerator,
    FloatGenerator,
    IntegerGenerator,
    SequentialIntegerGenerator,
    StringGenerator,
)
from chaoslake.faker_col import FakerColumnGenerator
from chaoslake.foreign_key import ForeignKeyGenerator
from chaoslake.schema import ChaoslakeSchema, ChaosConfig, ColumnSpec, TableSpec
from chaoslake.stat_col import StatDistributionGenerator, draw_distribution_samples
from chaoslake.utils import parse_reference, resolve_generation_order
from chaoslake.writer import resolve_output_path, write_table

console = Console()


@dataclass
class GenerationContext:
    """Shared generation state."""

    rng: np.random.Generator
    faker: Faker
    seed: int | None = None
    verbose: bool = False


def seed_everything(seed: int | None) -> GenerationContext:
    """Seed all randomness sources."""

    if seed is not None:
        random.seed(seed)
        np.random.seed(seed)
        Faker.seed(seed)
    faker = Faker()
    if seed is not None:
        faker.seed_instance(seed)
    return GenerationContext(rng=np.random.default_rng(seed), faker=faker, seed=seed)


def _should_use_duckdb(schema: ChaoslakeSchema, engine: str) -> bool:
    total_rows = sum(table.rows for table in schema.tables)
    if engine == "duckdb":
        return True
    if engine == "polars":
        return False
    if engine != "auto":
        raise ValueError(f"Unsupported engine '{engine}'")
    # P6: lower threshold — DuckDB is faster for medium datasets too
    return total_rows > 500_000


def _build_generator(
    column: ColumnSpec,
    table: TableSpec,
    parent_primary_keys: dict[str, pl.Series],
    ctx: GenerationContext,
):
    if column.primary_key and column.type == "integer":
        return SequentialIntegerGenerator(column, ctx.rng, ctx.faker)
    if column.type == "foreign_key":
        parent_table, parent_column = parse_reference(column.references or "")
        parent_series = parent_primary_keys.get(parent_table)
        if parent_series is None:
            raise ValueError(
                f"Foreign key column '{table.name}.{column.name}' cannot find parent table '{parent_table}'"
            )
        if parent_series.name != parent_column:
            raise ValueError(
                f"Foreign key column '{table.name}.{column.name}' references '{column.references}', "
                f"but parent primary key is '{parent_series.name}'"
            )
        return ForeignKeyGenerator(parent_series, column, ctx.rng, ctx.faker)
    if column.distribution:
        return StatDistributionGenerator(column, ctx.rng, ctx.faker)
    if column.type == "integer":
        return IntegerGenerator(column, ctx.rng, ctx.faker)
    if column.type == "float":
        return FloatGenerator(column, ctx.rng, ctx.faker)
    if column.type == "string":
        return StringGenerator(column, ctx.rng, ctx.faker)
    if column.type == "datetime":
        return DateTimeGenerator(column, ctx.rng, ctx.faker)
    if column.type in {"name", "email"}:
        return FakerColumnGenerator(column, ctx.rng, ctx.faker)
    raise ValueError(f"Unsupported column type '{column.type}'")


def _generate_clean_table(
    table: TableSpec,
    parent_primary_keys: dict[str, pl.Series],
    ctx: GenerationContext,
    progress: Progress | None = None,
    task_id: int | None = None,
) -> pl.DataFrame:
    series_list: list[pl.Series] = []
    for column in table.columns:
        generator = _build_generator(column, table, parent_primary_keys, ctx)
        series_list.append(generator.generate(table.rows))
        if progress is not None and task_id is not None:
            progress.advance(task_id, 1)
    return pl.DataFrame(series_list)


def _apply_nulls(
    df: pl.DataFrame, table: TableSpec, chaos: ChaosConfig, ctx: GenerationContext
) -> pl.DataFrame:
    if chaos.null_probability in (None, 0):
        return df

    prob = float(chaos.null_probability)

    # B9: skip only primary keys and foreign keys, not all integers/datetimes
    nullable_cols = [
        col for col in table.columns
        if not col.primary_key and col.type != "foreign_key"
    ]
    if not nullable_cols:
        return df

    # P3: build all mask columns and all null expressions in one pass each
    mask_series = [
        pl.Series(f"__mask_{col.name}", ctx.rng.random(df.height) < prob, dtype=pl.Boolean)
        for col in nullable_cols
    ]
    null_exprs = [
        pl.when(pl.col(f"__mask_{col.name}"))
        .then(None)
        .otherwise(pl.col(col.name))
        .alias(col.name)
        for col in nullable_cols
    ]
    mask_names = [s.name for s in mask_series]

    return (
        df.with_columns(mask_series)
        .with_columns(null_exprs)
        .drop(mask_names)
    )


def _apply_duplicates(df: pl.DataFrame, chaos: ChaosConfig, ctx: GenerationContext) -> pl.DataFrame:
    if chaos.duplicate_probability in (None, 0):
        return df
    duplicate_count = int(round(df.height * float(chaos.duplicate_probability)))
    if duplicate_count <= 0:
        return df
    # B3: pass numpy array directly — no .tolist() needed
    indices = ctx.rng.integers(0, df.height, size=duplicate_count)
    duplicates = df[indices]
    return pl.concat([df, duplicates], how="vertical")


def _apply_drift(df: pl.DataFrame, chaos: ChaosConfig, ctx: GenerationContext) -> pl.DataFrame:
    if chaos.drift is None:
        return df

    field = chaos.drift.field
    if field not in df.columns:
        raise ValueError(f"Drift field '{field}' does not exist")
    if df.schema[field] not in {pl.Float64, pl.Float32, pl.Int64, pl.Int32, pl.Int16, pl.Int8}:
        raise ValueError(f"Drift field '{field}' must be numeric")

    start = min(chaos.drift.start_after_row, df.height)
    tail = df.height - start
    if tail <= 0:
        return df

    noise = draw_distribution_samples(chaos.drift.distribution, tail, ctx.rng)
    baseline = df[field].cast(pl.Float64).to_numpy().copy()  # ensure writable copy
    # B4: avoid chained numpy indexing — use explicit slice assignment
    tail_slice = baseline[start:]
    valid_mask = ~np.isnan(tail_slice)
    tail_slice[valid_mask] += noise[valid_mask]
    baseline[start:] = tail_slice
    updated = pl.Series(field, baseline).fill_nan(None)
    if df.schema[field] in {pl.Int64, pl.Int32, pl.Int16, pl.Int8}:
        updated = updated.round(0)
    return df.with_columns(updated.cast(df.schema[field], strict=False))


def _apply_format_inconsistency(
    df: pl.DataFrame,
    table: TableSpec,
    chaos: ChaosConfig,
    ctx: GenerationContext,
) -> pl.DataFrame:
    if chaos.format_inconsistency is None:
        return df

    if chaos.format_inconsistency.style != "mixed_us_dates":
        raise ValueError(
            f"Unsupported format inconsistency style '{chaos.format_inconsistency.style}'"
        )

    result = df
    for field in chaos.format_inconsistency.fields:
        column_spec = next((col for col in table.columns if col.name == field), None)
        if column_spec is None:
            raise ValueError(f"Format inconsistency field '{field}' does not exist")
        if column_spec.type != "datetime":
            raise ValueError(f"Format inconsistency field '{field}' must be a datetime column")

        mask = ctx.rng.random(df.height) < 0.1
        mask_name = f"__fmt_{field}"
        result = (
            result.with_columns(pl.Series(mask_name, mask))
            .with_columns(
                pl.when(pl.col(mask_name))
                .then(pl.col(field).dt.strftime("%m/%d/%y"))
                .otherwise(pl.col(field).dt.strftime("%Y-%m-%d %H:%M:%S"))
                .alias(field)
            )
            .drop(mask_name)
        )
    return result


def _apply_chaos(df: pl.DataFrame, table: TableSpec, ctx: GenerationContext) -> pl.DataFrame:
    if table.chaos is None:
        return df
    result = _apply_nulls(df, table, table.chaos, ctx)
    result = _apply_duplicates(result, table.chaos, ctx)
    result = _apply_drift(result, table.chaos, ctx)
    result = _apply_format_inconsistency(result, table, table.chaos, ctx)
    return result


def _summary_table(records: list[tuple[str, int, Path]]) -> Table:
    table = Table(title="chaoslake Generated Tables")
    table.add_column("Table")
    table.add_column("Rows", justify="right")
    table.add_column("File")
    for name, rows, path in records:
        table.add_row(name, f"{rows:,}", str(path))
    return table


def generate_dataset_polars(
    schema: ChaoslakeSchema,
    output_dir: str,
    fmt: str = "csv",
    seed: int | None = None,
    verbose: bool = False,
    show_summary: bool = True,
) -> dict[str, pl.DataFrame]:
    """Generate a dataset with the Polars backend."""

    ctx = seed_everything(seed)
    ctx.verbose = verbose
    ordered_tables = resolve_generation_order(schema.tables)
    parent_primary_keys: dict[str, pl.Series] = {}
    generated_tables: dict[str, pl.DataFrame] = {}
    summary_rows: list[tuple[str, int, Path]] = []

    progress_columns = [
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
    ]

    with Progress(*progress_columns, console=console, transient=not verbose) as progress:
        for table in ordered_tables:
            task_id = progress.add_task(
                f"Generating {table.name}",
                total=len(table.columns),
            )
            df = _generate_clean_table(table, parent_primary_keys, ctx, progress, task_id)
            df = _apply_chaos(df, table, ctx)
            path = write_table(df, table.name, output_dir, fmt)
            parent_primary_keys[table.name] = df.get_column(table.primary_key_column.name)
            generated_tables[table.name] = df
            summary_rows.append((table.name, df.height, path))
            progress.update(task_id, completed=len(table.columns))

    if show_summary:
        console.print(_summary_table(summary_rows))
    return generated_tables


def generate_dataset_duckdb(
    schema: ChaoslakeSchema,
    output_dir: str,
    fmt: str = "csv",
    seed: int | None = None,
    verbose: bool = False,
    show_summary: bool = True,
) -> dict[str, pl.DataFrame]:
    """Generate a dataset with an in-memory DuckDB export pipeline."""

    try:
        import duckdb
    except ModuleNotFoundError as exc:
        raise ModuleNotFoundError(
            "DuckDB backend requested but duckdb is not installed. Install chaoslake[dev] or duckdb."
        ) from exc

    ctx = seed_everything(seed)
    ordered_tables = resolve_generation_order(schema.tables)
    parent_primary_keys: dict[str, pl.Series] = {}
    generated_tables: dict[str, pl.DataFrame] = {}
    summary_rows: list[tuple[str, int, Path]] = []

    connection = duckdb.connect(database=":memory:")
    try:
        with tempfile.TemporaryDirectory(prefix="chaoslake_duckdb_") as temp_root:
            for table in ordered_tables:
                df = _generate_clean_table(table, parent_primary_keys, ctx)
                df = _apply_chaos(df, table, ctx)
                temp_file = write_table(df, table.name, temp_root, "parquet")
                temp_sql_path = temp_file.as_posix().replace("'", "''")
                connection.execute(
                    f"CREATE OR REPLACE TABLE {table.name} AS SELECT * FROM read_parquet('{temp_sql_path}')"
                )
                final_path = resolve_output_path(table.name, output_dir, fmt)
                final_sql_path = final_path.as_posix().replace("'", "''")
                if fmt == "csv":
                    connection.execute(
                        f"COPY {table.name} TO '{final_sql_path}' (HEADER, DELIMITER ',')"
                    )
                else:
                    connection.execute(f"COPY {table.name} TO '{final_sql_path}' (FORMAT PARQUET)")

                parent_primary_keys[table.name] = df.get_column(table.primary_key_column.name)
                generated_tables[table.name] = df
                summary_rows.append((table.name, df.height, final_path))
                if verbose:
                    console.log(f"Exported {table.name} using DuckDB")
    finally:
        connection.close()

    if show_summary:
        console.print(_summary_table(summary_rows))
    return generated_tables


def generate_dataset(
    schema: ChaoslakeSchema,
    output_dir: str,
    format: str = "csv",
    seed: int | None = None,
    engine: str = "auto",
    verbose: bool = False,
    show_summary: bool = True,
) -> dict[str, pl.DataFrame]:
    """Generate all tables defined in a schema and write them to disk."""

    if _should_use_duckdb(schema, engine):
        return generate_dataset_duckdb(
            schema=schema,
            output_dir=output_dir,
            fmt=format,
            seed=seed,
            verbose=verbose,
            show_summary=show_summary,
        )
    return generate_dataset_polars(
        schema=schema,
        output_dir=output_dir,
        fmt=format,
        seed=seed,
        verbose=verbose,
        show_summary=show_summary,
    )


def benchmark_generation() -> list[dict[str, float | str]]:
    """Run a benchmark schema against the available backends."""

    benchmark_schema = ChaoslakeSchema.model_validate(
        {
            "tables": [
                {
                    "name": "customers",
                    "rows": 100_000,
                    "columns": [
                        {"name": "customer_id", "type": "integer", "primary_key": True},
                        {"name": "customer_name", "type": "name"},
                        {"name": "customer_email", "type": "email", "unique": True},
                    ],
                },
                {
                    "name": "orders",
                    "rows": 1_000_000,
                    "columns": [
                        {"name": "order_id", "type": "integer", "primary_key": True},
                        {
                            "name": "customer_id",
                            "type": "foreign_key",
                            "references": "customers.customer_id",
                        },
                        {
                            "name": "amount",
                            "type": "float",
                            "distribution": "lognormal",
                            "range": [5, 500],
                        },
                    ],
                },
            ]
        }
    )

    engines = ["polars"]
    try:
        import duckdb  # noqa: F401
    except ModuleNotFoundError:
        pass
    else:
        engines.append("duckdb")

    results: list[dict[str, float | str]] = []
    with tempfile.TemporaryDirectory(prefix="chaoslake_bench_") as tmpdir:
        for engine in engines:
            start = time.perf_counter()
            generate_dataset(
                benchmark_schema,
                tmpdir,
                format="parquet",
                seed=42,
                engine=engine,
                show_summary=False,
            )
            duration = time.perf_counter() - start
            total_rows = sum(table.rows for table in benchmark_schema.tables)
            results.append(
                {
                    "engine": engine,
                    "seconds": duration,
                    "rows_per_second": total_rows / duration,
                }
            )
    return results
