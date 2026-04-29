"""Utility helpers."""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Iterable

from chaoslake.schema import TableSpec


def parse_reference(reference: str) -> tuple[str, str]:
    """Parse a table.column reference."""

    if "." not in reference:
        raise ValueError(f"Invalid foreign key reference '{reference}'. Expected table.column")
    table_name, column_name = reference.split(".", maxsplit=1)
    if not table_name or not column_name:
        raise ValueError(f"Invalid foreign key reference '{reference}'. Expected table.column")
    return table_name, column_name


def resolve_generation_order(tables: Iterable[TableSpec]) -> list[TableSpec]:
    """Topologically sort tables so referenced parents are generated before children."""

    table_list = list(tables)
    table_map = {table.name: table for table in table_list}
    indegree = {table.name: 0 for table in table_list}
    graph: dict[str, set[str]] = defaultdict(set)

    for table in table_list:
        for column in table.columns:
            if column.type != "foreign_key" or not column.references:
                continue
            parent_table, _ = parse_reference(column.references)
            if parent_table not in table_map:
                raise ValueError(
                    f"Table '{table.name}' references unknown table '{parent_table}'"
                )
            if table.name not in graph[parent_table]:
                graph[parent_table].add(table.name)
                indegree[table.name] += 1

    queue = deque(sorted(name for name, degree in indegree.items() if degree == 0))
    ordered_names: list[str] = []

    while queue:
        current = queue.popleft()
        ordered_names.append(current)
        for child in sorted(graph.get(current, set())):
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)

    if len(ordered_names) != len(table_list):
        unresolved = sorted(name for name, degree in indegree.items() if degree > 0)
        raise ValueError(f"Cycle detected in table dependencies: {', '.join(unresolved)}")

    return [table_map[name] for name in ordered_names]
