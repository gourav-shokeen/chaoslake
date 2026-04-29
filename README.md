# chaoslake

> **Generate synthetic relational datasets from a YAML schema — in seconds.**

`chaoslake` preserves foreign-key integrity across tables, supports statistical distributions, and can deliberately inject controlled data-quality issues (nulls, duplicates, concept drift, mixed date formats) — making it ideal for testing data pipelines, ML models, and analytics dashboards.

[![PyPI](https://img.shields.io/pypi/v/chaoslake)](https://pypi.org/project/chaoslake/)
[![Python](https://img.shields.io/pypi/pyversions/chaoslake)](https://pypi.org/project/chaoslake/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

---

## Table of Contents

- [Installation](#installation)
- [Quick Start](#quick-start)
- [CLI Reference](#cli-reference)
- [Schema Reference](#schema-reference)
  - [Column Types](#column-types)
  - [Distributions](#distributions)
  - [Chaos / Dirty Data](#chaos--dirty-data)
- [Python API](#python-api)
- [Reproducible Output](#reproducible-output)
- [Performance](#performance)
- [Contributing](#contributing)
- [License](#license)

---

## Installation

```bash
pip install chaoslake
```

For the optional **DuckDB backend** (large datasets) and **database introspection**:

```bash
pip install "chaoslake[dev]"
```

---

## Quick Start

### 1. Try it instantly — no schema needed

```bash
chaoslake quick
```

Generates a `demo_output/` folder with a `users` table and a FK-linked `transactions` table right away.

---

### 2. Create a schema interactively

```bash
chaoslake init
```

Launches an interactive questionnaire — enter your table name, row count, columns, and optional chaos settings. Writes `chaoslake.yaml` in the current directory.

**Example session:**
```
✨ Generate a custom schema interactively? [y/n]: y
Table name (main_table): students
Number of rows (1000): 1000
  ✔ Auto-adding an 'id' primary key column.
──────────────────── New column ────────────────────
  Column name: student
  Column type (integer / float / string / name / email / datetime): name
  Add another column? [y/n]: y
──────────────────── New column ────────────────────
  Column name: marks
  Column type: integer
  Must values be unique? [y/n] (n): n
  Range (min,max — e.g. 0,100) (0,100): 0,100
  Add another column? [y/n]: n
✔  Created chaoslake.yaml
```

---

### 3. Validate your schema (optional)

```bash
chaoslake check chaoslake.yaml
```

---

### 4. Generate the dataset

```bash
chaoslake generate
```

Or with full options:

```bash
chaoslake generate \
  --schema chaoslake.yaml \
  --output ./output \
  --format csv \
  --seed 42 \
  --engine auto
```

---

## CLI Reference

```bash
chaoslake --help
```

| Command | Description |
|---------|-------------|
| `chaoslake init` | Interactively create `chaoslake.yaml` |
| `chaoslake generate` | Generate tables from a schema file |
| `chaoslake check <file>` | Validate a schema without generating data |
| `chaoslake quick` | One-command demo — no schema file needed |
| `chaoslake introspect --db <url>` | Reflect a live database into a chaoslake schema |
| `chaoslake bench` | Benchmark Polars vs DuckDB generation engines |

### `chaoslake generate` options

| Flag | Default | Description |
|------|---------|-------------|
| `--schema` | `chaoslake.yaml` | Path to your YAML schema |
| `--output` | `./output` | Directory to write generated files |
| `--format` | `csv` | Output format: `csv` or `parquet` |
| `--seed` | _(none)_ | Integer seed for fully reproducible output |
| `--engine` | `auto` | `polars`, `duckdb`, or `auto` (DuckDB kicks in above 500k rows) |
| `--verbose` | `false` | Show per-column progress logs |

### `chaoslake introspect` options

Reflect a real database schema into a chaoslake YAML file (requires `chaoslake[dev]`):

```bash
# SQLite
chaoslake introspect --db sqlite:///mydb.db

# PostgreSQL (only specific tables)
chaoslake introspect --db postgresql://user:pass@localhost/mydb --tables customers,orders
```

---

## Schema Reference

A schema is a YAML file with one or more `tables`. Each table has a `rows` count and a list of `columns`.

```yaml
tables:
  - name: customers
    rows: 1000
    columns:
      - name: id
        type: integer
        primary_key: true      # required — exactly one per table (auto-added by `init`)

      - name: full_name
        type: name             # realistic person names

      - name: email
        type: email
        unique: true           # no duplicate emails

      - name: signup_date
        type: datetime
        range: [2020-01-01, 2024-12-31]

  - name: orders
    rows: 5000
    columns:
      - name: id
        type: integer
        primary_key: true

      - name: customer_id
        type: foreign_key
        references: customers.id   # always table.column

      - name: amount
        type: float
        range: [5, 5000]
        distribution: lognormal    # realistic right-skewed prices

      - name: order_date
        type: datetime
        range: [2021-01-01, 2024-12-31]

    chaos:
      null_probability: 0.03
      duplicate_probability: 0.01
```

### Column Types

| Type | Description | Supports `range` | Supports `distribution` |
|------|-------------|:-:|:-:|
| `integer` | Random integers. `primary_key: true` → sequential 1, 2, 3… | ✅ | ✅ |
| `float` | Random floats. Default range `[0.0, 1.0]` | ✅ | ✅ |
| `string` | Random 12-char alphanumeric strings | ❌ | ❌ |
| `name` | Full person names from a pre-baked name pool | ❌ | ❌ |
| `email` | `firstname.lastname@domain.tld` | ❌ | ❌ |
| `datetime` | Timestamps. Default range `2020-01-01 → 2024-12-31` | ✅ | ❌ |
| `foreign_key` | Samples from a parent table's PK. Requires `references: table.column` | ❌ | ❌ |

**Column properties:**

| Property | Type | Description |
|----------|------|-------------|
| `name` | string | Column name (letters, digits, underscores) |
| `type` | string | One of the 7 types above |
| `primary_key` | bool | Sequential ID column — exactly one per table |
| `unique` | bool | Enforce no duplicate values |
| `range` | [min, max] | Value bounds for integer / float / datetime columns |
| `distribution` | string | Statistical shape (see below) |
| `references` | string | `table.column` — required for `foreign_key` type |

### Distributions

Apply `distribution:` to any `integer` or `float` column for realistic data shapes:

| Value | Shape | Best for |
|-------|-------|----------|
| `lognormal` | Right-skewed | Prices, revenue, file sizes |
| `normal` | Bell curve | Test scores, measurements |
| `uniform` | Flat | Random codes, IDs |
| `expon` | Exponential decay | Time between events |
| `poisson` | Integer counts | Event counts per interval |
| Any `scipy.stats` name | Scipy fallback | `beta`, `gamma`, `pareto`, etc. |

```yaml
- name: revenue
  type: float
  range: [10, 100000]
  distribution: lognormal
```

### Chaos / Dirty Data

Add a `chaos:` block to any table to inject deliberate data quality issues:

```yaml
chaos:
  null_probability: 0.02          # 2% of values randomly set to null
  duplicate_probability: 0.01     # 1% of rows duplicated and appended
  drift:                          # concept drift — noise added after row N
    field: amount
    distribution: normal
    start_after_row: 4000
  format_inconsistency:           # randomly corrupt date formats
    fields: [order_date]
    style: mixed_us_dates         # mixes YYYY-MM-DD and MM/DD/YY
```

Chaos is applied **after** clean generation in this order:
`nulls` → `duplicates` → `drift` → `format inconsistency`

---

## Python API

Use chaoslake programmatically without any YAML file:

```python
from chaoslake.schema import ChaoslakeSchema
from chaoslake.generator import generate_dataset

schema = ChaoslakeSchema.model_validate({
    "tables": [{
        "name": "students",
        "rows": 500,
        "columns": [
            {"name": "id",      "type": "integer", "primary_key": True},
            {"name": "student", "type": "name"},
            {"name": "marks",   "type": "integer", "range": [0, 100]},
        ]
    }]
})

# Returns a dict of { table_name: polars.DataFrame }
tables = generate_dataset(schema, output_dir="./output", format="csv", seed=42)
df = tables["students"]
print(df.head(5))
```

Or load from a YAML file directly:

```python
from chaoslake.schema import load_schema
from chaoslake.generator import generate_dataset

schema = load_schema("chaoslake.yaml")
tables = generate_dataset(schema, output_dir="./output", format="parquet")
```

---

## Reproducible Output

Pass `--seed` to get bit-identical datasets every time:

```bash
chaoslake generate --seed 42
```

This seeds Python's `random`, NumPy's global RNG, and Faker — every column in every table will produce the same values on every run.

---

## Performance

Benchmarked on Apple M-series (1.1M rows across 2 tables):

| Engine | Rows / sec |
|--------|-----------|
| Polars (default < 500k rows) | ~6,000,000 |
| DuckDB (auto > 500k rows) | ~4,000,000 |

Run the built-in benchmark:

```bash
chaoslake bench
```

---

## Contributing

```bash
# Clone and set up
git clone https://github.com/gourav-shokeen/chaoslake.git
cd chaoslake
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# Run tests
pytest tests/
```

Please open an issue before submitting large PRs.

---

## License

MIT © [Gourav Shokeen](https://github.com/gourav-shokeen)
