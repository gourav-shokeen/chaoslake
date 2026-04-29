from __future__ import annotations

import hashlib
from datetime import date, datetime
from pathlib import Path

import polars as pl

from chaoslake.generator import generate_dataset
from chaoslake.schema import load_schema


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_generate_dataset_has_expected_row_counts_and_foreign_keys(tmp_path: Path) -> None:
    schema = load_schema("tests/fixtures/ecommerce.yaml")

    generated = generate_dataset(schema, str(tmp_path), format="csv", seed=42, engine="polars")

    assert generated["customers"].height == 100
    assert generated["orders"].height == 250
    assert (tmp_path / "customers.csv").exists()
    assert (tmp_path / "orders.csv").exists()

    customer_ids = set(generated["customers"]["customer_id"].to_list())
    order_customer_ids = set(generated["orders"]["customer_id"].to_list())
    assert order_customer_ids.issubset(customer_ids)
    assert generated["customers"].null_count().sum_horizontal().item() == 0
    assert generated["orders"].null_count().sum_horizontal().item() == 0


def test_datetime_ranges_are_respected(tmp_path: Path) -> None:
    schema = load_schema("tests/fixtures/ecommerce.yaml")
    generated = generate_dataset(schema, str(tmp_path), format="parquet", seed=7, engine="polars")

    customers = generated["customers"]
    signup_dates = customers["signup_date"]
    lower = datetime.fromisoformat("2024-01-01T00:00:00")
    upper = datetime.fromisoformat("2024-12-31T23:59:59")

    assert signup_dates.min() >= lower
    assert signup_dates.max() <= upper


def test_datetime_ranges_accept_yaml_dates(tmp_path: Path) -> None:
    schema_path = tmp_path / "dates.yaml"
    schema_path.write_text(
        """
tables:
  - name: events
    rows: 25
    columns:
      - name: id
        type: integer
        primary_key: true
      - name: happened_at
        type: datetime
        range: [2024-01-01, 2024-12-31]
""".strip(),
        encoding="utf-8",
    )
    schema = load_schema(str(schema_path))

    happened_at_column = next(
        column for column in schema.tables[0].columns if column.name == "happened_at"
    )
    assert happened_at_column.range == [date(2024, 1, 1), date(2024, 12, 31)]

    generated = generate_dataset(schema, str(tmp_path), format="csv", seed=3, engine="polars")

    happened_at = generated["events"]["happened_at"]
    assert happened_at.min() >= datetime(2024, 1, 1)
    assert happened_at.max() <= datetime(2024, 12, 31, 23, 59, 59)


def test_chaos_mode_applies_nulls_duplicates_drift_and_formatting(tmp_path: Path) -> None:
    schema = load_schema("tests/fixtures/chaos.yaml")
    generated = generate_dataset(schema, str(tmp_path), format="csv", seed=99, engine="polars")

    orders = generated["orders"]
    clean_head_mean = orders.slice(0, 60)["amount"].drop_nulls().mean()
    drift_tail_mean = orders.slice(60, orders.height - 60)["amount"].drop_nulls().mean()

    assert orders["note"].null_count() > 0
    assert orders.height > 100
    assert orders.unique().height < orders.height
    assert drift_tail_mean > clean_head_mean
    assert orders.schema["order_date"] == pl.String
    assert any("/" in value for value in orders["order_date"].drop_nulls().to_list())


def test_seeded_generation_is_bit_identical(tmp_path: Path) -> None:
    schema = load_schema("tests/fixtures/ecommerce.yaml")
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"

    generate_dataset(schema, str(first_dir), format="csv", seed=42, engine="polars")
    generate_dataset(schema, str(second_dir), format="csv", seed=42, engine="polars")

    for file_name in ("customers.csv", "orders.csv"):
        assert _file_sha256(first_dir / file_name) == _file_sha256(second_dir / file_name)


def test_clean_schema_remains_pristine(tmp_path: Path) -> None:
    schema = load_schema("tests/fixtures/ecommerce.yaml")
    generated = generate_dataset(schema, str(tmp_path), format="csv", seed=11, engine="polars")

    for frame in generated.values():
        assert frame.null_count().sum_horizontal().item() == 0


def test_introspection_round_trip_for_sqlite(tmp_path: Path) -> None:
    pytest = __import__("pytest")
    sqlalchemy = pytest.importorskip("sqlalchemy")

    from chaoslake.introspector import introspect_db

    db_path = tmp_path / "roundtrip.db"
    engine = sqlalchemy.create_engine(f"sqlite:///{db_path}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            """
            CREATE TABLE customers (
                customer_id INTEGER PRIMARY KEY,
                email TEXT NOT NULL
            )
            """
        )
        connection.exec_driver_sql(
            """
            CREATE TABLE orders (
                order_id INTEGER PRIMARY KEY,
                customer_id INTEGER NOT NULL,
                created_at TIMESTAMP,
                FOREIGN KEY(customer_id) REFERENCES customers(customer_id)
            )
            """
        )
    engine.dispose()

    schema = introspect_db(f"sqlite:///{db_path}")
    assert [table.name for table in schema.tables] == ["customers", "orders"]
    assert schema.tables[1].columns[1].type == "foreign_key"
    assert schema.tables[1].columns[1].references == "customers.customer_id"
