"""Pure catalog merge and version continuity rules for the editor."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .model import Evidence, error, pointer
from .model_v2 import Catalog, CatalogItem, DraftV2, VersionedObjectKey, issue_v2

RefreshKind = Literal["body_type", "color"]
SourceKind = Literal["pg", "csv", "manual"]
ManualIntent = Literal["add", "rename", "convert_to_manual"]
ChangeKind = Literal[
    "added", "renamed", "source_missing", "source_restored",
    "converted_to_manual", "manual_conflict", "source_changed", "source_replaced",
]


@dataclass(frozen=True)
class Change:
    kind: RefreshKind
    code: str | None
    category: ChangeKind
    catalog_key: VersionedObjectKey
    before: CatalogItem | Evidence | None
    after: CatalogItem | Evidence | None


def _invalid(path, message):
    return error("FORMAT_INVALID", path, message, "Correct the catalog entry or submit a new version")


def latest_catalogs(draft):
    return {
        cat.catalog_id: cat
        for cat in sorted(draft.catalogs, key=lambda cat: cat.version)
    }


def select_catalogs(draft, targets):
    latest = latest_catalogs(draft)
    selected = {}
    used = set()
    for kind, target in sorted(targets.items()):
        path = pointer("targets", kind, "catalog_id")
        current = latest.get(target.catalog_id)
        if target.catalog_id in used or (target.mode == "new" and current is not None):
            raise error("TARGET_EXISTS", path, "Catalog ID is already in use", "Choose another catalog ID")
        if target.mode == "existing" and (current is None or current.kind != kind):
            raise error("TARGET_EXISTS", path, "Selected catalog is unavailable for this kind",
                        "Select a catalog of the requested kind")
        selected[kind] = current
        used.add(target.catalog_id)
    return selected


def _business(catalog):
    return (
        catalog.kind,
        catalog.source,
        {item.code: item for item in catalog.items},
    )


def _version_content(catalog):
    return (_business(catalog), len(catalog.items))


def validate_versions(original: DraftV2, edited: DraftV2):
    """Compare every newly submitted version with its immediate predecessor."""
    old = {(cat.catalog_id, cat.version): cat for cat in original.catalogs}
    new = {}
    for index, cat in enumerate(edited.catalogs):
        path = pointer("catalogs", index)
        key = (cat.catalog_id, cat.version)
        if key in new:
            raise _invalid(path, "Duplicate catalog version")
        new[key] = index, cat
        if key in old and _version_content(old[key]) != _version_content(cat):
            raise _invalid(path, "Stored catalog content is immutable")
    if old.keys() - new.keys():
        raise _invalid("/catalogs", "Stored catalog versions must be retained")

    latest = latest_catalogs(original)
    for key in sorted(new.keys() - old.keys()):
        index, cat = new[key]
        path = pointer("catalogs", index)
        previous = latest.get(cat.catalog_id)
        if cat.version != (previous.version + 1 if previous else 1):
            raise _invalid(f"{path}/version", "Catalog versions must be consecutive")
        if previous and cat.kind != previous.kind:
            raise _invalid(f"{path}/kind", "Catalog kind cannot change")
        before = {item.code: item for item in previous.items} if previous else {}
        after = {item.code: item for item in cat.items}
        if len(after) != len(cat.items):
            raise _invalid(f"{path}/items", "Duplicate catalog code")
        if before.keys() - after.keys():
            raise _invalid(f"{path}/items", "Existing catalog codes must be retained")
        if previous and _business(previous) == _business(cat):
            raise _invalid(path, "A new catalog version requires a content change")

        evidence_changed = cat.source is not None and (previous is None or cat.source != previous.source)
        for item_index, item in enumerate(cat.items):
            item_path = f"{path}/items/{item_index}"
            prior = before.get(item.code)
            if prior and prior.source_kind == "manual" and item.source_kind != "manual":
                raise _invalid(item_path, "Manual entries take precedence over source entries")
            if item.source_kind == "manual" and item.source_missing:
                raise _invalid(item_path, "A manual entry cannot be marked source-missing")
            if item.source_missing and (prior is None or item.label != prior.label):
                raise _invalid(item_path, "A missing source entry must retain its last display name")
            if prior and prior.source_kind == "source" and item.source_kind == "manual" and not prior.source_missing:
                raise _invalid(item_path, "Only missing source entries can be converted to manual")
            new_manual = item.source_kind == "manual" and (prior is None or prior.source_kind != "manual")
            restored = prior is not None and prior.source_missing and not item.source_missing
            if (new_manual or restored) and not evidence_changed:
                raise _invalid(f"{path}/source", "This catalog entry requires updated source evidence")
        latest[cat.catalog_id] = cat


def same_draft(left: DraftV2, right: DraftV2):
    """Ignore ordering of catalogs and their items for an idempotent HTTP PUT."""
    if left.model_dump(exclude={"catalogs"}) != right.model_dump(exclude={"catalogs"}):
        return False
    def catalogs(draft):
        return {
            (cat.catalog_id, cat.version): (cat.model_dump(exclude={"items"}), _version_content(cat))
            for cat in draft.catalogs
        }

    return catalogs(left) == catalogs(right)


def missing_code_issues(model, idx):
    """Trace listed rule codes through the pinned directory and its latest version."""
    latest = latest_catalogs(model)
    latest_items = {identity: {item.code: item for item in cat.items} for identity, cat in latest.items()}
    histories = {}
    catalog_codes = {}
    for _, cat in idx.catalogs.values():
        catalog_codes[(cat.catalog_id, cat.version)] = {item.code for item in cat.items}
        for item in cat.items:
            histories.setdefault((cat.kind, item.code), set()).add(cat.catalog_id)

    findings = {}
    for _, rule in idx.rules.values():
        if rule.kind != "set" or rule.definition.declaration not in ("allow_list", "deny_list"):
            continue
        definition = rule.definition
        coverage = definition.coverage
        key = VersionedObjectKey(type="rule", id=rule.rule_id, version=rule.version)
        pinned = {}
        if coverage is not None:
            for ref in coverage.catalog_refs:
                _, cat = idx.catalogs[(ref.id, ref.version)]
                for code in catalog_codes[(ref.id, ref.version)]:
                    pinned.setdefault((cat.kind, code), set()).add(cat.catalog_id)
        seen = set()
        for field, values in (("codes", definition.codes), ("coverage", coverage.codes if coverage else [])):
            for value in values:
                components = (
                    (("body_type", value.body_type), ("color", value.color))
                    if definition.dimension == "body_type_color" else ((definition.dimension, value),)
                )
                for kind, code in components:
                    identities = pinned.get((kind, code))
                    if identities is None and field == "codes":
                        identities = histories.get((kind, code))
                    if not identities or (kind, code) in seen:
                        continue
                    seen.add((kind, code))
                    current = [latest_items[identity].get(code) for identity in sorted(identities)]
                    unavailable = sum(item is None or item.source_missing for item in current)
                    if not unavailable:
                        continue
                    reason = "catalog_source_code_missing"
                    if unavailable < len(current):
                        reason = "catalog_source_code_ambiguous"
                    elif any(item is None for item in current):
                        reason = "catalog_source_code_deleted"
                    refs = [VersionedObjectKey(type="catalog", id=identity, version=latest[identity].version)
                            for identity in sorted(identities)]
                    findings.setdefault(key, []).append(issue_v2(
                        "SOURCE_CODE_MISSING", "rule", rule.rule_id,
                        idx.by_key[key][2] + f"/definition/{field}",
                        f"Catalog source for {kind} code {code!r} is missing or ambiguous",
                        "Restore the source or update the rule with reviewed evidence",
                        severity="review", version=rule.version, related_objects=[key, *refs], reason=reason,
                    ))
    return findings


_SOURCE_IDS = {"pg": "pg:vehicle-catalogs", "csv": "csv:vehicle-catalogs"}


def source_id(source: SourceKind):
    return _SOURCE_IDS.get(source, "manual:vehicle-catalogs")


def merge_snapshot(draft, kind, catalog_id, previous, rows, source):
    identifier = source_id(source)
    # Manual evidence can sit between two complete snapshots in version history.
    prior_snapshots = [
        cat for cat in draft.catalogs
        if cat.catalog_id == catalog_id and cat.source and cat.source.source in _SOURCE_IDS.values()
    ]
    prior_snapshot = max(prior_snapshots, key=lambda cat: cat.version, default=None)
    replaced = prior_snapshot is not None and prior_snapshot.source.source != identifier
    prior_items = {item.code: item for item in previous.items} if previous else {}
    items = dict(prior_items)
    differences = []
    restored = False
    for code in sorted(prior_items.keys() | rows.keys()):
        prior = prior_items.get(code)
        incoming = (
            CatalogItem(code=code, label=rows[code], source_kind="source", source_missing=False)
            if code in rows else None
        )
        if prior and prior.source_kind == "manual":
            if incoming:
                differences.append((code, "manual_conflict", prior, incoming))
            continue
        item = incoming or prior.model_copy(update={"source_missing": True})
        items[code] = item
        if prior is None:
            differences.append((code, "added", None, item))
        elif prior != item:
            if prior.source_missing != item.source_missing:
                category = "source_missing" if item.source_missing else "source_restored"
                restored |= not item.source_missing
            else:
                category = "renamed"
            differences.append((code, category, prior, item))
    evidence = previous.source if previous else None
    if prior_snapshot is None or replaced or restored:
        version = previous.version + 1 if previous else 1
        evidence = Evidence(source=identifier, version_or_date=str(version), locator=kind)
    elif any(category != "manual_conflict" for _, category, _, _ in differences):
        evidence = prior_snapshot.source
    replaced_source = prior_snapshot.source if replaced else None
    return _merge(kind, catalog_id, previous, items, evidence, differences, replaced_source=replaced_source)


def merge_manual(kind, catalog_id, previous, code, label, intent, evidence):
    items = {item.code: item for item in previous.items} if previous else {}
    prior = items.get(code)
    if intent == "add":
        if prior is not None:
            raise _invalid("/input/code", "Manual addition requires an unused code")
        category = "added"
    elif intent == "rename":
        if prior is None or prior.source_kind != "manual":
            raise _invalid("/input/code", "Manual renaming requires an existing manual entry")
        category = "renamed"
    else:
        if prior is None or prior.source_kind != "source" or not prior.source_missing:
            raise _invalid("/input/code", "Conversion requires a missing source entry")
        category = "converted_to_manual"
    item = CatalogItem(code=code, label=label, source_kind="manual", source_missing=False)
    items[code] = item
    differences = [(code, category, prior, item)] if item != prior else []
    return _merge(kind, catalog_id, previous, items, evidence, differences)


def _merge(kind, catalog_id, previous, items, evidence, differences, *, replaced_source=None):
    old_source = previous.source if previous else None
    if old_source != evidence:
        category = "source_replaced" if replaced_source else "source_changed"
        differences.append((None, category, replaced_source or old_source, evidence))
    changed = any(category != "manual_conflict" for _, category, _, _ in differences)
    version = (previous.version if previous else 0) + int(changed)
    catalog = None
    if changed:
        catalog = Catalog(
            catalog_id=catalog_id, version=version, kind=kind, source=evidence,
            items=[items[code] for code in sorted(items)],
            review_status="draft", evidence=[], owner=None, effective_from=None, context=None,
        )
    key = VersionedObjectKey(type="catalog", id=catalog_id, version=version)
    return catalog, [Change(kind, code, category, key, before, after)
                     for code, category, before, after in differences]
