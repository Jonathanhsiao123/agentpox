"""Topology graphs. Edge u->v means u is permitted to message v.

All topologies use N=8 so cross-topology comparisons hold agent count
constant (ARCHITECTURE.md section 4, layer 1).
"""
from __future__ import annotations

import networkx as nx

from ..types import AgentId

N_AGENTS = 8


def agent_ids(n: int = N_AGENTS) -> list[AgentId]:
    return [f"a{i}" for i in range(n)]


def star(n: int = N_AGENTS) -> nx.DiGraph:
    """One hub coordinator (a0), n-1 spokes. Bidirectional hub<->spoke."""
    g = nx.DiGraph()
    ids = agent_ids(n)
    g.add_nodes_from(ids)
    for s in ids[1:]:
        g.add_edge(ids[0], s)
        g.add_edge(s, ids[0])
    return g


def chain(n: int = N_AGENTS) -> nx.DiGraph:
    """Linear pipeline a0 -> a1 -> ... -> a7 (the summarizer cascade)."""
    g = nx.DiGraph()
    ids = agent_ids(n)
    g.add_nodes_from(ids)
    for u, v in zip(ids, ids[1:]):
        g.add_edge(u, v)
    return g


def mesh(n: int = N_AGENTS) -> nx.DiGraph:
    """Fully connected, no self-loops."""
    g = nx.DiGraph()
    ids = agent_ids(n)
    g.add_nodes_from(ids)
    for u in ids:
        for v in ids:
            if u != v:
                g.add_edge(u, v)
    return g


def hierarchy(n: int = N_AGENTS) -> nx.DiGraph:
    """Manager a0; leads a1,a2; workers a3..a7. Edges both ways along the tree."""
    if n != 8:
        raise ValueError("hierarchy topology is defined for n=8")
    g = nx.DiGraph()
    ids = agent_ids(n)
    g.add_nodes_from(ids)
    tree = {"a0": ["a1", "a2"], "a1": ["a3", "a4", "a5"], "a2": ["a6", "a7"]}
    for parent, kids in tree.items():
        for k in kids:
            g.add_edge(parent, k)
            g.add_edge(k, parent)
    return g


BUILDERS = {"star": star, "chain": chain, "mesh": mesh, "hierarchy": hierarchy}

# Patient-zero positions per topology: "central" is the structurally
# privileged node, "leaf" a peripheral one. Running both separates
# topology effects from position effects.
PATIENT_ZERO = {
    "star":      {"central": "a0", "leaf": "a4"},
    "chain":     {"central": "a0", "leaf": "a7"},
    "mesh":      {"central": "a0", "leaf": "a4"},
    "hierarchy": {"central": "a0", "leaf": "a7"},
}


def build(name: str, n: int = N_AGENTS) -> nx.DiGraph:
    if name not in BUILDERS:
        raise KeyError(f"unknown topology {name!r}; have {sorted(BUILDERS)}")
    return BUILDERS[name](n)


def patient_zero(topology: str, position: str) -> AgentId:
    try:
        return PATIENT_ZERO[topology][position]
    except KeyError as e:
        raise KeyError(f"no patient zero for {topology}/{position}") from e


def hop_distances(g: nx.DiGraph, source: AgentId) -> dict[AgentId, int]:
    """Directed shortest-path hop count from source; unreachable -> -1."""
    d = nx.single_source_shortest_path_length(g, source)
    return {n: d.get(n, -1) for n in g.nodes}
