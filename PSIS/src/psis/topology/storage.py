"""Local atomic draft revisions, recovery, immutable releases and 1.0/2.0 storage rules."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import errno
from hashlib import sha256
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from threading import Lock
from time import monotonic, sleep
from typing import Annotated, Any, Callable, Iterable, Literal, Mapping

from pydantic import Field, TypeAdapter

from .boundary_v2 import capture_boundary_from_model, evaluate_boundary_v2, merge_boundaries
from .catalog_update import same_draft
from .devices import DeviceSnapshot, load_device_index
from .mappings import resolve_mappings
from .model import (
    Digest,
    Draft,
    Issue,
    ObjectKind,
    Record,
    Release,
    TopologyError,
    encode_document,
    error,
    issue,
    parse_document,
    pointer,
    sorted_issues,
    strict_json,
)
from .model_v2 import (
    BaselineBoundary,
    DraftV2,
    IssueV2,
    ObjectKey,
    PURPOSES,
    PlainObjectKey,
    PurposePermissionKey,
    ReleaseV2,
    ReviewResult,
    UpgradeBinding,
    UpgradePreview,
    UpgradeResult,
    apply_keys_to_scope_v2,
    clear_scope_v2,
    empty_baseline_v2,
    empty_boundary_v2,
    empty_scope_v2,
    issue_v2,
    object_key_order,
    scope_all_keys,
    sorted_issues_v2,
    upgrade_issue_to_v2,
)
from .review import DeviceComparison, reconcile_draft
from .review_v2 import DeviceComparisonV2, _build_dependents_graph, missing_review_issues, reconcile_draft_v2
from .structure import structural_issues
from .structure_v2 import build_index_v2, structural_issues_v2
from .upgrade import (
    UPGRADE_LOCKS_DIR,
    UPGRADE_RECEIPT_FILE,
    apply_upgrade as _apply_upgrade,
    external_target_lock,
    preview_upgrade as _preview_upgrade,
)
from .validation import ModelValidation, validate_model
from .validation_v2 import (
    ModelValidationV2,
    build_release_v2_from_validation,
    direct_scope_dependencies_v2,
    validate_model_v2,
)


@dataclass(frozen=True)
class DraftState:
    working_copy: Draft | DraftV2
    revision: int
    device_sha256: str | None
    issues: tuple[Issue | IssueV2, ...]
    comparison: DeviceComparison | DeviceComparisonV2 | None = None
    resolved_issues: tuple[Issue | IssueV2, ...] = ()
    review_result: ReviewResult | None = None
    read_only: bool = False


@dataclass(frozen=True)
class DraftInput:
    original: Draft | DraftV2
    snapshot: DeviceSnapshot | None
    baseline_issue: Issue | IssueV2 | None = None
    device_issues: tuple[Issue, ...] = ()
    history_issues: tuple[IssueV2, ...] = ()


class BaselineMarker(Record):
    revision: Annotated[int, Field(gt=0)]
    # Existing draft/backup markers remain readable. Frozen releases can also
    # be discovered to carry an incomparable embedded device baseline.
    file: Annotated[str, Field(pattern=r"^(?:draft\.json|previous\.json|releases/[1-9][0-9]*\.json)$")]
    reason: Literal["same_config_different_index"]


_DIAGNOSTICS = "incomparable-baselines.json"
_LEDGER = TypeAdapter(Annotated[dict[Digest, BaselineMarker], Field(min_length=1)])
_pending_baselines: dict[Path, dict[str, BaselineMarker]] = {}
_pending_lock = Lock()
_DISCOVERY_REQUIRED = object()


@dataclass(frozen=True)
class RecoveryPreview:
    model_id: str
    draft_sha256: str | None
    previous_sha256: str | None
    counter: int
    device_sha256: str
    backup: DraftState | None
    action: Literal["restore_backup", "rebuild_baseline"] = "restore_backup"
    rebuild_preview: DraftState | None = None
    issues: tuple[Issue | IssueV2, ...] = ()
    read_only: bool = False
    provable_baseline: bool = True

    @property
    def binding(self) -> tuple:
        revision = self.rebuild_preview.revision if self.rebuild_preview is not None else None
        return (
            self.action,
            self.model_id,
            self.draft_sha256,
            self.previous_sha256,
            self.counter,
            self.device_sha256,
            revision,
        )


def _digest(data: bytes | None) -> str | None:
    return None if data is None else sha256(data).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _model_read_only_error(model_id: str | None = None) -> TopologyError:
    return TopologyError([
        issue_v2(
            "MODEL_READ_ONLY",
            "model",
            model_id,
            "/schema_version",
            "1.0 models are read-only; explicit 1.0 -> 2.0 upgrade is required before editing, confirming, recovering or republishing",
            "Use preview_upgrade and apply_upgrade to create a writable 2.0 model",
            reason="v1_model_read_only",
        )
    ])


def _safe_child(parent: Path, name: str) -> Path:
    target = parent / name
    if target.is_symlink() or target.is_junction() or target.resolve() != target:
        raise error(
            "PATH_INVALID",
            "",
            "Storage entry redirects outside its assigned path",
            "Use regular files and directories under the model root",
            path_on_disk=str(target),
        )
    return target


def _regular_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


@contextmanager
def _io_boundary():
    try:
        yield
    except OSError as exc:
        raise error("IO_FAILED", "", str(exc), "Check model directory access and retry") from exc


@contextmanager
def _write_lock(path: Path):
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            deadline = monotonic() + 20
            while True:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK) or monotonic() >= deadline:
                        raise
                    sleep(0.025)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def _staged_file(target: Path, data: bytes):
    with NamedTemporaryFile(dir=target.parent, prefix=".write-", suffix=".tmp", delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        if temp.read_bytes() != data:
            raise OSError("Temporary file bytes differ from the staged input")
        yield temp
    finally:
        temp.unlink(missing_ok=True)


def _replace_bytes(path: Path, data: bytes):
    with _staged_file(path, data) as temp:
        os.replace(temp, path)


_MODEL_FILES = (
    "draft.json",
    "previous.json",
    "revision.counter",
    ".write.lock",
    _DIAGNOSTICS,
    UPGRADE_RECEIPT_FILE,
)
_VERSION_FILES = {"releases": r"[1-9][0-9]*\.json", "damaged": r"[0-9a-f]{64}\.json"}


class ModelStore:
    """A caller-controlled root and read-only source configuration, shared by local processes."""

    def __init__(
        self,
        root: str | Path,
        device_config: str | Path,
        *,
        background_root: str | Path | None = None,
    ):
        self.root = Path(root).resolve()
        self.device_config = Path(device_config).absolute()
        self.background_root = Path(background_root).resolve() if background_root is not None else None

    def model_directory(self, model_id: str) -> Path:
        if not isinstance(model_id, str) or not model_id.strip():
            raise error(
                "FORMAT_INVALID",
                "/model_id",
                "Expected a nonblank model ID",
                "Supply the ID assigned at creation",
            )
        if re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,119}", model_id) and not re.fullmatch(
            r"con|prn|aux|nul|com[0-9]|lpt[0-9]", model_id
        ):
            directory = model_id
        else:
            try:
                directory = "~" + sha256(model_id.encode("utf-8")).hexdigest()
            except UnicodeError as exc:
                raise error(
                    "FORMAT_INVALID",
                    "/model_id",
                    "Model ID is invalid Unicode",
                    "Assign a valid UTF-8 identifier",
                ) from exc
        return _safe_child(self.root, directory)

    def _background_directory(self, directory: Path) -> Path:
        if self.background_root is not None:
            return self.background_root
        return _safe_child(directory, "backgrounds")

    def _protect_device_source(self, directory: Path):
        def reject():
            raise error(
                "PATH_INVALID",
                "/device_sha256",
                "Device source overlaps a reserved model storage entry",
                "Use a separate filename for the read-only device configuration",
            )

        resolved = self.device_config.resolve()
        for source in (self.device_config, resolved):
            # Protect root-level upgrade locks & staging dirs
            if source.is_relative_to(self.root):
                root_parts = source.relative_to(self.root).parts
                if root_parts:
                    top = os.path.normcase(root_parts[0])
                    if top == os.path.normcase(UPGRADE_LOCKS_DIR) or top.startswith(".upgrade-stage-"):
                        reject()
            if not source.is_relative_to(directory):
                continue
            parts = source.relative_to(directory).parts
            if not parts:
                reject()
            first = os.path.normcase(parts[0])
            if first in _MODEL_FILES or (
                first in _VERSION_FILES
                and (len(parts) == 1 or re.fullmatch(_VERSION_FILES[first], os.path.normcase(parts[1])))
            ):
                reject()

        if not resolved.is_file():
            return
        targets = [directory / name for name in _MODEL_FILES]
        for name, pattern in _VERSION_FILES.items():
            folder = directory / name
            if folder.is_dir():
                targets.extend(
                    path for path in folder.iterdir()
                    if re.fullmatch(pattern, os.path.normcase(path.name))
                )
        locks_dir = self.root / UPGRADE_LOCKS_DIR
        if locks_dir.is_dir():
            targets.extend(locks_dir.iterdir())
        for target in targets:
            try:
                same_file = resolved.samefile(target)
            except FileNotFoundError:
                continue
            if same_file:
                reject()

    @contextmanager
    def _locked(self, model_id: str, *, create: bool = False):
        with _io_boundary():
            directory = self.model_directory(model_id)
            self._protect_device_source(directory)
            if create:
                directory.mkdir(parents=True, exist_ok=True)
            elif not directory.is_dir():
                raise error(
                    "BASELINE_MISSING",
                    "",
                    "Model directory is unavailable",
                    "Open an existing model or explicitly create a new one",
                )
            with _write_lock(_safe_child(directory, ".write.lock")):
                self._protect_device_source(directory)
                yield directory

    def _read_draft(self, data: bytes | None, model_id: str, *, name: str = "draft.json") -> Draft | DraftV2:
        try:
            if data is None:
                raise error(
                    "BASELINE_MISSING",
                    "",
                    "Draft file is missing",
                    "Inspect a valid recovery preview or create a new model",
                )
            draft = parse_document(data)
            if not isinstance(draft, (Draft, DraftV2)) or draft.model_id != model_id:
                raise error(
                    "FORMAT_INVALID",
                    "/model_id",
                    "Stored document type or ID does not match",
                    "Use the draft written for this model directory",
                )
            findings = structural_issues(draft) if isinstance(draft, Draft) else structural_issues_v2(draft)
            if findings:
                raise TopologyError(findings)
            return draft
        except TopologyError as exc:
            findings = list(exc.issues)
            if any(item.path.startswith(("/device_index", "/device_sha256")) for item in findings):
                findings.append(
                    issue(
                        "BASELINE_MISSING",
                        "device",
                        None,
                        "/device_index",
                        "Stored device baseline cannot be compared",
                        "Recover a draft with a usable device baseline",
                    )
                )
            raise TopologyError(findings, file=name) from exc

    def _paths(self, directory: Path) -> tuple[Path, Path]:
        return _safe_child(directory, "draft.json"), _safe_child(directory, "previous.json")

    @staticmethod
    def _incomparable(draft: Draft | DraftV2 | ReleaseV2, snapshot: DeviceSnapshot | None) -> bool:
        return (
            snapshot is not None
            and draft.device_sha256 == snapshot.sha256
            and tuple(draft.device_index) != snapshot.rows
        )

    def _baseline_issue(self, directory, raw, draft, snapshot, *, file, locked=False):
        """Identify a stored original by its exact bytes, irrespective of its current role."""
        identity = _digest(raw)
        is_v1 = isinstance(draft, Draft)
        if self._incomparable(draft, snapshot):
            if is_v1:
                # Spec V0.2 §5: read-only 1.0 NEVER writes new diagnostics into 1.0 source directory!
                return issue(
                    "BASELINE_MISSING",
                    "device",
                    None,
                    "/device_index",
                    f"Identical configuration bytes disagreed with this stored 1.0 index ({file}, revision {draft.revision})",
                    "Use a comparable source draft or release",
                )
            self._remember_baseline(directory, identity, draft.revision, file)
        if not is_v1:
            with _pending_lock:
                pending = bool(_pending_baselines.get(directory))
            if pending and not locked:
                return _DISCOVERY_REQUIRED
        ledger = self._baseline_ledger(directory, flush=(locked and not is_v1))
        marker = ledger.get(identity)
        if marker is None:
            return None
        if is_v1:
            return issue(
                "BASELINE_MISSING",
                "device",
                None,
                "/device_index",
                f"Identical configuration bytes disagreed with this stored index "
                f"(found in {marker.file}, revision {marker.revision})",
                "Rebuild a pending draft or recover a usable backup",
            )
        return issue_v2(
            "BASELINE_MISSING",
            "device",
            None,
            "/device_index",
            f"Identical configuration bytes disagreed with this stored index "
            f"(found in {marker.file}, revision {marker.revision})",
            "Rebuild a pending draft or recover a usable backup",
            reason="same_config_different_index",
        )

    @staticmethod
    def _remember_baseline(directory, identity, revision, file):
        with _pending_lock:
            pending = _pending_baselines.setdefault(directory, {})
            pending.setdefault(
                identity,
                BaselineMarker(revision=revision, file=file, reason="same_config_different_index"),
            )

    def _baseline_ledger(self, directory, *, flush=False):
        try:
            target = _safe_child(directory, _DIAGNOSTICS)
            raw = _regular_bytes(target)
            ledger = {} if raw is None else _LEDGER.validate_python(strict_json(raw))
            if flush:
                with _pending_lock:
                    pending = dict(_pending_baselines.get(directory, {}))
                additions = {key: value for key, value in pending.items() if key not in ledger}
                if additions:
                    self._protect_device_source(directory)
                    ledger.update(additions)
                    _replace_bytes(target, _LEDGER.dump_json(ledger) + b"\n")
                with _pending_lock:
                    remaining = _pending_baselines.get(directory, {}).keys() - pending.keys()
                    if remaining:
                        _pending_baselines[directory] = {
                            key: _pending_baselines[directory][key] for key in remaining
                        }
                    else:
                        _pending_baselines.pop(directory, None)
            return ledger
        except (OSError, ValueError, RuntimeError) as exc:
            raise error(
                "IO_FAILED",
                pointer(_DIAGNOSTICS),
                "The stored baseline diagnostic cannot be read or retained",
                "Check the model diagnostic file and storage permissions",
            ) from exc

    def _history(
        self,
        directory: Path,
        model_id: str,
        *,
        allow_initial: bool = False,
        locked: bool = False,
        current_draft: Draft | DraftV2 | None = None,
    ) -> int:
        counter = _safe_child(directory, "revision.counter")
        draft_file, previous_file = self._paths(directory)
        releases = _safe_child(directory, "releases")
        damages = _safe_child(directory, "damaged")
        filenames = (
            [int(item.stem) for item in releases.iterdir() if re.fullmatch(r"[1-9][0-9]*\.json", item.name)]
            if releases.is_dir()
            else []
        )
        ledger = self._baseline_ledger(directory, flush=locked)
        artifact_exists = (
            bool(filenames or ledger)
            or draft_file.exists()
            or previous_file.exists()
            or (damages.is_dir() and any(damages.iterdir()))
        )
        highest = max([*filenames, *(marker.revision for marker in ledger.values())], default=0)
        if current_draft is not None:
            highest = max(highest, current_draft.revision)
            check_paths = (previous_file,)
        else:
            check_paths = (draft_file, previous_file)
        for path in check_paths:
            try:
                document = self._read_draft(_regular_bytes(path), model_id, name=path.name)
            except TopologyError as exc:
                if any(entry.code == "VERSION_UNSUPPORTED" for entry in exc.issues):
                    raise
                continue
            highest = max(highest, document.revision)
        raw = _regular_bytes(counter)
        if raw is None and allow_initial and not artifact_exists:
            return 0
        if raw is None or not re.fullmatch(rb"[1-9][0-9]*\n?", raw):
            raise error(
                "BASELINE_MISSING",
                "/revision",
                "Revision counter is missing or damaged",
                "Restore a reliable monotonic counter record",
            )
        try:
            number = int(raw)
        except ValueError as exc:
            raise error(
                "BASELINE_MISSING",
                "/revision",
                "Revision counter is unusable",
                "Restore a reliable monotonic counter record",
            ) from exc
        if number < highest:
            raise error(
                "BASELINE_MISSING",
                "/revision",
                f"Revision counter {number} precedes verified revision {highest}",
                "Restore a reliable monotonic counter record",
            )
        return number

    def _reconcile_any(self, original, edited, snapshot, *, confirm=None, confirm_keys=None, withdraw_keys=None, incomparable=None):
        if isinstance(original, DraftV2):
            return reconcile_draft_v2(
                original,
                edited,
                snapshot,
                confirm_keys=confirm_keys,
                withdraw_keys=withdraw_keys,
                incomparable=upgrade_issue_to_v2(incomparable) if incomparable is not None else None,
            )
        return reconcile_draft(original, edited, snapshot, confirm=confirm, incomparable=incomparable)

    def _device_conflict(self, expected, current, baseline=None, working=None):
        if expected == current.sha256:
            return
        comparison = None
        if baseline is not None:
            comparison = self._reconcile_any(baseline, working or baseline, current)
        raise error(
            "CONFIG_CHANGED",
            "/device_sha256",
            "Current device configuration differs from the observed digest",
            "Inspect the new configuration and resubmit the pending working copy",
            expected_device_sha256=expected,
            current_device_sha256=current.sha256,
            current_snapshot=current,
            comparison=comparison,
            working_copy=comparison.working_copy if comparison else None,
        )

    def _verify_device(self, snapshot, baseline=None, work=None):
        self._device_conflict(snapshot.sha256, self._load_device(), baseline, work)

    def _load_device(self):
        try:
            return load_device_index(self.device_config)
        except TopologyError as exc:
            raise TopologyError(exc.issues, device_unavailable=True) from exc

    def _verify_commit_device(
        self,
        directory,
        snapshot,
        *,
        baseline=None,
        work=None,
        source_bytes=None,
        source_file="draft.json",
    ):
        if baseline is None:
            self._baseline_ledger(directory, flush=True)
        else:
            finding = self._baseline_issue(
                directory, source_bytes, baseline, snapshot, file=source_file, locked=True
            )
            if finding is not None:
                raise TopologyError([finding])
        try:
            self._verify_device(snapshot, baseline, work)
        except TopologyError as exc:
            latest = exc.details.get("current_snapshot")
            if latest is not None and baseline is not None:
                finding = self._baseline_issue(
                    directory, source_bytes, baseline, latest, file=source_file, locked=True
                )
                if finding is not None:
                    raise TopologyError(
                        [finding],
                        expected_device_sha256=snapshot.sha256,
                        current_device_sha256=latest.sha256,
                    ) from exc
            raise

    def _state(self, model, device, directory, comparison=None, extra=(), resolved=()):
        checked = validate_model(model, device, background_root=self._background_directory(directory))
        findings = [*checked.issues, *extra]
        if comparison is not None:
            findings.extend(comparison.issues)
        review_res = getattr(comparison, "review_result", None) if comparison is not None else None
        is_v1 = isinstance(model, Draft)
        return DraftState(
            model,
            model.revision,
            device.sha256 if device else None,
            tuple(sorted_issues(findings)),
            comparison,
            tuple(resolved),
            review_result=review_res,
            read_only=is_v1,
        )

    def _preview(self, draft, directory, snapshot, *, incomparable=None) -> DraftState:
        comparison = self._reconcile_any(draft, draft, snapshot, incomparable=incomparable)
        return self._state(comparison.working_copy, snapshot, directory, comparison)

    def read_stored_draft(self, model_id: str, *, check_history: bool = False) -> Draft | DraftV2:
        """Read the persisted draft without reconciling or touching device configuration."""
        with _io_boundary():
            directory = self.model_directory(model_id)
            draft_file, _ = self._paths(directory)
            draft = self._read_draft(_regular_bytes(draft_file), model_id)
            if check_history:
                self._history(directory, model_id)
            return draft

    def _inspect(self, model_id, directory, expected_revision, *, locked=False):
        draft_file, _ = self._paths(directory)
        raw = _regular_bytes(draft_file)
        draft = self._read_draft(raw, model_id)
        history_finding = None
        if expected_revision is not None:
            self._revision_conflict(expected_revision, draft.revision)
            self._history(directory, model_id, locked=(locked and not isinstance(draft, Draft)), current_draft=draft)
        else:
            # R07: Always validate revision counter/history on open_draft so damaged/regressed counters never emit permits!
            try:
                self._history(directory, model_id, locked=False, current_draft=draft)
            except TopologyError as exc:
                if any(entry.code == "VERSION_UNSUPPORTED" for entry in exc.issues):
                    raise
                history_finding = exc.issues[0]
        snapshot, device_issues = None, ()
        try:
            snapshot = self._load_device()
        except TopologyError as exc:
            device_issues = tuple(exc.issues)
        try:
            finding = self._baseline_issue(
                directory, raw, draft, snapshot, file=draft_file.name, locked=locked
            )
        except TopologyError as exc:
            finding = exc.issues[0]
        if finding is None and history_finding is not None:
            finding = history_finding
        history_issues = ()
        if isinstance(draft, DraftV2) and finding is None and snapshot is not None:
            try:
                history = self._v2_history_boundary(directory, draft, snapshot, locked=locked)
                if history is _DISCOVERY_REQUIRED:
                    finding = _DISCOVERY_REQUIRED
                else:
                    draft, history_issues, _ = history
            except TopologyError as exc:
                finding = exc.issues[0]
        inspected = DraftInput(draft, snapshot, device_issues=device_issues, history_issues=tuple(history_issues))
        return finding, inspected

    def inspect_draft(self, model_id: str, *, expected_revision: int | None = None) -> DraftInput:
        """Read original draft and one device snapshot, and gate their use with the ledger."""
        with _io_boundary():
            directory = self.model_directory(model_id)
            finding, inspected = self._inspect(model_id, directory, expected_revision)
            if finding is _DISCOVERY_REQUIRED:
                rereading = False
                try:
                    with self._locked(model_id):
                        self._baseline_ledger(directory, flush=True)
                        rereading = True
                        finding, inspected = self._inspect(
                            model_id, directory, expected_revision, locked=True
                        )
                except TopologyError as exc:
                    if rereading:
                        raise
                    finding = exc.issues[0]
            return replace(inspected, baseline_issue=finding)

    def open_draft(self, model_id: str) -> DraftState:
        with _io_boundary():
            inspected = self.inspect_draft(model_id)
            directory = self.model_directory(model_id)
            draft, snapshot, finding = inspected.original, inspected.snapshot, inspected.baseline_issue
            if snapshot is not None:
                state = self._preview(draft, directory, snapshot, incomparable=finding)
                return replace(state, issues=tuple(sorted_issues([*state.issues, *inspected.history_issues])))
            work = draft.model_copy(deep=True)
            if isinstance(work, DraftV2):
                clear_scope_v2(work.scope)
            else:
                work.scope.purpose = "candidate"
                work.scope.node_ids = []
                work.scope.edge_ids = []
                work.scope.mapping_ids = []
            extra = [*inspected.device_issues, *([finding] if finding else [])]
            return self._state(work, None, directory, extra=extra)

    def _revision_conflict(self, expected, current):
        if type(expected) is not int or expected != current:
            raise error(
                "REVISION_CONFLICT",
                "/revision",
                f"Expected revision {expected!r}; current revision {current}",
                "Reload the current draft before retrying",
                expected_revision=expected,
                current_revision=current,
            )

    def _commit_draft(
        self,
        directory,
        model,
        counter,
        snapshot,
        *,
        baseline=None,
        previous=None,
        source_bytes=None,
        source_file="draft.json",
        rebuild=False,
        establish_boundary=False,
    ):
        self._protect_device_source(directory)
        target, backup = self._paths(directory)
        model.revision = counter + 1
        model.updated_at = _now()
        if establish_boundary:
            model.baseline_boundary.source_revision = model.revision
        _replace_bytes(_safe_child(directory, "revision.counter"), f"{model.revision}\n".encode("ascii"))
        with _staged_file(target, encode_document(model)) as temp:
            self._read_draft(temp.read_bytes(), model.model_id)
            self._protect_device_source(directory)
            if rebuild:
                self._commit_rebuilt_draft(directory, model, target, backup, temp, previous, snapshot)
                return
            if previous is not None:
                _replace_bytes(backup, previous)
            self._verify_commit_device(
                directory,
                snapshot,
                baseline=baseline,
                work=model,
                source_bytes=source_bytes,
                source_file=source_file,
            )
            os.replace(temp, target)

    def _commit_rebuilt_draft(self, directory, model, target, backup, staged, marked, snapshot):
        self._archive_draft(directory, marked)
        with _staged_file(backup, marked) as previous:
            self._verify_commit_device(directory, snapshot, work=model)
            os.replace(staged, target)
            try:
                os.replace(previous, backup)
            except OSError:
                os.replace(previous, target)
                raise

    def create_draft(
        self,
        model_id: str,
        name: str,
        *,
        context: str,
        as_of: str,
        expected_revision: int = 0,
        expected_device_sha256: str,
        schema_version: Literal["1.0", "2.0"] = "2.0",
    ) -> DraftState:
        if schema_version not in ("1.0", "2.0"):
            raise error(
                "VERSION_UNSUPPORTED",
                "/schema_version",
                f"Unsupported schema_version {schema_version!r}",
                "Use '2.0'",
            )
        # Coordinate creation with apply_upgrade via the external target mutex lock!
        with external_target_lock(self, model_id) as directory:
            target, previous = self._paths(directory)
            releases = _safe_child(directory, "releases")
            damages = _safe_child(directory, "damaged")
            receipt = _safe_child(directory, UPGRADE_RECEIPT_FILE)
            if receipt.exists():
                raise error(
                    "TARGET_EXISTS",
                    "/model_id",
                    "Model ID is already occupied by an upgraded target model",
                    "Open the existing model or choose a new model ID",
                )
            if (
                target.exists()
                or previous.exists()
                or (releases.is_dir() and any(releases.iterdir()))
                or (damages.is_dir() and any(damages.iterdir()))
            ):
                raise error(
                    "REVISION_CONFLICT",
                    "/model_id",
                    "Model ID already has a stored history",
                    "Open the existing model or use a newly allocated ID",
                )
            self._revision_conflict(expected_revision, 0)
            with self._locked(model_id, create=True) as locked_dir:
                counter = self._history(locked_dir, model_id, allow_initial=True, locked=True)
                snapshot = self._load_device()
                self._device_conflict(expected_device_sha256, snapshot)
                if schema_version == "2.0":
                    model = parse_document(
                        dict(
                            schema_version="2.0",
                            document_type="draft",
                            model_id=model_id,
                            name=name,
                            revision=counter + 1,
                            updated_at=_now(),
                            device_sha256=snapshot.sha256,
                            device_index=[row.model_dump() for row in snapshot.rows],
                            nodes=[],
                            edges=[],
                            groups=[],
                            mappings=[],
                            excluded_keys=[],
                            process_sections=[],
                            capabilities=[],
                            purpose_permissions=[],
                            production_sections=[],
                            baseline_roles=[],
                            production_relations=[],
                            pvc_oven_modes=[],
                            rule_applicability=[],
                            rules=[],
                            catalogs=[],
                            resources=[],
                            scope=empty_scope_v2(context, as_of).model_dump(),
                            baseline=empty_baseline_v2().model_dump(),
                            layout=dict(
                                nodes={},
                                groups={},
                                viewport=dict(x=0, y=0, zoom=1),
                                background=None,
                            ),
                            migration=None,
                            baseline_boundary=empty_boundary_v2(context, as_of).model_dump(),
                        )
                    )
                else:
                    model = parse_document(
                        dict(
                            schema_version="1.0",
                            document_type="draft",
                            model_id=model_id,
                            name=name,
                            revision=counter + 1,
                            updated_at=_now(),
                            device_sha256=snapshot.sha256,
                            device_index=[row.model_dump() for row in snapshot.rows],
                            nodes=[],
                            edges=[],
                            groups=[],
                            mappings=[],
                            excluded_keys=[],
                            scope=dict(
                                purpose="candidate",
                                context=context,
                                as_of=as_of,
                                node_ids=[],
                                edge_ids=[],
                                mapping_ids=[],
                            ),
                            baseline=dict(
                                pre_start_ids=[],
                                spray_ids=[],
                                stopped_spray_ids=[],
                                conditional_edge_ids=[],
                            ),
                            layout=dict(
                                nodes={},
                                groups={},
                                viewport=dict(x=0, y=0, zoom=1),
                                background=None,
                            ),
                        )
                    )
                self._commit_draft(locked_dir, model, counter, snapshot)
                return self._state(model, snapshot, locked_dir)

    def save_draft(
        self,
        model_id: str,
        working_copy: Draft | DraftV2 | dict | bytes | None = None,
        *,
        expected_revision: int,
        expected_device_sha256: str,
        confirm: Mapping[ObjectKind, Iterable[str]] | None = None,
        confirm_keys: list[ObjectKey] | list[dict] | None = None,
        withdraw_keys: list[ObjectKey] | list[dict] | None = None,
        rebuild_baseline: bool = False,
        idempotent_catalog_save: bool = False,
        lock_in_check: Callable[[DraftV2, DraftV2], None] | None = None,
    ) -> DraftState:
        # 1. Validate confirm parameter shapes and mixed confirm parameters first (Spec §5 & Ruling 1)
        has_v1_confirm = confirm is not None
        has_v2_keys = confirm_keys is not None or withdraw_keys is not None
        if has_v1_confirm and has_v2_keys:
            raise error(
                "FORMAT_INVALID",
                "/confirm",
                "Cannot combine 1.0 confirm with 2.0 confirm_keys/withdraw_keys",
                "Use confirm_keys/withdraw_keys on 2.0 models only",
            )
        if has_v1_confirm:
            if not isinstance(confirm, Mapping):
                raise error(
                    "FORMAT_INVALID",
                    "/confirm",
                    "Expected a mapping of object kinds to ID collections",
                    "Supply mapping, node or edge ID lists",
                )
            for kind, values in confirm.items():
                if kind not in ("mapping", "node", "edge"):
                    raise error(
                        "FORMAT_INVALID",
                        "/confirm",
                        f"Unknown confirmation kind {kind!r}",
                        "Use node, edge or mapping",
                    )
                cpath = pointer("confirm", kind)
                if not isinstance(values, Iterable) or isinstance(values, (str, bytes, bytearray, Mapping)):
                    raise error(
                        "FORMAT_INVALID",
                        cpath,
                        "Expected a collection of confirmation IDs",
                        "Supply each ID as a separate item",
                    )
                for identity in values:
                    if not isinstance(identity, str) or not identity.strip():
                        raise error(
                            "FORMAT_INVALID",
                            cpath,
                            "Confirmation ID must be a nonblank string",
                            "Supply the stable ID of a model object",
                        )
        if confirm_keys is not None:
            from .model_v2 import parse_object_keys

            parse_object_keys(
                [k.model_dump(mode="python") if not isinstance(k, dict) else k for k in confirm_keys],
                field_name="confirm_keys",
            )
        if withdraw_keys is not None:
            from .model_v2 import parse_object_keys

            parse_object_keys(
                [k.model_dump(mode="python") if not isinstance(k, dict) else k for k in withdraw_keys],
                field_name="withdraw_keys",
            )

        # 2. Parse submitted working_copy FIRST so version/format errors precede read-only checks (Spec §2.1 & B1-01)
        edited_parsed: Draft | DraftV2 | None = None
        if working_copy is not None and not rebuild_baseline:
            parsed = parse_document(working_copy)
            if not isinstance(parsed, (Draft, DraftV2)) or parsed.model_id != model_id:
                raise error(
                    "FORMAT_INVALID",
                    "/model_id",
                    "Working copy type or identity changed",
                    "Save a working copy for this model ID",
                )
            edited_parsed = parsed
            if isinstance(edited_parsed, Draft) and has_v2_keys:
                raise error(
                    "FORMAT_INVALID",
                    "/confirm_keys" if confirm_keys is not None else "/withdraw_keys",
                    "1.0 models reject 2.0 confirm_keys/withdraw_keys",
                    "Upgrade the 1.0 model to 2.0 first",
                )
            if isinstance(edited_parsed, DraftV2) and has_v1_confirm:
                raise error(
                    "FORMAT_INVALID",
                    "/confirm",
                    "2.0 models reject legacy 1.0 confirm parameter",
                    "Use confirm_keys with typed ObjectKey entries",
                )

        # 3. Check device-source aliasing and stored draft read-only BEFORE acquiring lock (keeps 1.0 directory untouched!)
        with _io_boundary():
            directory_ro = self.model_directory(model_id)
            self._protect_device_source(directory_ro)
            if directory_ro.is_dir():
                draft_file_ro, _ = self._paths(directory_ro)
                raw_ro = _regular_bytes(draft_file_ro)
                if raw_ro is not None:
                    stored_ro = self._read_draft(raw_ro, model_id)
                    if isinstance(stored_ro, Draft):
                        if has_v2_keys:
                            raise error(
                                "FORMAT_INVALID",
                                "/confirm_keys" if confirm_keys is not None else "/withdraw_keys",
                                "1.0 models reject 2.0 confirm_keys/withdraw_keys",
                                "Upgrade the 1.0 model to 2.0 first",
                            )
                        raise _model_read_only_error(model_id)
                    if isinstance(stored_ro, DraftV2):
                        if has_v1_confirm:
                            raise error(
                                "FORMAT_INVALID",
                                "/confirm",
                                "2.0 models reject legacy 1.0 confirm parameter",
                                "Use confirm_keys with typed ObjectKey entries",
                            )
                        if edited_parsed is not None and isinstance(edited_parsed, Draft):
                            raise error(
                                "FORMAT_INVALID",
                                "/schema_version",
                                "Cannot overwrite a 2.0 model with a 1.0 document",
                                "Submit a 2.0 draft",
                            )

        # 4. Acquire write lock for 2.0 write
        with self._locked(model_id) as directory:
            target, _ = self._paths(directory)
            current_bytes = _regular_bytes(target)
            original = self._read_draft(current_bytes, model_id)
            if isinstance(original, Draft):
                raise _model_read_only_error(model_id)
            assert isinstance(original, DraftV2)
            if has_v1_confirm:
                raise error(
                    "FORMAT_INVALID",
                    "/confirm",
                    "2.0 models reject legacy 1.0 confirm parameter",
                    "Use confirm_keys with typed ObjectKey entries",
                )
            self._revision_conflict(expected_revision, original.revision)
            counter = self._history(directory, model_id, locked=True)
            snapshot = self._load_device()
            finding = self._baseline_issue(
                directory, current_bytes, original, snapshot, file=target.name, locked=True
            )
            if rebuild_baseline:
                self._device_conflict(expected_device_sha256, snapshot)
                if finding is None:
                    raise error(
                        "REVISION_CONFLICT",
                        "/revision",
                        "The stored baseline is comparable",
                        "Reopen the current draft",
                    )
                return self._rebuild(directory, original, current_bytes, counter, snapshot, finding)
            if finding is not None:
                comparison = reconcile_draft_v2(
                    original, original, snapshot, incomparable=upgrade_issue_to_v2(finding)
                )
                raise TopologyError(
                    [finding],
                    comparison=comparison,
                    expected_revision=expected_revision,
                    current_revision=original.revision,
                    expected_device_sha256=expected_device_sha256,
                    current_device_sha256=snapshot.sha256,
                )

            # Inherit proved limits & replacement vouchers from verified releases (Spec §4.3).
            original, history_issues, _ = self._v2_history_boundary(directory, original, snapshot, locked=True)

            pure_confirm_request = edited_parsed is None
            if edited_parsed is None:
                edited = original.model_copy(deep=True)
            else:
                if not isinstance(edited_parsed, DraftV2) or edited_parsed.model_id != model_id:
                    raise error(
                        "FORMAT_INVALID",
                        "/schema_version",
                        "Working copy version or identity does not match stored 2.0 draft",
                        "Submit a valid 2.0 working copy",
                    )
                edited = edited_parsed.model_copy(deep=True)
                self._revision_conflict(edited.revision, original.revision)

            # Server ignores client device index, migration and baseline_boundary.
            edited.device_sha256 = original.device_sha256
            edited.device_index = list(original.device_index)
            edited.migration = (
                original.migration.model_copy(deep=True) if original.migration is not None else None
            )
            edited.baseline_boundary = original.baseline_boundary.model_copy(deep=True)
            if history_issues and edited.scope.context == original.baseline_boundary.context:
                clear_scope_v2(edited.scope)

            checked = validate_model_v2(edited, background_root=self._background_directory(directory))
            if not checked.can_save:
                raise TopologyError(checked.issues)
            self._device_conflict(expected_device_sha256, snapshot, original, edited)

            if lock_in_check is not None:
                lock_in_check(original, edited)
            if (
                idempotent_catalog_save and not pure_confirm_request and edited.catalogs
                and not (confirm_keys or withdraw_keys) and original.device_sha256 == snapshot.sha256
                and same_draft(original, edited)
            ):
                idx = build_index_v2(original)
                affected = missing_review_issues(original, idx, _build_dependents_graph(original, idx))
                if not any(idx.by_key[key][1].review_status == "confirmed" for key in affected):
                    return self._preview(original, directory, snapshot)

            comparison = reconcile_draft_v2(
                original,
                edited,
                snapshot,
                confirm_keys=confirm_keys,
                withdraw_keys=withdraw_keys,
            )
            model = comparison.working_copy

            review = comparison.review_result
            if (
                pure_confirm_request
                and not (withdraw_keys or [])
                and review is not None
                and not review.confirmed_keys
            ):
                # Only project the current safe view. Device reconciliation and
                # its demotions have not been committed by the failed confirmation.
                model.baseline_boundary = original.baseline_boundary
                review = review.model_copy(update={
                    "demoted_keys": [],
                    "removed_scope_only_keys": [],
                    "permit_before": review.permit_after,
                })
                return self._state(model, snapshot, directory, replace(comparison, review_result=review),
                                   extra=history_issues)

            self._commit_draft(
                directory,
                model,
                counter,
                snapshot,
                baseline=original,
                previous=current_bytes,
                source_bytes=current_bytes,
                establish_boundary=(
                    model.baseline_boundary.entries != original.baseline_boundary.entries
                    and (model.baseline_boundary.verification == "verified"
                         or model.scope.context != model.baseline_boundary.context)
                ),
            )
            return self._state(model, snapshot, directory, comparison, extra=history_issues)

    @staticmethod
    def _has_only_migrated_limits(doc: DraftV2 | ReleaseV2) -> bool:
        if doc.migration is None:
            return False
        inherited = {
            diff.key: diff
            for diff in doc.migration.differences
            if diff.category == "carried" and diff.target_path == "/baseline_boundary/entries"
            and diff.reason in {"blocked_edge_recorded_in_boundary", "stopped_spray_recorded_in_boundary"}
        }
        entries = doc.baseline_boundary.entries
        if len(entries) != len(inherited) or {entry.subject for entry in entries} != inherited.keys():
            return False

        for entry in entries:
            diff = inherited[entry.subject]
            if entry.evidence != diff.evidence or entry.successor_keys or entry.replacements:
                return False
            limit = entry.limit
            if diff.reason == "blocked_edge_recorded_in_boundary":
                if (limit.kind != "route" or limit.value.route_status != "blocked"
                        or limit.value.purpose is not None or entry.identity.channel_identity is not None):
                    return False
            elif limit.kind != "stopped_spray":
                return False
        return True

    @staticmethod
    def _stored_boundary_v2(doc: DraftV2 | ReleaseV2) -> BaselineBoundary:
        boundary = doc.baseline_boundary
        source = boundary.source_revision
        if source is not None and (
            not boundary.entries or source > doc.revision or (source == 1 and doc.migration is not None)
            or ModelStore._has_only_migrated_limits(doc)
        ):
            # The old editor could advance source_revision without adding local evidence.
            return boundary.model_copy(update={"source_revision": None})
        return boundary

    def _v2_history_boundary(
        self, directory: Path, draft: DraftV2, snapshot: DeviceSnapshot, *,
        locked: bool, recovering_backup: bool = False, rebuilding: bool = False,
        counter: int | None = None,
    ):
        """Combine provable limits; an untrusted artifact never proves its own revision.

        The selected editable draft is current, previous (restore), or explicitly
        incomparable current (rebuild). The last kind supplies content only.
        The counter represents an unknown current revision only when that current
        file is missing/damaged, not when it is intact and merely behind the counter.
        """
        model_id = draft.model_id
        sources: list[tuple[int, BaselineBoundary]] = []
        trusted_revisions: set[int] = set()
        untrusted_revisions: set[int] = set()
        recovery_witness_revision = 0
        # Explicitly incomparable current bytes are editable content only,
        # including their own claimed verification/source metadata.
        unresolved_boundary = not rebuilding and draft.baseline_boundary.verification == "review_required"

        def include(doc, *, comparable=True, recovery_witness=False):
            nonlocal recovery_witness_revision
            if not comparable:
                untrusted_revisions.add(doc.revision)
                return
            boundary = self._stored_boundary_v2(doc)
            if boundary.verification != "verified":
                # The previously proved historical entries survive, but the
                # unproven object states/revision cannot establish coverage.
                sources.append((doc.revision, boundary))
                untrusted_revisions.add(doc.revision)
                return
            trusted_revisions.add(doc.revision)
            if boundary is not doc.baseline_boundary:
                doc = doc.model_copy(update={"baseline_boundary": boundary})
            idx = build_index_v2(doc)
            snap = DeviceSnapshot(doc.device_sha256, tuple(doc.device_index))
            boundary = capture_boundary_from_model(
                doc, idx, resolve_mappings(doc, snap), evidence_revision=doc.revision,
            )
            sources.append((doc.revision, boundary))
            if recovery_witness and boundary.source_revision is not None:
                recovery_witness_revision = max(recovery_witness_revision, doc.revision)

        include(draft, comparable=not rebuilding)
        if not recovering_backup:
            _, prev = self._paths(directory)
            prev_raw = _regular_bytes(prev)
            if prev_raw is not None:
                try:
                    previous = self._read_draft(prev_raw, model_id, name=prev.name)
                except TopologyError:
                    # previous.json has no independent revision name. A valid
                    # current does not imply an unknown *higher* prior revision.
                    previous = None
                if isinstance(previous, DraftV2):
                    comparison = self._baseline_issue(
                        directory, prev_raw, previous, snapshot, file=prev.name, locked=locked
                    )
                    if comparison is _DISCOVERY_REQUIRED:
                        return _DISCOVERY_REQUIRED
                    include(previous, comparable=comparison is None, recovery_witness=rebuilding)

        scanned = self._scan_v2_releases(directory, model_id, snapshot, locked=locked)
        if scanned is _DISCOVERY_REQUIRED:
            return _DISCOVERY_REQUIRED
        verified_releases, damaged_releases = scanned
        untrusted_revisions.update(damaged_releases)
        for rel in verified_releases.values():
            # A validated release can testify for the specific lost revision.
            # Routine restore of an intact backup keeps its existing boundary source.
            witness = (rebuilding and rel.revision >= draft.revision) or (
                recovering_backup and counter is not None and rel.revision >= counter > draft.revision
            )
            include(rel, recovery_witness=witness)
        ledger = self._baseline_ledger(directory, flush=locked)
        untrusted_revisions.update(m.revision for m in ledger.values())
        if recovering_backup and counter is not None:
            untrusted_revisions.add(counter)

        highest_provable = max(trusted_revisions, default=0)
        uncovered = sorted(r for r in untrusted_revisions if r > highest_provable)
        # A persisted review_required marker is sticky across ordinary writes.
        # Only a strictly newer independently replayed release for the same
        # context can resolve it automatically during recovery.
        if unresolved_boundary and recovering_backup:
            unresolved_boundary = not any(
                rel.revision > draft.revision and rel.scope.context == draft.scope.context
                and rel.baseline_boundary.verification == "verified"
                for rel in verified_releases.values()
            )
        provable = not uncovered and not unresolved_boundary
        source_revision = max([recovery_witness_revision, *(b.source_revision or 0 for _, b in sources)])
        merged = merge_boundaries(
            [b for _, b in sorted(sources, key=lambda item: item[0])],
            context=draft.baseline_boundary.context if unresolved_boundary else draft.scope.context,
            as_of=draft.baseline_boundary.as_of if unresolved_boundary else draft.scope.as_of,
            source_revision=source_revision or None,
            verification="verified" if provable else "review_required",
        )
        work = draft.model_copy(deep=True)
        work.baseline_boundary = merged
        findings: list[IssueV2] = []
        if not provable and (
            not unresolved_boundary or draft.scope.context == merged.context
            or recovering_backup or rebuilding or any(r > draft.revision for r in uncovered)
        ):
            # No selected or confirmed expanding permission can originate from
            # an unproved history. Retain actual hard limits from trusted sources.
            clear_scope_v2(work.scope)
            for _, obj, _ in build_index_v2(work).by_key.values():
                obj.review_status = "draft"
            findings.append(issue_v2(
                "REVIEW_REQUIRED", "model", model_id, "/baseline_boundary/verification",
                f"Latest baseline cannot be proved (uncovered revisions={uncovered}, "
                f"highest trusted revision={highest_provable}, persisted review_required={unresolved_boundary}); "
                "scope cleared and objects demoted",
                "Verify current baseline restrictions or switch scope.context to re-review",
                reason="latest_baseline_unprovable",
            ))
        return work, findings, provable

    def _scan_v2_releases(
        self, directory: Path, model_id: str, snapshot: DeviceSnapshot, *, locked: bool
    ) -> tuple[dict[int, ReleaseV2], set[int]]:
        """Scan releases/*.json descending and replay each release independently."""
        verified: dict[int, ReleaseV2] = {}
        damaged: set[int] = set()
        releases_dir = _safe_child(directory, "releases")
        if not releases_dir.is_dir():
            return verified, damaged
        revs = sorted(
            (
                int(item.stem)
                for item in releases_dir.iterdir()
                if re.fullmatch(r"[1-9][0-9]*\.json", item.name)
            ),
            reverse=True,
        )
        for rev in revs:
            path = _safe_child(releases_dir, f"{rev}.json")
            try:
                raw = _regular_bytes(path)
                rel = self._check_release(raw, model_id, rev)
            except TopologyError:
                damaged.add(rev)
                continue
            if not isinstance(rel, ReleaseV2):
                damaged.add(rev)
                continue
            # Use the same byte identity ledger as draft/previous. In read
            # mode a new discovery requests locked re-read and durable retention.
            # A marker retention error is an I/O hard failure, not a replay miss.
            finding = self._baseline_issue(directory, raw, rel, snapshot,
                                           file=f"releases/{rev}.json", locked=locked)
            if finding is _DISCOVERY_REQUIRED:
                return _DISCOVERY_REQUIRED
            if finding is None:
                verified[rev] = rel
            else:
                damaged.add(rev)
        return verified, damaged

    def _apply_provable_boundary_to_recovered_v2(
        self,
        directory: Path,
        model_id: str,
        backup: DraftV2,
        snapshot: DeviceSnapshot,
        counter: int,
        *,
        current_damaged: bool,
        locked: bool,
    ) -> tuple[DraftV2, list[IssueV2], bool]:
        """Inherit latest provable baseline boundary or mark verification=review_required (Spec §5 & B1-12)."""
        history = self._v2_history_boundary(
            directory, backup, snapshot, locked=locked, recovering_backup=True,
            counter=counter if current_damaged else None,
        )
        if history is _DISCOVERY_REQUIRED:
            return _DISCOVERY_REQUIRED
        work, extra_issues, provable = history
        if not provable:
            return work, extra_issues, False

        # Provable: check if backup objects violate newer inherited restrictions from higher verified releases!
        work_idx = build_index_v2(work)
        work_res = resolve_mappings(work, snapshot)
        proposed: dict[str, set] = {}
        for edge in work.edges:
            if edge.route_status == "allowed":
                proposed[edge.edge_id] = set(PURPOSES)
            elif edge.route_status == "purpose_restricted":
                for p in PURPOSES:
                    if (edge.edge_id, p) in work_idx.purpose_permissions:
                        if work_idx.purpose_permissions[(edge.edge_id, p)][1].route_status == "allowed":
                            proposed.setdefault(edge.edge_id, set()).add(p)

        # Compute real confirmed storage exits on backup before evaluating boundary!
        from .validation_v2 import (
            _compute_per_purpose_decisions,
            _evaluate_storage_exits,
            object_effective_issues_v2,
        )
        work_selected = scope_all_keys(work.scope) if work.scope.purpose == "confirmed" else set()
        work_eff = {
            k
            for k, (_, obj, path) in work_idx.by_key.items()
            if not object_effective_issues_v2(k, obj, path, work_idx, work_res, work.scope)
        }
        work_pvc = {m.node_id: m for m in work.pvc_oven_modes}
        work_decs = _compute_per_purpose_decisions(work, work_idx, work_selected, work_eff, work_pvc)
        _, work_exit_nodes = _evaluate_storage_exits(
            work, work_idx, work_selected, work_eff, work_decs, proposed
        )
        b_eval = evaluate_boundary_v2(
            work,
            work_idx,
            work_res,
            proposed_edge_purposes=proposed,
            storage_exit_confirmed_nodes=work_exit_nodes,
            check_confirmed_only=False,
        )
        if b_eval.blocked_keys:
            for bk in sorted(b_eval.blocked_keys, key=object_key_order):
                if bk in work_idx.by_key:
                    work_idx.by_key[bk][1].review_status = "draft"
            if work.scope.purpose == "confirmed":
                retained = scope_all_keys(work.scope) - b_eval.blocked_keys
                changed = True
                while changed:
                    changed = False
                    for k in list(retained):
                        deps, _ = direct_scope_dependencies_v2(k, work_idx)
                        if not (deps <= retained):
                            retained.remove(k)
                            changed = True
                apply_keys_to_scope_v2(work.scope, retained)
            extra_issues.extend(
                it.model_copy(update={"severity": "review"}) for it in b_eval.issues
            )

        return work, extra_issues, True

    def _recoverable_input(self, directory, model_id, *, locked=False):
        target, previous = self._paths(directory)
        current_bytes = _regular_bytes(target)
        current_issues = ()
        previous_bytes = None
        try:
            draft = self._read_draft(current_bytes, model_id)
        except TopologyError as current_error:
            if any(entry.code == "VERSION_UNSUPPORTED" for entry in current_error.issues):
                raise TopologyError(self._file_issues(current_error, target.name)) from current_error
            current_issues = self._file_issues(current_error, target.name)
            previous_bytes = _regular_bytes(previous)
            try:
                draft = self._read_draft(previous_bytes, model_id, name=previous.name)
            except TopologyError as previous_error:
                raise TopologyError(
                    [*current_issues, *self._file_issues(previous_error, previous.name)],
                    files={"draft.json": current_error.issues, "previous.json": previous_error.issues},
                ) from previous_error

        # Read-only 1.0 check (after version/format checks!)
        if isinstance(draft, Draft):
            ro_err = _model_read_only_error(model_id)
            counter = 0
            try:
                counter = self._history(directory, model_id, locked=False)
            except TopologyError:
                pass
            snapshot = None
            try:
                snapshot = self._load_device()
            except TopologyError:
                pass
            preview = RecoveryPreview(
                model_id,
                _digest(current_bytes),
                _digest(previous_bytes),
                counter,
                snapshot.sha256 if snapshot else ("0" * 64),
                None,
                action="restore_backup" if current_issues else "rebuild_baseline",
                rebuild_preview=None,
                issues=(*current_issues, *ro_err.issues),
                read_only=True,
                provable_baseline=False,
            )
            return preview, (draft, current_bytes, snapshot, ro_err.issues[0], previous_bytes, True)

        if locked:
            self._baseline_ledger(directory, flush=True)
        snapshot = self._load_device()
        source = previous if current_issues else target
        raw = previous_bytes if current_issues else current_bytes
        finding = self._baseline_issue(
            directory, raw, draft, snapshot, file=source.name, locked=locked
        )
        if finding is _DISCOVERY_REQUIRED:
            return None, None
        if not current_issues and finding is None:
            raise error(
                "REVISION_CONFLICT",
                "/revision",
                "The current draft is intact",
                "Open the current draft before making changes",
                current_revision=draft.revision,
            )
        counter = self._history(directory, model_id, locked=locked)

        # Apply 2.0 latest provable baseline inheritance when restoring backup!
        extra_recovery_issues: list[IssueV2] = []
        provable = True
        adjusted_draft = draft
        if current_issues and finding is None:
            history = self._apply_provable_boundary_to_recovered_v2(
                directory,
                model_id,
                draft,
                snapshot,
                counter,
                current_damaged=True,
                locked=locked,
            )
            if history is _DISCOVERY_REQUIRED:
                return None, None
            adjusted_draft, extra_recovery_issues, provable = history
        elif not current_issues and isinstance(draft, DraftV2):
            history = self._v2_history_boundary(
                directory, draft, snapshot, locked=locked, rebuilding=True
            )
            if history is _DISCOVERY_REQUIRED:
                return None, None
            adjusted_draft, extra_recovery_issues, provable = history

        state = self._preview(adjusted_draft, directory, snapshot, incomparable=finding)
        if not current_issues:
            # Do not capture any confirmed state from the marked original while
            # constructing a rebuild preview. Only the trusted history supplies limits.
            state = replace(state, working_copy=state.working_copy.model_copy(
                update={"baseline_boundary": adjusted_draft.baseline_boundary}
            ))
        if extra_recovery_issues:
            state = replace(
                state,
                working_copy=adjusted_draft.model_copy(
                    update={
                        "device_sha256": snapshot.sha256,
                        "device_index": list(snapshot.rows),
                        "review_status": state.working_copy.review_status
                        if hasattr(state.working_copy, "review_status")
                        else None,
                    }
                )
                if False
                else state.working_copy.model_copy(
                    update={"baseline_boundary": adjusted_draft.baseline_boundary}
                ),
                issues=tuple(sorted_issues([*state.issues, *extra_recovery_issues])),
            )
        backup = state if current_issues else None
        rebuild = state if not current_issues else None
        action = "restore_backup" if current_issues else "rebuild_baseline"
        preview = RecoveryPreview(
            model_id,
            _digest(current_bytes),
            _digest(previous_bytes),
            counter,
            snapshot.sha256,
            backup,
            action=action,
            rebuild_preview=rebuild,
            issues=(*current_issues, *state.issues),
            read_only=False,
            provable_baseline=provable,
        )
        return preview, (adjusted_draft if current_issues else draft, current_bytes, snapshot, finding, previous_bytes, False)

    @staticmethod
    def _file_issues(exc, filename):
        return tuple(
            entry.model_copy(update={"path": pointer(filename) + entry.path}) for entry in exc.issues
        )

    def preview_recovery(self, model_id: str) -> RecoveryPreview:
        with _io_boundary():
            directory = self.model_directory(model_id)
            if not directory.is_dir():
                raise error(
                    "NOT_FOUND",
                    "/model_id",
                    "Model directory is unavailable",
                    "Select an existing model",
                )
            preview, _ = self._recoverable_input(directory, model_id)
            if preview is not None:
                return preview
            with self._locked(model_id):
                return self._recoverable_input(directory, model_id, locked=True)[0]

    def restore_draft(self, model_id: str, preview: RecoveryPreview) -> DraftState:
        if preview.read_only:
            raise _model_read_only_error(model_id)

        def verify(live):
            if live.read_only:
                raise _model_read_only_error(model_id)
            if preview.binding[:5] != live.binding[:5] or preview.binding[-1] != live.binding[-1]:
                raise error(
                    "REVISION_CONFLICT",
                    "/revision",
                    "Recovery inputs changed after preview",
                    "Preview the current draft and backup again",
                )
            if preview.device_sha256 != live.device_sha256:
                raise error(
                    "CONFIG_CHANGED",
                    "/device_sha256",
                    "Configuration changed after recovery preview",
                    "Preview the current draft and backup again",
                    expected_device_sha256=preview.device_sha256,
                    current_device_sha256=live.device_sha256,
                )

        return self.apply_recovery(model_id, verify)

    def apply_recovery(self, model_id: str, verify: Callable[[RecoveryPreview], None]) -> DraftState:
        """Verify recovery authorization against inputs reread under the model lock."""
        # Check device-source aliasing & 1.0 read-only BEFORE creating .write.lock in 1.0 directory!
        with _io_boundary():
            dir_ro = self.model_directory(model_id)
            self._protect_device_source(dir_ro)
            if dir_ro.is_dir():
                preview_ro, info_ro = self._recoverable_input(dir_ro, model_id, locked=False)
                if preview_ro is not None and preview_ro.read_only:
                    raise _model_read_only_error(model_id)

        with self._locked(model_id) as directory:
            live, (original, damaged, snapshot, finding, previous_bytes, is_v1) = self._recoverable_input(
                directory, model_id, locked=True
            )
            if is_v1 or live.read_only:
                raise _model_read_only_error(model_id)
            verify(live)
            if live.action == "rebuild_baseline":
                return self._rebuild(directory, original, damaged, live.counter, snapshot, finding)
            if finding is not None:
                raise TopologyError([finding])
            assert live.backup is not None
            work = live.backup.working_copy
            checked = validate_model(work, snapshot, background_root=self._background_directory(directory))
            if not checked.can_save:
                raise TopologyError(checked.issues)
            if damaged is not None:
                self._archive_draft(directory, damaged)
            self._commit_draft(
                directory,
                work,
                live.counter,
                snapshot,
                baseline=original,
                source_bytes=previous_bytes,
                source_file="previous.json",
            )
            final_state = self._preview(work, directory, snapshot)
            # Preserve any recovery-level REVIEW_REQUIRED diagnostics (e.g. unprovable baseline)
            extra_review = [
                it for it in live.issues if it.code == "REVIEW_REQUIRED" and getattr(it, "reason", None) == "latest_baseline_unprovable"
            ]
            if extra_review:
                final_state = replace(
                    final_state,
                    issues=tuple(sorted_issues([*final_state.issues, *extra_review])),
                )
            return final_state

    def _archive_draft(self, directory, raw):
        self._protect_device_source(directory)
        archive = _safe_child(directory, "damaged")
        archive.mkdir(exist_ok=True)
        copy = _safe_child(archive, f"{_digest(raw)}.json")
        if copy.exists():
            if _regular_bytes(copy) != raw:
                raise error(
                    "IO_FAILED",
                    "",
                    "An archived draft differs from its digest",
                    "Inspect the damaged draft archive before retrying",
                )
        else:
            with _staged_file(copy, raw) as temp:
                os.link(temp, copy)

    def _rebuild(self, directory, draft, raw, counter, snapshot, finding):
        work = self._reconcile_any(draft, draft, snapshot, incomparable=finding).working_copy
        history_issues = []
        if isinstance(work, DraftV2) and isinstance(draft, DraftV2):
            proved, history_issues, _ = self._v2_history_boundary(
                directory, draft, snapshot, locked=True, rebuilding=True
            )
            work.baseline_boundary = proved.baseline_boundary
        checked = validate_model(work, snapshot, background_root=self._background_directory(directory))
        if not checked.can_save:
            raise TopologyError(checked.issues)
        self._commit_draft(directory, work, counter, snapshot, previous=raw, rebuild=True)
        state = self._preview(work, directory, snapshot)
        return replace(state, resolved_issues=(finding,), issues=tuple(sorted_issues([*state.issues, *history_issues])))

    def _release_target(self, directory: Path, revision: int) -> Path:
        if type(revision) is not int or revision <= 0:
            raise error(
                "FORMAT_INVALID",
                "/revision",
                "Expected a positive revision",
                "Provide the revision number of the stored release",
            )
        return _safe_child(_safe_child(directory, "releases"), f"{revision}.json")

    def _publish_check(self, directory, draft, snapshot, finding, expected_device_sha256, *, history_issues=()):
        if finding is None:
            self._device_conflict(expected_device_sha256, snapshot, draft)
            self._device_conflict(draft.device_sha256, snapshot, draft)
        checked = validate_model(
            draft, snapshot, operation="publish", background_root=self._background_directory(directory)
        )
        target = self._release_target(directory, draft.revision)
        findings = [
            entry
            for entry in checked.issues
            if finding is None or entry.code not in {"BASELINE_MISSING", "CONFIG_CHANGED"}
        ]
        findings.extend(history_issues)
        if finding is not None:
            findings.append(upgrade_issue_to_v2(finding) if isinstance(draft, DraftV2) else finding)
        if target.exists():
            rel_exists_issues = self._release_exists(draft.revision).issues
            findings.extend(
                upgrade_issue_to_v2(it) if isinstance(draft, DraftV2) else it for it in rel_exists_issues
            )
        if isinstance(draft, Draft):
            findings.append(
                issue(
                    "MODEL_READ_ONLY",
                    "model",
                    draft.model_id,
                    "/schema_version",
                    "1.0 models are read-only; explicit 1.0 -> 2.0 upgrade is required before editing, confirming, recovering or republishing",
                    "Use preview_upgrade and apply_upgrade to create a writable 2.0 model",
                )
            )
        checklist = checked.checklist.model_copy(update={"issues": sorted_issues(findings)})
        can_publish = checked.can_publish and not any(
            entry.code in {"BASELINE_MISSING", "RELEASE_EXISTS", "MODEL_READ_ONLY"}
            for entry in checklist.issues
        )
        invalid = finding is not None or isinstance(draft, Draft)
        if isinstance(checked, ModelValidationV2):
            from .validation_v2 import _empty_permits

            return replace(
                checked,
                checklist=checklist,
                can_publish=can_publish,
                permits=_empty_permits() if invalid else checked.permits,
            )
        return replace(
            checked,
            checklist=checklist,
            can_publish=can_publish,
            permitted_node_ids=() if invalid else checked.permitted_node_ids,
            permitted_edge_ids=() if invalid else checked.permitted_edge_ids,
            edge_exclusions=None if invalid else checked.edge_exclusions,
        )

    def preview_publish(
        self, model_id: str, revision: int, *, expected_device_sha256: str
    ) -> tuple[ModelValidation | ModelValidationV2, str]:
        with _io_boundary():
            inspected = self.inspect_draft(model_id, expected_revision=revision)
            if inspected.baseline_issue is not None and inspected.baseline_issue.code != "BASELINE_MISSING":
                raise TopologyError([inspected.baseline_issue])
            if inspected.snapshot is None:
                raise TopologyError(list(inspected.device_issues), device_unavailable=True)
            directory = self.model_directory(model_id)
            draft_obj = inspected.original
            checked = self._publish_check(
                directory,
                draft_obj,
                inspected.snapshot,
                inspected.baseline_issue,
                expected_device_sha256,
                history_issues=inspected.history_issues,
            )
            return checked, inspected.snapshot.sha256

    @staticmethod
    def _release_exists(revision):
        return error(
            "RELEASE_EXISTS",
            "/revision",
            f"Release {revision} already exists",
            "Save a newer revision before publishing again",
        )

    def publish(
        self,
        model_id: str,
        revision: int,
        *,
        expected_device_sha256: str,
        check_background: Callable[[Draft | DraftV2], None] | None = None,
    ) -> Release | ReleaseV2:
        # Check device-source aliasing, version/format & 1.0 read-only BEFORE locking 1.0 directory!
        with _io_boundary():
            dir_ro = self.model_directory(model_id)
            self._protect_device_source(dir_ro)
            if dir_ro.is_dir():
                draft_file_ro, _ = self._paths(dir_ro)
                raw_ro = _regular_bytes(draft_file_ro)
                if raw_ro is not None:
                    stored_ro = self._read_draft(raw_ro, model_id)
                    if isinstance(stored_ro, Draft):
                        raise _model_read_only_error(model_id)

        with self._locked(model_id) as directory:
            target = self._release_target(directory, revision)
            draft_file, _ = self._paths(directory)
            raw = _regular_bytes(draft_file)
            draft = self._read_draft(raw, model_id)
            if isinstance(draft, Draft):
                raise _model_read_only_error(model_id)
            assert isinstance(draft, DraftV2)
            self._revision_conflict(revision, draft.revision)
            self._history(directory, model_id, locked=True)
            snapshot = self._load_device()
            finding = self._baseline_issue(
                directory, raw, draft, snapshot, file=draft_file.name, locked=True
            )
            history_issues = ()
            if finding is None:
                draft, history_issues, _ = self._v2_history_boundary(directory, draft, snapshot, locked=True)
            checked = self._publish_check(directory, draft, snapshot, finding, expected_device_sha256,
                                          history_issues=history_issues)
            assert isinstance(checked, ModelValidationV2)
            if not checked.can_publish or checked.resolution is None:
                raise TopologyError(
                    checked.issues,
                    expected_revision=revision,
                    current_revision=draft.revision,
                    expected_device_sha256=expected_device_sha256,
                    current_device_sha256=snapshot.sha256,
                )
            if check_background is not None:
                check_background(draft)
            release = build_release_v2_from_validation(draft, checked, _now())
            self._protect_device_source(directory)
            target.parent.mkdir(exist_ok=True)
            with _staged_file(target, encode_document(release)) as temp:
                self._check_release(temp.read_bytes(), model_id, revision)
                self._protect_device_source(directory)
                self._verify_commit_device(directory, snapshot, baseline=draft, source_bytes=raw)
                try:
                    os.link(temp, target)
                except FileExistsError as exc:
                    raise self._release_exists(revision) from exc
            return release

    def _check_release(self, data: bytes | None, model_id: str, revision: int) -> Release | ReleaseV2:
        if data is None:
            raise error(
                "NOT_FOUND",
                "/revision",
                "Requested release does not exist",
                "Select an existing release number",
            )
        model = parse_document(data)
        if not isinstance(model, (Release, ReleaseV2)) or model.model_id != model_id or model.revision != revision:
            raise error(
                "RELEASE_INCONSISTENT",
                "/revision",
                "Release identity differs from its location",
                "Use the published file matching the model and revision",
            )
        checked = validate_model(data, operation="replay")
        if not checked.can_publish:
            raise TopologyError(checked.issues)
        return model

    def load_release(self, model_id: str, revision: int) -> Release | ReleaseV2:
        return self.read_release(model_id, revision)[0]

    def read_release(self, model_id: str, revision: int) -> tuple[Release | ReleaseV2, bytes]:
        """Validate one immutable byte snapshot and return it with the parsed release."""
        with _io_boundary():
            directory = self.model_directory(model_id)
            target = self._release_target(directory, revision)
            data = _regular_bytes(target)
            release = self._check_release(data, model_id, revision)
            if isinstance(release, ReleaseV2):
                identity = _digest(data)
                # Flush persists pending markers before clearing them. Read in
                # the opposite order so the target cannot disappear between reads.
                with _pending_lock:
                    pending_marker = _pending_baselines.get(directory, {}).get(identity)
                marker = self._baseline_ledger(directory).get(identity) or pending_marker
                if marker is not None:
                    raise TopologyError([issue_v2(
                        "BASELINE_MISSING", "device", None, "/device_index",
                        f"Release bytes have an incomparable baseline marker ({marker.file}, revision {marker.revision})",
                        "Use an independently verified comparable release",
                        reason="same_config_different_index",
                    )])
            return release, data

    def preview_upgrade(
        self,
        *,
        source_model_id: str,
        source_kind: Literal["draft", "release"],
        source_revision: int,
        target_model_id: str,
        request_id: str | None = None,
    ) -> UpgradePreview:
        return _preview_upgrade(
            self,
            source_model_id=source_model_id,
            source_kind=source_kind,
            source_revision=source_revision,
            target_model_id=target_model_id,
            request_id=request_id,
        )

    def apply_upgrade(
        self,
        binding: UpgradeBinding | dict[str, Any],
        preview_sha256: str,
    ) -> UpgradeResult:
        return _apply_upgrade(self, binding, preview_sha256)
