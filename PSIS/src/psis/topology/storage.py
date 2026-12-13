"""Local atomic draft revisions, recovery and immutable releases."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import errno
from hashlib import sha256
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from time import monotonic, sleep
from typing import Iterable, Mapping

from .devices import DeviceSnapshot, load_device_index
from .model import (
    Draft, Issue, ObjectKind, Release, TopologyError, encode_document, error, issue,
    parse_document, sorted_issues,
)
from .review import DeviceComparison, compare_devices, reconcile_draft
from .structure import structural_issues
from .validation import validate_model


@dataclass(frozen=True)
class DraftState:
    working_copy: Draft
    revision: int
    device_sha256: str | None
    issues: tuple[Issue, ...]
    comparison: DeviceComparison | None = None


@dataclass(frozen=True)
class RecoveryPreview:
    model_id: str
    draft_sha256: str | None
    previous_sha256: str
    counter: int
    device_sha256: str
    backup: DraftState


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


_MODEL_FILES = ("draft.json", "previous.json", "revision.counter", ".write.lock")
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

    def _history(self, directory: Path, model_id: str, *, allow_initial: bool = False) -> int:
        counter = _safe_child(directory, "revision.counter")
        draft_file, previous_file = self._paths(directory)
        releases = _safe_child(directory, "releases")
        damages = _safe_child(directory, "damaged")
        filenames = [int(item.stem) for item in releases.iterdir()
                     if re.fullmatch(r"[1-9][0-9]*\.json", item.name)] if releases.is_dir() else []
        artifact_exists = bool(filenames) or draft_file.exists() or previous_file.exists() or (
            damages.is_dir() and any(damages.iterdir())
        )
        highest = max(filenames, default=0)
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
                    comparison=comparison,
                    working_copy=comparison.working_copy if comparison else None)

    def _verify_device(self, snapshot, baseline=None, work=None):
        self._device_conflict(snapshot.sha256, load_device_index(self.device_config), baseline, work)

    def _state(self, model, device, directory, comparison=None, extra=()):
        checked = validate_model(model, device, background_root=self._background_directory(directory))
        findings = [*checked.issues, *extra]
        if comparison is not None:
            findings.extend(comparison.issues)
        return DraftState(model, model.revision, device.sha256 if device else None,
                          tuple(sorted_issues(findings)), comparison)

    def _preview(self, draft, directory, snapshot) -> DraftState:
        comparison = compare_devices(draft, snapshot)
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

    def open_draft(self, model_id: str) -> DraftState:
        with _io_boundary():
            directory = self.model_directory(model_id)
            draft_file, _ = self._paths(directory)
            draft = self._read_draft(_regular_bytes(draft_file), model_id)
            try:
                snapshot = load_device_index(self.device_config)
            except TopologyError as exc:
                work = draft.model_copy(deep=True)
                work.scope.purpose = "candidate"
                work.scope.node_ids = []
                work.scope.edge_ids = []
                work.scope.mapping_ids = []
                return self._state(work, None, directory, extra=exc.issues)
            return self._preview(draft, directory, snapshot)

    def _revision_conflict(self, expected, current):
        if type(expected) is not int or expected != current:
            raise error("REVISION_CONFLICT", "/revision",
                        f"Expected revision {expected!r}; current revision {current}",
                        "Reload the current draft before retrying",
                        expected_revision=expected, current_revision=current)

    def _commit_draft(self, directory, model, counter, snapshot, *, baseline=None, previous=None):
        self._protect_device_source(directory)
        target, backup = self._paths(directory)
        model.revision = counter + 1
        model.updated_at = _now()
        _replace_bytes(_safe_child(directory, "revision.counter"), f"{model.revision}\n".encode("ascii"))
        with _staged_file(target, encode_document(model)) as temp:
            self._read_draft(temp.read_bytes(), model.model_id)
            self._protect_device_source(directory)
            if previous is not None:
                _replace_bytes(backup, previous)
            self._verify_device(snapshot, baseline, model)
            os.replace(temp, target)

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
            counter = self._history(directory, model_id, allow_initial=True)
            snapshot = load_device_index(self.device_config)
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
            counter = self._history(directory, model_id)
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
            snapshot = load_device_index(self.device_config)
            self._device_conflict(expected_device_sha256, snapshot, original, edited)
            comparison = reconcile_draft(original, edited, snapshot, confirm=confirm)
            if any(it.code == "BASELINE_MISSING" for it in comparison.issues) and not rebuild_baseline:
                raise TopologyError(list(comparison.issues), comparison=comparison)
            model = comparison.working_copy
            self._commit_draft(directory, model, counter, snapshot, baseline=original, previous=current_bytes)
            return self._state(model, snapshot, directory, comparison)

    def _recovery(self, directory, model_id):
        target, previous = self._paths(directory)
        current_bytes = _regular_bytes(target)
        try:
            self._read_draft(current_bytes, model_id)
        except TopologyError as current_error:
            if any(entry.code == "VERSION_UNSUPPORTED" for entry in current_error.issues):
                raise
            previous_bytes = _regular_bytes(previous)
            try:
                backup = self._read_draft(previous_bytes, model_id, name=previous.name)
            except TopologyError as previous_error:
                raise TopologyError(
                    current_error.issues + previous_error.issues,
                    files={"draft.json": current_error.issues, "previous.json": previous_error.issues},
                ) from previous_error
        else:
            raise error("REVISION_CONFLICT", "/revision", "The current draft is intact",
                        "Open the current draft before making changes")
        counter = self._history(directory, model_id)
        snapshot = load_device_index(self.device_config)
        return RecoveryPreview(model_id, _digest(current_bytes), _digest(previous_bytes),
                               counter, snapshot.sha256, self._preview(backup, directory, snapshot)), (
            backup, current_bytes, snapshot
        )

    def preview_recovery(self, model_id: str) -> RecoveryPreview:
        with _io_boundary():
            return self._recovery(self.model_directory(model_id), model_id)[0]

    def restore_draft(self, model_id: str, preview: RecoveryPreview) -> DraftState:
        with self._locked(model_id) as directory:
            live, (backup, damaged, snapshot) = self._recovery(directory, model_id)
            if (preview.model_id, preview.draft_sha256, preview.previous_sha256, preview.counter) != (
                live.model_id, live.draft_sha256, live.previous_sha256, live.counter
            ):
                raise error("REVISION_CONFLICT", "/revision", "Recovery inputs changed after preview",
                            "Preview the current draft and backup again", preview=live)
            self._device_conflict(preview.device_sha256, snapshot, backup)
            work = live.backup.working_copy
            checked = validate_model(work, snapshot, background_root=self._background_directory(directory))
            if not checked.can_save:
                raise TopologyError(checked.issues)
            if damaged is not None:
                self._protect_device_source(directory)
                archive = _safe_child(directory, "damaged")
                archive.mkdir(exist_ok=True)
                copy = _safe_child(archive, f"{live.draft_sha256}.json")
                if copy.exists():
                    if _regular_bytes(copy) != damaged:
                        raise error("IO_FAILED", "", "An archived draft differs from its digest",
                                    "Inspect the damaged draft archive before retrying")
                else:
                    with _staged_file(copy, damaged) as temp:
                        os.link(temp, copy)
            self._commit_draft(directory, work, live.counter, snapshot, baseline=backup)
            return self._state(work, snapshot, directory, live.backup.comparison)

    def _release_target(self, directory: Path, revision: int) -> Path:
        if type(revision) is not int or revision <= 0:
            raise error("FORMAT_INVALID", "/revision", "Expected a positive revision",
                        "Provide the revision number of the stored release")
        return _safe_child(_safe_child(directory, "releases"), f"{revision}.json")

    def publish(self, model_id: str, revision: int, *, expected_device_sha256: str) -> Release:
        with self._locked(model_id) as directory:
            target = self._release_target(directory, revision)
            draft_file, _ = self._paths(directory)
            draft = self._read_draft(_regular_bytes(draft_file), model_id)
            self._revision_conflict(revision, draft.revision)
            self._history(directory, model_id)
            snapshot = load_device_index(self.device_config)
            self._device_conflict(expected_device_sha256, snapshot, draft)
            self._device_conflict(draft.device_sha256, snapshot, draft)
            checked = validate_model(draft, snapshot, operation="publish",
                                     background_root=self._background_directory(directory))
            if not checked.can_publish or checked.resolution is None:
                raise TopologyError(checked.issues)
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
                self._verify_device(snapshot, draft)
                try:
                    os.link(temp, target)
                except FileExistsError as exc:
                    raise error("RELEASE_EXISTS", "/revision", f"Release {revision} already exists",
                                "Save a newer revision before publishing again") from exc
            return release

    def _check_release(self, data, model_id, revision) -> Release:
        if data is None:
            raise error("IO_FAILED", "/revision", "Requested release does not exist",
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
        with _io_boundary():
            target = self._release_target(self.model_directory(model_id), revision)
            return self._check_release(_regular_bytes(target), model_id, revision)
