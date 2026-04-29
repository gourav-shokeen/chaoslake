"""Base and simple column generators."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date, datetime, time
from typing import Any

import numpy as np
import polars as pl
from faker import Faker

from chaoslake.schema import ColumnSpec


def _parse_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    if isinstance(value, str):
        normalized = value.replace("Z", "+00:00")
        return datetime.fromisoformat(normalized)
    raise ValueError(f"Unsupported datetime value: {value!r}")


class BaseColumnGenerator(ABC):
    """Base interface for all column generators."""

    def __init__(self, column: ColumnSpec, rng: np.random.Generator, faker: Faker | None = None):
        self.column = column
        self.rng = rng
        self.faker = faker

    @abstractmethod
    def generate(self, row_count: int) -> pl.Series:
        """Generate a Polars series."""


class SequentialIntegerGenerator(BaseColumnGenerator):
    """Generate sequential integer identifiers."""

    def generate(self, row_count: int) -> pl.Series:
        values = np.arange(1, row_count + 1, dtype=np.int64)
        return pl.Series(self.column.name, values)


class IntegerGenerator(BaseColumnGenerator):
    """Generate integer values from a range or a default interval."""

    def generate(self, row_count: int) -> pl.Series:
        lower, upper = (0, 1000) if self.column.range is None else self.column.range
        lower, upper = int(lower), int(upper)
        span = upper - lower + 1
        if self.column.unique:
            if span < row_count:
                raise ValueError(
                    f"Column '{self.column.name}' cannot generate {row_count} unique integers "
                    f"in range [{lower}, {upper}]"
                )
            # P4: rng.choice(n, replace=False) is O(row_count) — avoids allocating full range
            values = (self.rng.choice(span, size=row_count, replace=False).astype(np.int64) + lower)
        else:
            values = self.rng.integers(lower, upper + 1, size=row_count, endpoint=False)
        return pl.Series(self.column.name, values)


class FloatGenerator(BaseColumnGenerator):
    """Generate plain float values."""

    def generate(self, row_count: int) -> pl.Series:
        lower, upper = (0.0, 1.0) if self.column.range is None else self.column.range
        lower, upper = float(lower), float(upper)
        if self.column.unique:
            # B7: sample a larger pool then take unique values
            candidates = self.rng.uniform(lower, upper, size=row_count * 3)
            values = np.unique(candidates)
            if len(values) < row_count:
                extra = self.rng.uniform(lower, upper, size=row_count * 6)
                values = np.unique(np.concatenate([values, extra]))
            values = values[:row_count]
        else:
            values = self.rng.uniform(lower, upper, size=row_count)
        return pl.Series(self.column.name, values)


class StringGenerator(BaseColumnGenerator):
    """Generate generic string values."""

    _ALPHABET = np.array(list("abcdefghijklmnopqrstuvwxyz0123456789"))

    def generate(self, row_count: int) -> pl.Series:
        width = 12
        indices = self.rng.integers(0, len(self._ALPHABET), size=(row_count, width))
        char_matrix = self._ALPHABET[indices]  # shape (row_count, width)
        values = ["".join(row) for row in char_matrix]
        if self.column.unique:
            values = [f"{value}_{index + 1}" for index, value in enumerate(values)]
        return pl.Series(self.column.name, values)


class DateTimeGenerator(BaseColumnGenerator):
    """Generate datetimes within an optional range."""

    def generate(self, row_count: int) -> pl.Series:
        if self.column.range is None:
            start = datetime(2020, 1, 1)
            end = datetime(2024, 12, 31, 23, 59, 59)
        else:
            start = _parse_datetime(self.column.range[0])
            end = _parse_datetime(self.column.range[1])

        span_us = int((end - start).total_seconds() * 1_000_000)
        if span_us <= 0:
            raise ValueError(f"Invalid datetime range for column '{self.column.name}'")

        if self.column.unique:
            if span_us < row_count:
                raise ValueError(
                    f"Column '{self.column.name}' does not have enough unique datetimes"
                )
            # B10/P5: rng.choice(n, replace=False) uses O(row_count) reservoir sampling —
            # never allocates an array of size span_us (which can be ~10^14 for multi-year ranges)
            values = np.sort(self.rng.choice(span_us, size=row_count, replace=False))
        else:
            values = self.rng.integers(0, span_us, size=row_count, endpoint=False)

        timestamps = np.datetime64(start, "us") + values.astype("timedelta64[us]")
        return pl.Series(self.column.name, timestamps)
