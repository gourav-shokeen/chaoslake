"""Foreign key sampling."""

from __future__ import annotations

import numpy as np
import polars as pl

from chaoslake.base import BaseColumnGenerator


class ForeignKeyGenerator(BaseColumnGenerator):
    """Generate foreign key values from an existing parent primary key series."""

    def __init__(
        self,
        parent_series: pl.Series,
        *args,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.parent_series = parent_series

    def generate(self, row_count: int) -> pl.Series:
        parent_values = self.parent_series.to_numpy()
        if len(parent_values) == 0:
            raise ValueError(f"Foreign key column '{self.column.name}' has no parent values to sample")

        if self.column.unique:
            if row_count > len(parent_values):
                raise ValueError(
                    f"Column '{self.column.name}' requested unique foreign keys but parent only has "
                    f"{len(parent_values)} rows"
                )
            indices = self.rng.choice(len(parent_values), size=row_count, replace=False)
        else:
            indices = self.rng.integers(0, len(parent_values), size=row_count)

        values = parent_values[indices]
        return pl.Series(self.column.name, values)
