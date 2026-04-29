"""Statistical distribution generators."""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
import polars as pl
from scipy import stats

from chaoslake.base import BaseColumnGenerator

_DIST_RE = re.compile(r"^(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?:\((?P<args>.*)\))?$")


@dataclass(frozen=True)
class ParsedDistribution:
    """Normalized distribution specification."""

    scipy_name: str
    args: tuple[float, ...]


def parse_distribution_spec(distribution: str) -> ParsedDistribution:
    """Parse a simple scipy.stats distribution expression."""

    match = _DIST_RE.match(distribution.strip())
    if not match:
        raise ValueError(f"Unsupported distribution '{distribution}'")

    name = match.group("name").lower()
    raw_args = match.group("args")
    args = tuple(float(part.strip()) for part in raw_args.split(",")) if raw_args else ()
    aliases = {
        "lognormal": "lognorm",
        "normal": "norm",
    }
    scipy_name = aliases.get(name, name)
    if not hasattr(stats, scipy_name) and scipy_name not in _NUMPY_DISPATCH:
        raise ValueError(f"Unknown scipy distribution '{name}'")
    return ParsedDistribution(scipy_name=scipy_name, args=args)


# P7: numpy-native dispatch for common distributions — much faster than scipy.rvs
_NUMPY_DISPATCH: dict = {
    "norm": lambda rng, size, args: rng.normal(
        args[0] if len(args) > 0 else 0.0,
        args[1] if len(args) > 1 else 1.0,
        size=size,
    ),
    # scipy lognorm(s) → numpy lognormal(mean=0, sigma=s)
    "lognorm": lambda rng, size, args: rng.lognormal(
        0.0, args[0] if args else 0.75, size=size
    ),
    "uniform": lambda rng, size, args: rng.uniform(
        args[0] if len(args) > 0 else 0.0,
        args[1] if len(args) > 1 else 1.0,
        size=size,
    ),
    "expon": lambda rng, size, args: rng.exponential(
        args[0] if args else 1.0, size=size
    ),
    "poisson": lambda rng, size, args: rng.poisson(
        args[0] if args else 1.0, size=size
    ).astype(float),
}


def draw_distribution_samples(
    distribution: str,
    row_count: int,
    rng: np.random.Generator,
) -> np.ndarray:
    """Draw samples from a distribution expression.

    Uses numpy-native generators for common distributions (norm, lognorm,
    uniform, expon, poisson) and falls back to scipy for exotic ones.
    """
    parsed = parse_distribution_spec(distribution)

    native = _NUMPY_DISPATCH.get(parsed.scipy_name)
    if native is not None:
        return np.asarray(native(rng, row_count, parsed.args), dtype=float)

    # Fallback: scipy (slower but supports any distribution)
    dist = getattr(stats, parsed.scipy_name)
    if parsed.scipy_name == "lognorm" and not parsed.args:
        args = (0.75,)
    elif parsed.scipy_name == "beta" and not parsed.args:
        args = (2.0, 5.0)
    else:
        args = parsed.args

    return np.asarray(dist.rvs(*args, size=row_count, random_state=rng), dtype=float)


class StatDistributionGenerator(BaseColumnGenerator):
    """Generate numeric samples from a scipy distribution."""

    def generate(self, row_count: int) -> pl.Series:
        if not self.column.distribution:
            raise ValueError(f"Column '{self.column.name}' is missing a distribution")

        values = draw_distribution_samples(self.column.distribution, row_count, self.rng)
        if self.column.range is not None:
            lower, upper = self.column.range
            values = np.clip(values, float(lower), float(upper))
        return pl.Series(self.column.name, values)
