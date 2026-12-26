"""Explicit physical, compatible permitted and 2.0 per-purpose NetworkX projections."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import networkx as nx

from .devices import DeviceSnapshot
from .model import Draft, Edge, Issue, Release, TopologyError, error, parse_document
from .model_v2 import DraftV2, EdgeV2, IssueV2, PermitDecision, ReleaseV2, StorageExitStatus
from .validation import validate_model

View = Literal["physical", "permitted", "production", "storage", "transit"]
Direction = Literal["in", "out"]


@dataclass(frozen=True)
class Neighbors:
    node_ids: tuple[str, ...]
    edges: tuple[Edge | EdgeV2, ...]


@dataclass(frozen=True)
class GraphProjection:
    view: View
    graph: nx.MultiDiGraph
    exclusions: dict[str, str]
    issues: tuple[Issue | IssueV2, ...]
    _edges: dict[str, Edge | EdgeV2]
    _node_ids: frozenset[str]
    decisions: tuple[PermitDecision, ...] = ()
    storage_exits: tuple[StorageExitStatus, ...] = ()

    def edge(self, edge_id: str) -> Edge | EdgeV2:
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
        return Neighbors(
            tuple(sorted(neighbors)),
            tuple(self.edge(eid) for eid in sorted(eid for _, _, eid in edges)),
        )


def build_graph(
    document: Draft | Release | DraftV2 | ReleaseV2 | bytes | dict[str, Any],
    view: View,
    *,
    snapshot: DeviceSnapshot | None = None,
) -> GraphProjection:
    if view not in ("physical", "permitted", "production", "storage", "transit"):
        raise ValueError(f"Unknown graph view {view!r}")
    parsed = parse_document(document)
    if isinstance(parsed, (Draft, Release)):
        if view not in ("physical", "permitted"):
            raise ValueError(f"View {view!r} is only supported for 2.0 documents")
        result = validate_model(
            document,
            snapshot,
            operation="replay" if isinstance(parsed, Release) else "preview",
        )
        model = result.model
        if model is None or result.resolution is None:
            raise TopologyError(result.issues)
        if isinstance(model, Release) and not result.can_publish:
            if result.issues:
                raise TopologyError(result.issues)
            raise error("RELEASE_INCONSISTENT", "", "Release cannot be replayed",
                        "Use an intact published release")
        graph = nx.MultiDiGraph(
            model_id=model.model_id,
            revision=model.revision,
            context=model.scope.context,
            as_of=model.scope.as_of,
            view=view,
            purpose=model.scope.purpose,
        )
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
        return GraphProjection(
            view,
            nx.freeze(graph),
            dict(result.edge_exclusions or {}) if view == "permitted" else {},
            tuple(result.issues),
            lookup,
            frozenset(node.node_id for node in model.nodes),
        )

    # 2.0 document
    result = validate_model(
        document,
        snapshot,
        operation="replay" if isinstance(parsed, ReleaseV2) else "preview",
    )
    model_v2 = result.model
    if model_v2 is None or result.resolution is None:
        raise TopologyError(result.issues)
    if isinstance(model_v2, ReleaseV2) and not result.can_publish:
        if result.issues:
            raise TopologyError(result.issues)
        raise error("RELEASE_INCONSISTENT", "", "Release cannot be replayed",
                    "Use an intact published release")

    graph = nx.MultiDiGraph(
        schema_version="2.0",
        model_id=model_v2.model_id,
        revision=model_v2.revision,
        context=model_v2.scope.context,
        as_of=model_v2.scope.as_of,
        view=view,
        purpose=model_v2.scope.purpose,
    )
    if view == "physical":
        nodes_filter = None
        edges_filter = None
        decisions: tuple[PermitDecision, ...] = ()
        storage_exits: tuple[StorageExitStatus, ...] = ()
        exclusions: dict[str, str] = {}
    else:
        pv = result.permit_view(view)
        assert pv is not None
        nodes_filter = set(pv.node_ids)
        edges_filter = set(pv.edge_ids)
        decisions = tuple(pv.decisions)
        storage_exits = tuple(pv.storage_exits)
        exclusions = {
            dec.key.id: (dec.reasons[0].reason if dec.reasons and dec.reasons[0].reason else dec.result)
            for dec in pv.decisions
            if dec.result != "passed"
        }

    lookup_v2: dict[str, Edge | EdgeV2] = {}
    for node in model_v2.nodes:
        if nodes_filter is None or node.node_id in nodes_filter:
            graph.add_node(node.node_id, **node.model_dump())
    for edge in model_v2.edges:
        if edges_filter is None or edge.edge_id in edges_filter:
            graph.add_edge(edge.from_id, edge.to_id, key=edge.edge_id, **edge.model_dump())
            lookup_v2[edge.edge_id] = edge

    return GraphProjection(
        view,
        nx.freeze(graph),
        exclusions,
        tuple(result.issues),
        lookup_v2,
        frozenset(node.node_id for node in model_v2.nodes),
        decisions=decisions,
        storage_exits=storage_exits,
    )
