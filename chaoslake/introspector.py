"""Database introspection."""

from __future__ import annotations

from typing import Iterable

from chaoslake.schema import ChaoslakeSchema, ColumnSpec, TableSpec


def _type_name(sqlalchemy_type: object) -> str:
    return sqlalchemy_type.__class__.__name__.lower()


def _map_type(sqlalchemy_type: object, has_foreign_key: bool) -> str:
    if has_foreign_key:
        return "foreign_key"
    name = _type_name(sqlalchemy_type)
    if any(token in name for token in ("int", "bigint", "smallint")):
        return "integer"
    if any(token in name for token in ("numeric", "float", "double", "real", "decimal")):
        return "float"
    if any(token in name for token in ("date", "time")):
        return "datetime"
    return "string"


def introspect_db(connection_string: str, tables: list[str] | None = None) -> ChaoslakeSchema:
    """Reflect database metadata and convert it into a Chaoslake schema."""

    try:
        from sqlalchemy import MetaData, create_engine
    except ModuleNotFoundError as exc:
        raise ModuleNotFoundError(
            "SQLAlchemy is required for introspection. Install chaoslake[dev] or sqlalchemy."
        ) from exc

    engine = create_engine(connection_string)
    metadata = MetaData()
    # M3: use connection context to avoid SQLAlchemy 2.0 deprecation of bind= on engine
    with engine.connect() as conn:
        metadata.reflect(bind=conn, only=tables)

    selected_tables: Iterable = metadata.sorted_tables
    table_specs: list[TableSpec] = []

    for table in selected_tables:
        column_specs: list[ColumnSpec] = []
        for column in table.columns:
            foreign_keys = list(column.foreign_keys)
            reference = None
            if foreign_keys:
                fk = foreign_keys[0]
                reference = f"{fk.column.table.name}.{fk.column.name}"
            column_specs.append(
                ColumnSpec(
                    name=column.name,
                    type=_map_type(column.type, bool(foreign_keys)),
                    primary_key=bool(column.primary_key),
                    unique=bool(column.unique),
                    references=reference,
                )
            )

        table_specs.append(
            TableSpec(
                name=table.name,
                # B6: 1000 is a sensible default — users can adjust before running generate
                rows=1000,
                columns=column_specs,
            )
        )

    engine.dispose()
    if not table_specs:
        requested = ", ".join(tables) if tables else "all tables"
        raise ValueError(f"No tables were introspected from '{connection_string}' for {requested}")
    return ChaoslakeSchema(tables=table_specs)
