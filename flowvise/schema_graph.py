"""
Schema introspection and join graph utility for Flowvise.
"""
from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass
from typing import Any

try:
    from business_definitions import SAFE_TABLES
except ImportError:
    SAFE_TABLES = {}


@dataclass(frozen=True)
class ForeignKey:
    table_schema: str
    table_name: str
    column_name: str
    referenced_schema: str
    referenced_table: str
    referenced_column: str
    constraint_name: str
    manual_hint: bool = False

    def source_table(self) -> str:
        return f"{self.table_schema}.{self.table_name}".lower()

    def target_table(self) -> str:
        return f"{self.referenced_schema}.{self.referenced_table}".lower()

    def description(self) -> str:
        prefix = "(hint) " if self.manual_hint else ""
        return (
            f"{prefix}{self.source_table()}.{self.column_name} -> "
            f"{self.target_table()}.{self.referenced_column}"
        )


class SchemaGraph:
    def __init__(self, foreign_keys: list[ForeignKey] | None = None, known_tables: set[str] | None = None):
        self.foreign_keys = foreign_keys or []
        self.known_tables = {self._normalize_table(t) for t in (known_tables or set())}
        self.adjacency: dict[str, list[ForeignKey]] = {}
        for fk in self.foreign_keys:
            self._add_edge(fk)

    @staticmethod
    def _normalize_table(table_name: str) -> str:
        return table_name.lower().strip().strip('"')

    def _add_edge(self, fk: ForeignKey) -> None:
        src = self._normalize_table(fk.source_table())
        dst = self._normalize_table(fk.target_table())
        self.adjacency.setdefault(src, []).append(fk)
        self.adjacency.setdefault(dst, []).append(fk)
        self.known_tables.update({src, dst})
        if fk not in self.foreign_keys:
            self.foreign_keys.append(fk)

    @classmethod
    def from_postgres(cls, vn: Any) -> "SchemaGraph":
        columns = vn.run_sql(
            """
            SELECT table_schema, table_name, column_name
            FROM information_schema.columns
            WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
              AND table_schema NOT LIKE 'pg_toast%%'
            ORDER BY table_schema, table_name, ordinal_position
            """
        )
        known_tables = set()
        if columns is not None:
            for _, row in columns.iterrows():
                known_tables.add(cls._normalize_table(f"{row['table_schema']}.{row['table_name']}"))

        fk_df = vn.run_sql(
            """
            SELECT
              tc.constraint_name,
              tc.table_schema,
              tc.table_name,
              kcu.column_name,
              ccu.table_schema AS foreign_table_schema,
              ccu.table_name AS foreign_table_name,
              ccu.column_name AS foreign_column_name
            FROM information_schema.table_constraints AS tc
            JOIN information_schema.key_column_usage AS kcu
              ON tc.constraint_name = kcu.constraint_name
             AND tc.table_schema = kcu.table_schema
            JOIN information_schema.constraint_column_usage AS ccu
              ON ccu.constraint_name = tc.constraint_name
             AND ccu.table_schema = tc.table_schema
            WHERE tc.constraint_type = 'FOREIGN KEY'
              AND tc.table_schema NOT IN ('pg_catalog', 'information_schema')
              AND tc.table_schema NOT LIKE 'pg_toast%%'
            ORDER BY tc.table_schema, tc.table_name, tc.constraint_name
            """
        )
        foreign_keys: list[ForeignKey] = []
        if fk_df is not None:
            for _, row in fk_df.iterrows():
                foreign_keys.append(
                    ForeignKey(
                        table_schema=str(row["table_schema"]),
                        table_name=str(row["table_name"]),
                        column_name=str(row["column_name"]),
                        referenced_schema=str(row["foreign_table_schema"]),
                        referenced_table=str(row["foreign_table_name"]),
                        referenced_column=str(row["foreign_column_name"]),
                        constraint_name=str(row["constraint_name"]),
                    )
                )
        graph = cls(foreign_keys=foreign_keys, known_tables=known_tables)
        graph._add_manual_join_hints()
        return graph

    def _add_manual_join_hints(self) -> None:
        hints = [
            ("deals", "company", "companies", "id"),
            ("invoices", "company", "companies", "id"),
            ("sales", "company", "companies", "id"),
            ("contacts", "company", "companies", "id"),
            ("createtasks", "company", "companies", "id"),
            ("deals", "owner", "users", "id"),
            ("invoices", "invoiceOwner", "users", "id"),
            ("sales", "salesOwner", "users", "id"),
            ("companies", "companyOwner", "users", "id"),
            ("outreaches", "assignedTo", "users", "id"),
            ("companies", "region", "regions", "id"),
            ("technologies", "category", "categories", "id"),
            ("companynotes", "company", "companies", "id"),
            ("commonnotes", "companyId", "companies", "id"),
        ]
        for source_table, source_col, target_table, target_col in hints:
            src = f"public.{source_table}"
            tgt = f"public.{target_table}"
            if self._normalize_table(src) in self.known_tables and self._normalize_table(tgt) in self.known_tables:
                hint_fk = ForeignKey(
                    table_schema="public",
                    table_name=source_table,
                    column_name=source_col,
                    referenced_schema="public",
                    referenced_table=target_table,
                    referenced_column=target_col,
                    constraint_name="manual_hint",
                    manual_hint=True,
                )
                if not any(
                    fk.source_table() == hint_fk.source_table()
                    and fk.target_table() == hint_fk.target_table()
                    and fk.column_name == hint_fk.column_name
                    and fk.referenced_column == hint_fk.referenced_column
                    for fk in self.foreign_keys
                ):
                    self._add_edge(hint_fk)

    def get_join_documentation(self) -> list[str]:
        docs = [
            f"Join path: {fk.description()}"
            for fk in sorted(self.foreign_keys, key=lambda x: (x.manual_hint, x.constraint_name, x.table_name, x.referenced_table))
        ]
        if not docs:
            docs.append("No foreign keys were discovered from PostgreSQL metadata.")
        return docs

    def find_join_path(self, start_table: str, target_table: str) -> list[ForeignKey] | None:
        start = self._normalize_table(start_table)
        target = self._normalize_table(target_table)
        if start == target:
            return []
        queue = deque([(start, [])])
        visited = {start}
        while queue:
            current, path = queue.popleft()
            if current == target:
                return path
            for fk in self.adjacency.get(current, []):
                neighbor = self._normalize_table(fk.target_table() if self._normalize_table(fk.source_table()) == current else fk.source_table())
                if neighbor in visited:
                    continue
                visited.add(neighbor)
                queue.append((neighbor, path + [fk]))
        return None

    def has_table(self, table_name: str) -> bool:
        return self._normalize_table(table_name) in self.known_tables

    def to_markdown(self) -> str:
        lines = ["=== SCHEMA JOIN GRAPH ==="]
        lines.extend(self.get_join_documentation())
        lines.append("Use these joins when the question references related entities such as companies, contacts, invoices, deals, departments, users, or categories.")
        return "\n".join(lines)

    def describe_tables(self) -> str:
        return "Known tables: " + ", ".join(sorted(self.known_tables))

    def table_for_term(self, term: str) -> str | None:
        normalized = term.lower().strip()
        if normalized in self.known_tables:
            return normalized
        return None
