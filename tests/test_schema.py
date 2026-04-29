from __future__ import annotations

from pathlib import Path

import pytest

from chaoslake.schema import load_schema


def test_load_schema_validates_fixture() -> None:
    schema = load_schema("tests/fixtures/ecommerce.yaml")

    assert len(schema.tables) == 2
    assert schema.tables[0].name == "customers"
    assert schema.tables[1].columns[1].references == "customers.customer_id"


def test_load_schema_rejects_missing_fk_reference(tmp_path: Path) -> None:
    schema_path = tmp_path / "invalid.yaml"
    schema_path.write_text(
        """
tables:
  - name: broken
    rows: 10
    columns:
      - name: id
        type: integer
        primary_key: true
      - name: parent_id
        type: foreign_key
""".strip(),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="foreign_key column 'parent_id' must define references"):
        load_schema(str(schema_path))
