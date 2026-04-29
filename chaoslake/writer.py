"""File writing helpers."""

from __future__ import annotations

from pathlib import Path

import polars as pl


def resolve_output_path(name: str, output_dir: str, fmt: str) -> Path:
    """Resolve a safe output path under the requested output directory."""

    root = Path(output_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = (root / f"{name}.{fmt}").resolve()
    try:
        target.relative_to(root)
    except ValueError:
        raise ValueError(
            f"Table name '{name}' would write outside the output directory '{root}'. "
            "Use a simple identifier without path separators."
        )
    return target


def write_table(df: pl.DataFrame, name: str, output_dir: str, fmt: str) -> Path:
    """Write a table to disk using Polars' native writers."""

    if fmt not in {"csv", "parquet"}:
        raise ValueError(f"Unsupported output format '{fmt}'")

    target = resolve_output_path(name, output_dir, fmt)

    if fmt == "csv":
        df.write_csv(target)
    else:
        df.write_parquet(target)
    return target
