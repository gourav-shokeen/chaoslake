"""Schema models and YAML loading."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

ColumnType = Literal["integer", "float", "string", "name", "email", "datetime", "foreign_key"]
IDENTIFIER_RE = r"^[A-Za-z_][A-Za-z0-9_]*$"


class DriftConfig(BaseModel):
    """Configuration for post-generation distribution drift."""

    field: str = Field(pattern=IDENTIFIER_RE)
    distribution: str
    start_after_row: int = Field(ge=0)


class FormatInconsistencyConfig(BaseModel):
    """Configuration for date formatting inconsistencies."""

    fields: list[str] = Field(min_length=1)
    style: str

    @field_validator("fields")
    @classmethod
    def validate_fields(cls, value: list[str]) -> list[str]:
        for item in value:
            if not item or not isinstance(item, str):
                raise ValueError("format_inconsistency fields must be non-empty strings")
        return value


class ChaosConfig(BaseModel):
    """Optional dirty-data settings."""

    null_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    duplicate_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    drift: DriftConfig | None = None
    format_inconsistency: FormatInconsistencyConfig | None = None


class ColumnSpec(BaseModel):
    """Schema for a single column."""

    name: str = Field(pattern=IDENTIFIER_RE)
    type: ColumnType
    primary_key: bool = False
    unique: bool = False
    range: list[Any] | None = None
    distribution: str | None = None
    references: str | None = None

    @field_validator("range")
    @classmethod
    def validate_range(cls, value: list[Any] | None) -> list[Any] | None:
        if value is None:
            return value
        if len(value) != 2:
            raise ValueError("range must contain exactly two values")
        return value

    @model_validator(mode="after")
    def validate_foreign_key(self) -> "ColumnSpec":
        if self.type == "foreign_key" and not self.references:
            raise ValueError(f"foreign_key column '{self.name}' must define references")
        if self.type != "foreign_key" and self.references:
            raise ValueError(f"non-foreign key column '{self.name}' cannot define references")
        return self


class TableSpec(BaseModel):
    """Schema for a single table."""

    name: str = Field(pattern=IDENTIFIER_RE)
    rows: int = Field(gt=0)
    columns: list[ColumnSpec] = Field(min_length=1)
    chaos: ChaosConfig | None = None

    @model_validator(mode="after")
    def validate_columns(self) -> "TableSpec":
        # B1: normalise name to lowercase so FK lookups and filenames are consistent
        object.__setattr__(self, "name", self.name.lower())
        seen: set[str] = set()
        primary_keys = [column.name for column in self.columns if column.primary_key]
        for column in self.columns:
            if column.name in seen:
                raise ValueError(f"duplicate column name '{column.name}' in table '{self.name}'")
            seen.add(column.name)
        if len(primary_keys) == 0:
            raise ValueError(
                f"table '{self.name}' has no primary key — "
                "add `primary_key: true` to one integer column"
            )
        if len(primary_keys) > 1:
            raise ValueError(
                f"table '{self.name}' defines {len(primary_keys)} primary keys "
                f"({', '.join(primary_keys)}) — only one is allowed"
            )
        return self

    @property
    def primary_key_column(self) -> ColumnSpec:
        return next(column for column in self.columns if column.primary_key)


class ChaoslakeSchema(BaseModel):
    """Top-level schema."""

    tables: list[TableSpec] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_tables(self) -> "ChaoslakeSchema":
        seen: set[str] = set()
        for table in self.tables:
            if table.name in seen:
                raise ValueError(f"duplicate table name '{table.name}'")
            seen.add(table.name)
        return self


def load_schema(path: str) -> ChaoslakeSchema:
    """Read YAML from disk and validate it as a Chaoslake schema."""

    schema_path = Path(path)
    try:
        raw_text = schema_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"Unable to read schema file '{schema_path}': {exc}") from exc

    try:
        payload = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid YAML in '{schema_path}': {exc}") from exc

    if payload is None:
        raise ValueError(f"Schema file '{schema_path}' is empty")

    try:
        return ChaoslakeSchema.model_validate(payload)
    except ValidationError as exc:
        raise ValueError(f"Schema validation failed for '{schema_path}': {exc}") from exc
