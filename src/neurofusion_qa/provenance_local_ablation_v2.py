"""Experimental one-hop variants of frozen I4/I5, with all other checks retained.

This module is only used by the A2 experiment, never by the main audit CLI.
"""
from __future__ import annotations

import hashlib
import inspect

from . import lineage_v2, split_v2

SOURCE_HASHES = {
    "audit_lineage_v2": "4764ea7b915e9d56821034fc5adcc1ef52d19c517d83f8b59acf2284a1991b30",
    "audit_split_v2": "bc93dfb3f8d52082734d22ca37dfb2f01c9f8d00e7390f6bb475a4e0732c4d21",
}
I4_LOCAL = '''    # A2: propagate only an immediate parent's original direct outcome.
    # Snapshot bad states before adding any upstream reasons.
    bad = {node for node in graph if (
        deriv_state[di[node][0]].violations or deriv_state[di[node][0]].unresolved
    )}
    for child, parents in graph.items():
        state = deriv_state[di[child][0]]
        if any(parent in bad for parent in parents):
            state.unresolved.add("upstream_derivative_lineage_unverified")
        if any(graph[parent] for parent in parents):
            state.unresolved.add("upstream_derivative_traversal_not_performed")

'''
I5_LOCAL = '''    def closure(did):
        # A2: explicit derivative and direct declared parent identities only.
        # No recursion into an immediate derivative parent's source/ancestors.
        if did not in closure_cache:
            reached = {did, *graph[did]}
            roots = set(raw_parents[did])
            reasons = set(unresolved_parents[did])
            if reached & cycles:
                reasons.add("derivative_lineage_cycle")
            if graph[did]:
                reasons.add("upstream_derivative_traversal_not_performed")
            closure_cache[did] = (frozenset(reached), frozenset(roots), frozenset(reasons))
        return closure_cache[did]

'''


def source_sha(source):
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def variant(module, name, start_marker, end_marker, replacement):
    original = inspect.getsource(getattr(module, name)).replace("\r\n", "\n")
    if source_sha(original) != SOURCE_HASHES[name]:
        raise ValueError(f"{name} differs from the pinned frozen function; do not run A2")
    if original.count(start_marker) != 1 or original.count(end_marker) != 1:
        raise ValueError("A2 transformation boundaries are ambiguous")
    begin, end = original.index(start_marker), original.index(end_marker)
    if begin >= end:
        raise ValueError("Invalid A2 transformation boundaries")
    transformed = original[:begin] + replacement + original[end:]
    # Execute only the pinned repository function plus the constant intervention
    # above, in its own namespace. No dataset or truth is interpreted as code.
    namespace = dict(vars(module))
    exec(compile(transformed, f"<A2 one-hop {name}>", "exec"), namespace)
    return namespace[name], transformed


def build_variants():
    i4, src4 = variant(lineage_v2, "audit_lineage_v2",
                        "    # A structurally valid child alone cannot establish a verified upstream chain.\n",
                        "    for i, (row, out) in enumerate(zip(acquisitions, source_state)):\n", I4_LOCAL)
    i5, src5 = variant(split_v2, "audit_split_v2",
                        "    def closure(did):\n",
                        "    # Compute source asset references once, avoiding rewalking files each fold.\n", I5_LOCAL)
    return i4, i5, {"I4": src4, "I5": src5}
