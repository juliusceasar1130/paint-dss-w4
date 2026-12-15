"""Local atomic draft revisions, recovery and immutable releases."""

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
from typing import Annotated, Callable, Iterable, Literal, Mapping

from pydantic import Field, TypeAdapter

from .devices import DeviceSnapshot, load_device_index
from .model import (
    Digest, Draft, Issue, ObjectKind, Record, Release, TopologyError, encode_document, error,
    issue, parse_document, pointer, sorted_issues, strict_json,
)
from .review import DeviceComparison, reconcile_draft
from .structure import structural_issues
from .validation import ModelValidation, validate_model


@dataclass(frozen=True)
class DraftState:
    working_copy: Draft
    revision: int
    device_sha256: str | None
    issues: tuple[Issue, ...]
    comparison: DeviceComparison | None = None
    resolved_issues: tuple[Issue, ...] = ()


@dataclass(frozen=True)
class DraftInput:
    original: Draft
    snapshot: DeviceSnapshot | None
    baseline_issue: Issue | None = None
    device_issues: tuple[Issue, ...] = ()


class BaselineMarker(Record):
    revision: Annotated[int, Field(gt=0)]
    file: Literal["draft.json", "previous.json"]
    reason: Literal["same_config_different_index"]


_DIAGNOSTICS = "incomparable-baselines.json"
_LEDGER = TypeAdapter(Annotated[dict[Digest, BaselineMarker], Field(min_length=1)])
# Retain discoveries if storage fails, shared by stores in the same process.
# Persisted changes always hold the model lock. The in-memory fallback also
# covers a failure to acquire the model lock.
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
    issues: tuple[Issue, ...] = ()

    @property
    def binding(self) -> tuple:
        revision = self.rebuild_preview.revision if self.rebuild_preview is not None else None
        return (self.action, self.model_id, self.draft_sha256, self.previous_sha256,
                self.counter, self.device_sha256, revision)


def _digest(data: bytes | None) -> str | None:
    return None if data is None else sha256(data).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_child(parent: Path, name: str) -> Path:
    target = parent / name
    if target.is_symlink() or target.is_junction() or target.resolve() != target:
        raise error("PATH_INVALID", "", "Storage entry redirects outside its assigned path",
                    "Use regular files and directories under the model root", path_on_disk=str(target))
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


_MODEL_FILES = ("draft.json", "previous.json", "revision.counter", ".write.lock", _DIAGNOSTICS)
_VERSION_FILES = {"releases": r"[1-9][0-9]*\.json", "damaged": r"[0-9a-f]{64}\.json"}


class ModelStore:
    """A caller-controlled root and read-only source configuration, shared by local processes."""

    def __init__(self, root: str | Path, device_config: str | Path, *,
                 background_root: str | Path | None = None):
        self.root = Path(root).resolve()
        self.device_config = Path(device_config).absolute()
        self.background_root = Path(background_root).resolve() if background_root is not None else None

    def model_directory(self, model_id: str) -> Path:
        if not isinstance(model_id, str) or not model_id.strip():
            raise error("FORMAT_INVALID", "/model_id", "Expected a nonblank model ID",
                        "Supply the ID assigned at creation")
        if re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,119}", model_id) and not re.fullmatch(
            r"con|prn|aux|nul|com[0-9]|lpt[0-9]", model_id
        ):
            directory = model_id
        else:
            try:
                directory = "~" + sha256(model_id.encode("utf-8")).hexdigest()
            except UnicodeError as exc:
                raise error("FORMAT_INVALID", "/model_id", "Model ID is invalid Unicode",
                            "Assign a valid UTF-8 identifier") from exc
        return _safe_child(self.root, directory)

    def _background_directory(self, directory: Path) -> Path:
        if self.background_root is not None:
            return self.background_root
        return _safe_child(directory, "backgrounds")

    def _protect_device_source(self, directory: Path):
        def reject():
            raise error("PATH_INVALID", "/device_sha256",
                        "Device source overlaps a reserved model storage entry",
                        "Use a separate filename for the read-only device configuration")

        resolved = self.device_config.resolve()
        for source in (self.device_config, resolved):
            if not source.is_relative_to(directory):
                continue
            parts = source.relative_to(directory).parts
            if not parts:
                reject()
            first = os.path.normcase(parts[0])
            if first in _MODEL_FILES or (first in _VERSION_FILES and (
                len(parts) == 1 or re.fullmatch(_VERSION_FILES[first], os.path.normcase(parts[1]))
            )):
                reject()

        # Detect existing aliases even where normalizing the spelling cannot
        # distinguish two paths to the same file, such as hard links.
        if not resolved.is_file():
            return
        targets = [directory / name for name in _MODEL_FILES]
        for name, pattern in _VERSION_FILES.items():
            folder = directory / name
            if folder.is_dir():
                targets.extend(path for path in folder.iterdir()
                               if re.fullmatch(pattern, os.path.normcase(path.name)))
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
                raise error("BASELINE_MISSING", "", "Model directory is unavailable",
                            "Open an existing model or explicitly create a new one")
            with _write_lock(_safe_child(directory, ".write.lock")):
                self._protect_device_source(directory)
                yield directory

    def _read_draft(self, data: bytes | None, model_id: str, *, name: str = "draft.json") -> Draft:
        try:
            if data is None:
                raise error("BASELINE_MISSING", "", "Draft file is missing",
                            "Inspect a valid recovery preview or create a new model")
            draft = parse_document(data)
            if not isinstance(draft, Draft) or draft.model_id != model_id:
                raise error("FORMAT_INVALID", "/model_id", "Stored document type or ID does not match",
                            "Use the draft written for this model directory")
            findings = structural_issues(draft)
            if findings:
                raise TopologyError(findings)
            return draft
        except TopologyError as exc:
            findings = list(exc.issues)
            if any(item.path.startswith(("/device_index", "/device_sha256")) for item in findings):
                findings.append(issue("BASELINE_MISSING", "device", None, "/device_index",
                                      "Stored device baseline cannot be compared",
                                      "Recover a draft with a usable device baseline"))
            raise TopologyError(findings, file=name) from exc

    def _paths(self, directory):
        return _safe_child(directory, "draft.json"), _safe_child(directory, "previous.json")

    @staticmethod
    def _incomparable(draft, snapshot):
        return (snapshot is not None and draft.device_sha256 == snapshot.sha256
                and tuple(draft.device_index) != snapshot.rows)

    def _baseline_issue(self, directory, raw, draft, snapshot, *, file, locked=False):
        """Identify a stored original by its exact bytes, irrespective of its current role."""
        identity = _digest(raw)
        if self._incomparable(draft, snapshot):
            self._remember_baseline(directory, identity, draft.revision, file)
        with _pending_lock:
            pending = bool(_pending_baselines.get(directory))
        if pending and not locked:
            return _DISCOVERY_REQUIRED
        ledger = self._baseline_ledger(directory, flush=locked)
        marker = ledger.get(identity)
        if marker is None:
            return None
        return issue("BASELINE_MISSING", "device", None, "/device_index",
                     f"Identical configuration bytes disagreed with this stored index "
                     f"(found in {marker.file}, revision {marker.revision})",
                     "Rebuild a pending draft or recover a usable backup")

    @staticmethod
    def _remember_baseline(directory, identity, revision, file):
        with _pending_lock:
            pending = _pending_baselines.setdefault(directory, {})
            pending.setdefault(identity, BaselineMarker(
                revision=revision, file=file, reason="same_config_different_index",
            ))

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
            raise error("IO_FAILED", pointer(_DIAGNOSTICS),
                        "The stored baseline diagnostic cannot be read or retained",
                        "Check the model diagnostic file and storage permissions") from exc

    def _history(self, directory: Path, model_id: str, *, allow_initial: bool = False,
                 locked: bool = False) -> int:
        counter = _safe_child(directory, "revision.counter")
        draft_file, previous_file = self._paths(directory)
        releases = _safe_child(directory, "releases")
        damages = _safe_child(directory, "damaged")
        filenames = [int(item.stem) for item in releases.iterdir()
                     if re.fullmatch(r"[1-9][0-9]*\.json", item.name)] if releases.is_dir() else []
        ledger = self._baseline_ledger(directory, flush=locked)
        artifact_exists = bool(filenames or ledger) or draft_file.exists() or previous_file.exists() or (
            damages.is_dir() and any(damages.iterdir())
        )
        highest = max([*filenames, *(marker.revision for marker in ledger.values())], default=0)
        for path in (draft_file, previous_file):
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
            raise error("BASELINE_MISSING", "/revision", "Revision counter is missing or damaged",
                        "Restore a reliable monotonic counter record")
        try:
            number = int(raw)
        except ValueError as exc:
            raise error("BASELINE_MISSING", "/revision", "Revision counter is unusable",
                        "Restore a reliable monotonic counter record") from exc
        if number < highest:
            raise error("BASELINE_MISSING", "/revision",
                        f"Revision counter {number} precedes verified revision {highest}",
                        "Restore a reliable monotonic counter record")
        return number

    def _device_conflict(self, expected, current, baseline=None, working=None):
        if expected == current.sha256:
            return
        comparison = None
        if baseline is not None:
            comparison = reconcile_draft(baseline, working or baseline, current)
        raise error("CONFIG_CHANGED", "/device_sha256",
                    "Current device configuration differs from the observed digest",
                    "Inspect the new configuration and resubmit the pending working copy",
                    expected_device_sha256=expected, current_device_sha256=current.sha256,
                    current_snapshot=current,
                    comparison=comparison,
                    working_copy=comparison.working_copy if comparison else None)

    def _verify_device(self, snapshot, baseline=None, work=None):
        self._device_conflict(snapshot.sha256, self._load_device(), baseline, work)

    def _load_device(self):
        try:
            return load_device_index(self.device_config)
        except TopologyError as exc:
            raise TopologyError(exc.issues, device_unavailable=True) from exc

    def _verify_commit_device(self, directory, snapshot, *, baseline=None, work=None,
                              source_bytes=None, source_file="draft.json"):
        if baseline is None:
            self._baseline_ledger(directory, flush=True)
        else:
            finding = self._baseline_issue(directory, source_bytes, baseline, snapshot,
                                           file=source_file, locked=True)
            if finding is not None:
                raise TopologyError([finding])
        try:
            self._verify_device(snapshot, baseline, work)
        except TopologyError as exc:
            latest = exc.details.get("current_snapshot")
            if latest is not None and baseline is not None:
                finding = self._baseline_issue(directory, source_bytes, baseline, latest,
                                               file=source_file, locked=True)
                if finding is not None:
                    # Never return a retryable working copy derived from a marked original.
                    raise TopologyError([finding], expected_device_sha256=snapshot.sha256,
                                        current_device_sha256=latest.sha256) from exc
            raise

    def _state(self, model, device, directory, comparison=None, extra=(), resolved=()):
        checked = validate_model(model, device, background_root=self._background_directory(directory))
        findings = [*checked.issues, *extra]
        if comparison is not None:
            findings.extend(comparison.issues)
        return DraftState(model, model.revision, device.sha256 if device else None,
                          tuple(sorted_issues(findings)), comparison, tuple(resolved))

    def _preview(self, draft, directory, snapshot, *, incomparable=None) -> DraftState:
        comparison = reconcile_draft(draft, draft, snapshot, incomparable=incomparable)
        return self._state(comparison.working_copy, snapshot, directory, comparison)

    def read_stored_draft(self, model_id: str, *, check_history: bool = False) -> Draft:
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
        if expected_revision is not None:
            self._revision_conflict(expected_revision, draft.revision)
            self._history(directory, model_id, locked=locked)
        snapshot, device_issues = None, ()
        try:
            snapshot = self._load_device()
        except TopologyError as exc:
            device_issues = tuple(exc.issues)
        try:
            finding = self._baseline_issue(directory, raw, draft, snapshot,
                                           file=draft_file.name, locked=locked)
        except TopologyError as exc:
            finding = exc.issues[0]
        inspected = DraftInput(draft, snapshot, device_issues=device_issues)
        return finding, inspected

    def inspect_draft(self, model_id: str, *, expected_revision: int | None = None) -> DraftInput:
        """Read original draft and one device snapshot, and gate their use with the ledger."""
        with _io_boundary():
            directory = self.model_directory(model_id)
            finding, inspected = self._inspect(model_id, directory, expected_revision)
            # The clean path needs no lock file. Only a possible discovery or
            # pending ledger write requires a locked reread.
            if finding is _DISCOVERY_REQUIRED:
                rereading = False
                try:
                    with self._locked(model_id):
                        # Preserve the already verified bytes' identity before any live input
                        # can fail or switch roles during the locked reread.
                        self._baseline_ledger(directory, flush=True)
                        rereading = True
                        finding, inspected = self._inspect(model_id, directory, expected_revision, locked=True)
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
                return self._preview(draft, directory, snapshot, incomparable=finding)
            work = draft.model_copy(deep=True)
            work.scope.purpose = "candidate"
            work.scope.node_ids = []
            work.scope.edge_ids = []
            work.scope.mapping_ids = []
            extra = [*inspected.device_issues, *([finding] if finding else [])]
            return self._state(work, None, directory, extra=extra)

    def _revision_conflict(self, expected, current):
        if type(expected) is not int or expected != current:
            raise error("REVISION_CONFLICT", "/revision",
                        f"Expected revision {expected!r}; current revision {current}",
                        "Reload the current draft before retrying",
                        expected_revision=expected, current_revision=current)

    def _commit_draft(self, directory, model, counter, snapshot, *, baseline=None, previous=None,
                      source_bytes=None, source_file="draft.json", rebuild=False):
        self._protect_device_source(directory)
        target, backup = self._paths(directory)
        model.revision = counter + 1
        model.updated_at = _now()
        _replace_bytes(_safe_child(directory, "revision.counter"), f"{model.revision}\n".encode("ascii"))
        with _staged_file(target, encode_document(model)) as temp:
            self._read_draft(temp.read_bytes(), model.model_id)
            self._protect_device_source(directory)
            if rebuild:
                self._commit_rebuilt_draft(directory, model, target, backup, temp, previous, snapshot)
                return
            if previous is not None:
                _replace_bytes(backup, previous)
            self._verify_commit_device(directory, snapshot, baseline=baseline, work=model,
                                       source_bytes=source_bytes, source_file=source_file)
            os.replace(temp, target)

    def _commit_rebuilt_draft(self, directory, model, target, backup, staged, marked, snapshot):
        # The existing backup may be the only recoverable copy until the new draft lands.
        # Keep the marked bytes available if interrupted between installing the two files.
        self._archive_draft(directory, marked)
        with _staged_file(backup, marked) as previous:
            self._verify_commit_device(directory, snapshot, work=model)
            os.replace(staged, target)
            try:
                os.replace(previous, backup)
            except OSError:
                # The backup is still intact. Restore the original current draft from staging.
                os.replace(previous, target)
                raise

    def create_draft(self, model_id: str, name: str, *, context: str, as_of: str,
                     expected_revision: int = 0, expected_device_sha256: str) -> DraftState:
        with self._locked(model_id, create=True) as directory:
            target, previous = self._paths(directory)
            releases = _safe_child(directory, "releases")
            damages = _safe_child(directory, "damaged")
            if target.exists() or previous.exists() or (releases.is_dir() and any(releases.iterdir())) or (
                damages.is_dir() and any(damages.iterdir())
            ):
                raise error("REVISION_CONFLICT", "/model_id", "Model ID already has a stored history",
                            "Open the existing model or use a newly allocated ID")
            self._revision_conflict(expected_revision, 0)
            counter = self._history(directory, model_id, allow_initial=True, locked=True)
            snapshot = self._load_device()
            self._device_conflict(expected_device_sha256, snapshot)
            model = parse_document(dict(
                schema_version="1.0", document_type="draft", model_id=model_id, name=name,
                revision=counter + 1, updated_at=_now(), device_sha256=snapshot.sha256,
                device_index=[row.model_dump() for row in snapshot.rows],
                nodes=[], edges=[], groups=[], mappings=[], excluded_keys=[],
                scope=dict(purpose="candidate", context=context, as_of=as_of,
                           node_ids=[], edge_ids=[], mapping_ids=[]),
                baseline=dict(pre_start_ids=[], spray_ids=[], stopped_spray_ids=[], conditional_edge_ids=[]),
                layout=dict(nodes={}, groups={}, viewport=dict(x=0, y=0, zoom=1), background=None),
            ))
            self._commit_draft(directory, model, counter, snapshot)
            return self._state(model, snapshot, directory)

    def save_draft(self, model_id: str, working_copy: Draft | dict | bytes, *, expected_revision: int,
                   expected_device_sha256: str,
                   confirm: Mapping[ObjectKind, Iterable[str]] | None = None,
                   rebuild_baseline: bool = False) -> DraftState:
        with self._locked(model_id) as directory:
            target, _ = self._paths(directory)
            current_bytes = _regular_bytes(target)
            original = self._read_draft(current_bytes, model_id)
            self._revision_conflict(expected_revision, original.revision)
            counter = self._history(directory, model_id, locked=True)
            snapshot = self._load_device()
            finding = self._baseline_issue(directory, current_bytes, original, snapshot,
                                           file=target.name, locked=True)
            if rebuild_baseline:
                self._device_conflict(expected_device_sha256, snapshot)
                if finding is None:
                    raise error("REVISION_CONFLICT", "/revision", "The stored baseline is comparable",
                                "Reopen the current draft")
                return self._rebuild(directory, original, current_bytes, counter, snapshot, finding)
            if finding is not None:
                comparison = reconcile_draft(original, original, snapshot, incomparable=finding)
                raise TopologyError([finding], comparison=comparison,
                                    expected_revision=expected_revision, current_revision=original.revision,
                                    expected_device_sha256=expected_device_sha256,
                                    current_device_sha256=snapshot.sha256)
            edited = parse_document(working_copy)
            if not isinstance(edited, Draft) or edited.model_id != model_id:
                raise error("FORMAT_INVALID", "/model_id", "Working copy type or identity changed",
                            "Save a working copy for this model ID")
            self._revision_conflict(edited.revision, original.revision)
            # The editor's copied source index is never used to decide which reviews survive.
            edited.device_sha256 = original.device_sha256
            edited.device_index = list(original.device_index)
            checked = validate_model(edited, background_root=self._background_directory(directory))
            if not checked.can_save:
                raise TopologyError(checked.issues)
            self._device_conflict(expected_device_sha256, snapshot, original, edited)
            comparison = reconcile_draft(original, edited, snapshot, confirm=confirm)
            model = comparison.working_copy
            self._commit_draft(directory, model, counter, snapshot, baseline=original,
                               previous=current_bytes, source_bytes=current_bytes)
            return self._state(model, snapshot, directory, comparison)

    def _recoverable_input(self, directory, model_id, *, locked=False):
        if locked:
            self._baseline_ledger(directory, flush=True)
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
        snapshot = self._load_device()
        source = previous if current_issues else target
        raw = previous_bytes if current_issues else current_bytes
        finding = self._baseline_issue(directory, raw, draft, snapshot, file=source.name,
                                       locked=locked)
        if finding is _DISCOVERY_REQUIRED:
            return None, None
        if not current_issues and finding is None:
            raise error("REVISION_CONFLICT", "/revision", "The current draft is intact",
                        "Open the current draft before making changes", current_revision=draft.revision)
        counter = self._history(directory, model_id, locked=locked)
        state = self._preview(draft, directory, snapshot, incomparable=finding)
        backup = state if current_issues else None
        rebuild = state if not current_issues else None
        action = "restore_backup" if current_issues else "rebuild_baseline"
        preview = RecoveryPreview(
            model_id, _digest(current_bytes), _digest(previous_bytes), counter, snapshot.sha256,
            backup, action=action, rebuild_preview=rebuild, issues=(*current_issues, *state.issues),
        )
        return preview, (draft, current_bytes, snapshot, finding, previous_bytes)

    @staticmethod
    def _file_issues(exc, filename):
        return tuple(entry.model_copy(update={"path": pointer(filename) + entry.path})
                     for entry in exc.issues)

    def preview_recovery(self, model_id: str) -> RecoveryPreview:
        with _io_boundary():
            directory = self.model_directory(model_id)
            if not directory.is_dir():
                raise error("NOT_FOUND", "/model_id", "Model directory is unavailable",
                            "Select an existing model")
            preview, _ = self._recoverable_input(directory, model_id)
            if preview is not None:
                return preview
            with self._locked(model_id):
                return self._recoverable_input(directory, model_id, locked=True)[0]

    def restore_draft(self, model_id: str, preview: RecoveryPreview) -> DraftState:
        def verify(live):
            if preview.binding[:5] != live.binding[:5] or preview.binding[-1] != live.binding[-1]:
                raise error("REVISION_CONFLICT", "/revision", "Recovery inputs changed after preview",
                            "Preview the current draft and backup again")
            if preview.device_sha256 != live.device_sha256:
                raise error("CONFIG_CHANGED", "/device_sha256", "Configuration changed after recovery preview",
                            "Preview the current draft and backup again",
                            expected_device_sha256=preview.device_sha256,
                            current_device_sha256=live.device_sha256)
        return self.apply_recovery(model_id, verify)

    def apply_recovery(self, model_id: str, verify: Callable[[RecoveryPreview], None]) -> DraftState:
        """Verify recovery authorization against inputs reread under the model lock."""
        with self._locked(model_id) as directory:
            live, (original, damaged, snapshot, finding, previous_bytes) = self._recoverable_input(
                directory, model_id, locked=True
            )
            verify(live)
            if live.action == "rebuild_baseline":
                return self._rebuild(directory, original, damaged, live.counter, snapshot, finding)
            if finding is not None:
                raise TopologyError([finding])
            work = live.backup.working_copy
            checked = validate_model(work, snapshot, background_root=self._background_directory(directory))
            if not checked.can_save:
                raise TopologyError(checked.issues)
            if damaged is not None:
                self._archive_draft(directory, damaged)
            self._commit_draft(directory, work, live.counter, snapshot, baseline=original,
                               source_bytes=previous_bytes, source_file="previous.json")
            return self._preview(work, directory, snapshot)

    def _archive_draft(self, directory, raw):
        self._protect_device_source(directory)
        archive = _safe_child(directory, "damaged")
        archive.mkdir(exist_ok=True)
        copy = _safe_child(archive, f"{_digest(raw)}.json")
        if copy.exists():
            if _regular_bytes(copy) != raw:
                raise error("IO_FAILED", "", "An archived draft differs from its digest",
                            "Inspect the damaged draft archive before retrying")
        else:
            with _staged_file(copy, raw) as temp:
                os.link(temp, copy)

    def _rebuild(self, directory, draft, raw, counter, snapshot, finding):
        work = reconcile_draft(draft, draft, snapshot, incomparable=finding).working_copy
        checked = validate_model(work, snapshot, background_root=self._background_directory(directory))
        if not checked.can_save:
            raise TopologyError(checked.issues)
        self._commit_draft(directory, work, counter, snapshot, previous=raw, rebuild=True)
        return replace(self._preview(work, directory, snapshot), resolved_issues=(finding,))

    def _release_target(self, directory: Path, revision: int) -> Path:
        if type(revision) is not int or revision <= 0:
            raise error("FORMAT_INVALID", "/revision", "Expected a positive revision",
                        "Provide the revision number of the stored release")
        return _safe_child(_safe_child(directory, "releases"), f"{revision}.json")

    def _publish_check(self, directory, draft, snapshot, finding, expected_device_sha256):
        if finding is None:
            self._device_conflict(expected_device_sha256, snapshot, draft)
            self._device_conflict(draft.device_sha256, snapshot, draft)
        checked = validate_model(draft, snapshot, operation="publish",
                                 background_root=self._background_directory(directory))
        target = self._release_target(directory, draft.revision)
        findings = [entry for entry in checked.issues if finding is None or
                    entry.code not in {"BASELINE_MISSING", "CONFIG_CHANGED"}]
        if finding is not None:
            findings.append(finding)
        if target.exists():
            findings.extend(self._release_exists(draft.revision).issues)
        checklist = checked.checklist.model_copy(update={"issues": sorted_issues(findings)})
        can_publish = checked.can_publish and not any(
            entry.code in {"BASELINE_MISSING", "RELEASE_EXISTS"} for entry in checklist.issues
        )
        invalid = finding is not None
        return replace(checked, checklist=checklist, can_publish=can_publish,
                       permitted_node_ids=() if invalid else checked.permitted_node_ids,
                       permitted_edge_ids=() if invalid else checked.permitted_edge_ids,
                       edge_exclusions=None if invalid else checked.edge_exclusions)

    def preview_publish(self, model_id: str, revision: int, *,
                        expected_device_sha256: str) -> tuple[ModelValidation, str]:
        with _io_boundary():
            inspected = self.inspect_draft(model_id, expected_revision=revision)
            if inspected.baseline_issue is not None and inspected.baseline_issue.code != "BASELINE_MISSING":
                raise TopologyError([inspected.baseline_issue])
            if inspected.snapshot is None:
                raise TopologyError(list(inspected.device_issues), device_unavailable=True)
            checked = self._publish_check(self.model_directory(model_id), inspected.original,
                                          inspected.snapshot, inspected.baseline_issue, expected_device_sha256)
            return checked, inspected.snapshot.sha256

    @staticmethod
    def _release_exists(revision):
        return error("RELEASE_EXISTS", "/revision", f"Release {revision} already exists",
                     "Save a newer revision before publishing again")

    def publish(self, model_id: str, revision: int, *, expected_device_sha256: str,
                check_background: Callable[[Draft], None] | None = None) -> Release:
        with self._locked(model_id) as directory:
            target = self._release_target(directory, revision)
            draft_file, _ = self._paths(directory)
            raw = _regular_bytes(draft_file)
            draft = self._read_draft(raw, model_id)
            self._revision_conflict(revision, draft.revision)
            self._history(directory, model_id, locked=True)
            snapshot = self._load_device()
            finding = self._baseline_issue(directory, raw, draft, snapshot, file=draft_file.name, locked=True)
            checked = self._publish_check(directory, draft, snapshot, finding, expected_device_sha256)
            if not checked.can_publish or checked.resolution is None:
                raise TopologyError(checked.issues, expected_revision=revision,
                                    current_revision=draft.revision,
                                    expected_device_sha256=expected_device_sha256,
                                    current_device_sha256=snapshot.sha256)
            if check_background is not None:
                check_background(draft)
            published = draft.model_dump()
            published.update(document_type="release", published_at=_now(),
                             checklist=checked.checklist.model_dump())
            for mapping in published["mappings"]:
                keys = checked.resolution.mapping_keys[mapping["mapping_id"]]
                mapping["resolved_keys"] = [key.model_dump() for key in keys]
            release = parse_document(published)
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

    def _check_release(self, data, model_id, revision) -> Release:
        if data is None:
            raise error("NOT_FOUND", "/revision", "Requested release does not exist",
                        "Select an existing release number")
        model = parse_document(data)
        if not isinstance(model, Release) or model.model_id != model_id or model.revision != revision:
            raise error("RELEASE_INCONSISTENT", "/revision", "Release identity differs from its location",
                        "Use the published file matching the model and revision")
        checked = validate_model(model, operation="replay")
        if not checked.can_publish:
            raise TopologyError(checked.issues)
        return model

    def load_release(self, model_id: str, revision: int) -> Release:
        return self.read_release(model_id, revision)[0]

    def read_release(self, model_id: str, revision: int) -> tuple[Release, bytes]:
        """Validate one immutable byte snapshot and return it with the parsed release."""
        with _io_boundary():
            target = self._release_target(self.model_directory(model_id), revision)
            data = _regular_bytes(target)
            return self._check_release(data, model_id, revision), data
