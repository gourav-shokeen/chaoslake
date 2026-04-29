from __future__ import annotations

import pytest

from pathlib import Path

from chaoslake.introspector import introspect_db


def test_introspector_uses_requested_tables(tmp_path: Path) -> None:
    sqlalchemy = pytest.importorskip("sqlalchemy")

    db_path = tmp_path / "subset.db"
    engine = sqlalchemy.create_engine(f"sqlite:///{db_path}")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE customers (customer_id INTEGER PRIMARY KEY)")
        connection.exec_driver_sql(
            """
            CREATE TABLE orders (
                order_id INTEGER PRIMARY KEY,
                customer_id INTEGER,
                FOREIGN KEY(customer_id) REFERENCES customers(customer_id)
            )
            """
        )
    engine.dispose()

    schema = introspect_db(f"sqlite:///{db_path}", tables=["customers"])
    assert [table.name for table in schema.tables] == ["customers"]
