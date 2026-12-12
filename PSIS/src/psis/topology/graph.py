"""Explicit physical and currently permitted NetworkX projections."""

from dataclasses import dataclass
from typing import Literal

import networkx as nx

from .devices import DeviceSnapshot
from .model import Draft, Edge, Issue, Release, TopologyError, error
from .validation import validate_model

View = Literal["physical", "permitted"]
Direction = Literal["in", "out"]


@dataclass(frozen=True)
class Neighbors:
    node_ids: tuple[str, ...]
    edges: tuple[Edge, ...]


@dataclass(frozen=True)
class GraphProjection:
    view: View
    graph: nx.MultiDiGraph
    exclusions: dict[str, str]
    issues: tuple[Issue, ...]
    _edges: dict[str, Edge]
    _node_ids: frozenset[str]

    def edge(self, edge_id: str) -> Edge:
        return self._edges[edge_id].model_copy(deep=True)

    def adjacent(self, node_id: str, direction: Direction) -> Neighbors:
        if node_id not in self._node_ids:
            raise KeyError(node_id)
        if direction not in ("in", "out"):
            raise ValueError(f"Unknown direction {direction!r}")
        if node_id not in self.graph:
            return Neighbors((), ())
        if direction == "in":
            neighbors = self.graph.predecessors(node_id)
            edges = self.graph.in_edges(node_id, keys=True)
        else:
            neighbors = self.graph.successors(node_id)
            edges = self.graph.out_edges(node_id, keys=True)
        return Neighbors(tuple(sorted(neighbors)),
                         tuple(self.edge(eid) for eid in sorted(eid for _, _, eid in edges)))


def build_graph(document: Draft | Release | bytes | dict, view: View, *,
                snapshot: DeviceSnapshot | None = None) -> GraphProjection:
    if view not in ("physical", "permitted"):
        raise ValueError(f"Unknown graph view {view!r}")
    result = validate_model(document, snapshot)
    model = result.model
    if model is None or result.resolution is None:
        raise TopologyError(result.issues)
    if isinstance(model, Release) and not result.can_publish:
        if result.issues:
            raise TopologyError(result.issues)
        raise error("RELEASE_INCONSISTENT", "", "Release cannot be replayed",
                    "Use an intact published release")

    graph = nx.MultiDiGraph(model_id=model.model_id, revision=model.revision,
                            context=model.scope.context, as_of=model.scope.as_of, view=view,
                            purpose=model.scope.purpose)
    nodes = None if view == "physical" else set(result.permitted_node_ids)
    edges = None if view == "physical" else set(result.permitted_edge_ids)
    lookup = {}
    for node in model.nodes:
        if nodes is None or node.node_id in nodes:
            graph.add_node(node.node_id, **node.model_dump())
    for edge in model.edges:
        if edges is None or edge.edge_id in edges:
            graph.add_edge(edge.from_id, edge.to_id, key=edge.edge_id, **edge.model_dump())
            lookup[edge.edge_id] = edge
    return GraphProjection(view, nx.freeze(graph),
                           dict(result.edge_exclusions or {}) if view == "permitted" else {},
                           tuple(result.issues), lookup, frozenset(node.node_id for node in model.nodes))
