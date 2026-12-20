"""I2: policy-driven relationship multiplicity, independent of row declarations."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .findings_v2 import AuditFindingV2, FindingStatus


# Cardinality names describe left-to-right multiplicity.
# Each maximum counts DISTINCT resolved opposite endpoints.
_LIMITS = {
    "one_to_one": (1, 1),
    "one_to_many": (None, 1),
    "many_to_one": (1, None),
    "many_to_many": (None, None),
}


@dataclass(frozen=True)
class Endpoint:
    table: str
    key: str
    edge_field: str
    minimum: int


@dataclass(frozen=True)
class JoinRule:
    name: str
    edge_table: str
    edge_id_fields: tuple[str, ...]
    left: Endpoint
    right: Endpoint
    cardinality: str
    edge_where: tuple[tuple[str, str], ...] = ()
    declaration_field: str | None = None


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def parse_join_policy(config: dict) -> tuple[JoinRule, ...]:
    """Fail on malformed policy; never silently relax a configured rule."""
    if not isinstance(config, dict) or config.get("policy_version") != "1.0":
        raise ValueError("Unsupported I2 join policy version")
    raw_rules = config.get("relationships")
    if not isinstance(raw_rules, list) or not raw_rules:
        raise ValueError("I2 policy must declare at least one relationship")

    def endpoint(raw, maximum):
        if not isinstance(raw, dict) or set(raw) != {
            "table", "key", "edge_field", "minimum"
        }:
            raise ValueError("Invalid I2 endpoint specification")
        if not all(_nonempty(raw[k]) for k in ("table", "key", "edge_field")):
            raise ValueError("Endpoint table and keys must be nonempty strings")
        minimum = raw["minimum"]
        if type(minimum) is not int or minimum < 0:
            raise ValueError("Endpoint minimum must be a nonnegative integer")
        if maximum is not None and minimum > maximum:
            raise ValueError("Endpoint minimum exceeds maximum")
        return Endpoint(**raw)

    names = set()
    rules = []
    required = {"name", "edge_table", "edge_id_fields", "left", "right", "cardinality"}
    for raw in raw_rules:
        if (
            not isinstance(raw, dict)
            or not required.issubset(raw)
            or set(raw) - required - {"edge_where", "declaration_field"}
        ):
            raise ValueError("Invalid I2 relationship specification")
        name, edge_table = raw["name"], raw["edge_table"]
        if not _nonempty(name) or name in names or not _nonempty(edge_table):
            raise ValueError("I2 rules require unique names and edge table names")
        names.add(name)
        cardinality = raw["cardinality"]
        if not isinstance(cardinality, str) or cardinality not in _LIMITS:
            raise ValueError(f"Unknown I2 cardinality: {cardinality!r}")
        ids = raw["edge_id_fields"]
        if (
            not isinstance(ids, list) or not ids
            or not all(_nonempty(i) for i in ids)
            or len(set(ids)) != len(ids)
        ):
            raise ValueError("Invalid I2 edge identifier fields")
        where = raw.get("edge_where", {})
        if not isinstance(where, dict) or not all(
            _nonempty(k) and isinstance(v, str) for k, v in where.items()
        ):
            raise ValueError("Invalid I2 edge filter")
        declaration = raw.get("declaration_field")
        if declaration is not None and not _nonempty(declaration):
            raise ValueError("Invalid I2 cardinality declaration field")
        left_max, right_max = _LIMITS[cardinality]
        rules.append(JoinRule(
            name, edge_table, tuple(ids),
            endpoint(raw["left"], left_max),
            endpoint(raw["right"], right_max),
            cardinality, tuple(sorted(where.items())), declaration,
        ))
    return tuple(rules)


def load_join_policy(path: Path) -> tuple[tuple[JoinRule, ...], str]:
    payload = path.read_bytes()
    return parse_join_policy(json.loads(payload)), hashlib.sha256(payload).hexdigest()


def audit_cardinality_v2(tables: dict[str, list[dict]],
                         rules: tuple[JoinRule, ...]) -> list[AuditFindingV2]:
    """Audit declared relationship graphs without repairing or joining ambiguous rows.

    Row indices are zero-based within the reported table. Duplicate edges are
    violations, but count only once towards endpoint degree. Missing/ambiguous
    references are reported separately; if they could affect a minimum check,
    that minimum remains unverifiable instead of assuming a missing relationship.
    """
    findings = []
    indices = {}

    def get_rows(table, fields):
        if table not in tables:
            raise ValueError(f"I2 policy references missing manifest: {table}")
        rows = tables[table]
        # Header-only tables are validated by the manifest loader/schema.
        if any(any(field not in row for field in fields) for row in rows):
            raise ValueError(f"I2 policy references absent column(s) in {table}: {fields}")
        return rows

    def index(ep):
        cache_key = (ep.table, ep.key)
        if cache_key not in indices:
            groups = defaultdict(list)
            for i, row in enumerate(get_rows(ep.table, (ep.key,))):
                value = row[ep.key]
                if _nonempty(value):
                    groups[value].append(i)
            indices[cache_key] = groups
        return indices[cache_key]

    for rule in rules:
        def emit(code, table, ids, rows, message, evidence, *,
                 status=FindingStatus.CONFIRMED_VIOLATION):
            findings.append(AuditFindingV2(
                invariant="I2", rule_id=f"I2.{code}", status=status,
                table=table, record_ids=tuple(ids), row_indices=tuple(rows),
                message=message,
                evidence={"relationship": rule.name,
                          "cardinality": rule.cardinality, **evidence},
            ))

        def edge_id(row):
            values = [row[field] for field in rule.edge_id_fields]
            return values[0] if len(values) == 1 else json.dumps(
                values, ensure_ascii=False, separators=(",", ":")
            )

        li, ri = index(rule.left), index(rule.right)
        edge_fields = set(rule.edge_id_fields) | {
            rule.left.edge_field, rule.right.edge_field
        } | {k for k, _ in rule.edge_where}
        if rule.declaration_field:
            edge_fields.add(rule.declaration_field)
        rows = get_rows(rule.edge_table, sorted(edge_fields))

        declared = defaultdict(list)
        valid = defaultdict(list)
        blocked = (set(), set())
        for i, row in enumerate(rows):
            if any(row[field] != value for field, value in rule.edge_where):
                continue
            rid = edge_id(row)
            a, b = row[rule.left.edge_field], row[rule.right.edge_field]
            if rule.declaration_field and row[rule.declaration_field] != rule.cardinality:
                emit("cardinality_policy_conflict", rule.edge_table, [rid], [i],
                     "Manifest cardinality declaration disagrees with external policy",
                     {"declared": row[rule.declaration_field]})
            if _nonempty(a) and _nonempty(b):
                declared[(a, b)].append((i, rid))
            endpoints = ((rule.left, li, a), (rule.right, ri, b))
            resolved = []
            for side, (ep, ix, value) in zip(("left", "right"), endpoints):
                hits = ix.get(value, []) if _nonempty(value) else []
                resolved.append(len(hits) == 1)
                if len(hits) != 1:
                    ambiguous = len(hits) > 1
                    emit("ambiguous_endpoint" if ambiguous else "missing_endpoint",
                         rule.edge_table, [rid], [i],
                         "Relationship endpoint is ambiguous" if ambiguous
                         else "Relationship endpoint is missing or does not exist",
                         {"side": side, "endpoint_table": ep.table,
                          "endpoint_key": ep.key, "endpoint_value": value,
                          "matching_rows": hits},
                         status=FindingStatus.UNVERIFIABLE if ambiguous
                         else FindingStatus.CONFIRMED_VIOLATION)
            if all(resolved):
                valid[(a, b)].append((i, rid))
            else:
                if resolved[0]:
                    blocked[0].add(a)
                if resolved[1]:
                    blocked[1].add(b)

        for (a, b), members in declared.items():
            if len(members) > 1:
                emit("duplicate_relationship", rule.edge_table,
                     [v[1] for v in members], [v[0] for v in members],
                     "Same endpoint pair occurs multiple times",
                     {"left": a, "right": b, "row_count": len(members)})

        # Build degree indices only from uniquely resolvable endpoint pairs.
        adjacency = (defaultdict(dict), defaultdict(dict))
        for (a, b), members in valid.items():
            adjacency[0][a][b] = members
            adjacency[1][b][a] = members

        for position, (side, ep, ix, maximum) in enumerate(zip(
            ("left", "right"), (rule.left, rule.right),
            (li, ri), _LIMITS[rule.cardinality],
        )):
            for value, endpoint_rows in ix.items():
                if len(endpoint_rows) != 1:
                    # Ambiguous rows cannot safely establish a unit of degree.
                    # I1/structural validation detect duplicate endpoint keys.
                    continue
                neighbors = adjacency[position].get(value, {})
                degree = len(neighbors)
                common = {"side": side, "endpoint": value,
                          "endpoint_table": ep.table,
                          "distinct_resolved_neighbors": degree,
                          "neighbor_ids": sorted(neighbors)}
                if maximum is not None and degree > maximum:
                    members = sorted(
                        member for group in neighbors.values() for member in group
                    )
                    emit("maximum_cardinality", rule.edge_table,
                         [m[1] for m in members], [m[0] for m in members],
                         "Distinct relationship degree exceeds configured maximum",
                         {**common, "maximum": maximum})
                if degree < ep.minimum:
                    uncertain = value in blocked[position]
                    emit("minimum_cardinality_unverifiable" if uncertain
                         else "minimum_cardinality", ep.table, [value], endpoint_rows,
                         "Unresolved references prevent minimum degree verification"
                         if uncertain else "Relationship degree is below required minimum",
                         {**common, "minimum": ep.minimum},
                         status=FindingStatus.UNVERIFIABLE if uncertain
                         else FindingStatus.CONFIRMED_VIOLATION)
    return findings
