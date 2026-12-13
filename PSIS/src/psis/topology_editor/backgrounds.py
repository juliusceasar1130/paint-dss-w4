"""Per-model raster assets. Model JSON contains only a relative reference."""

from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import warnings

from PIL import Image, UnidentifiedImageError

from psis.topology.model import Draft, background_path, issue
from psis.topology.storage import ModelStore, _safe_child, _staged_file

from .contracts import BackgroundUpload
from .errors import problem

MAX_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 40_000_000
_IMAGE_TYPES = {
    "PNG": ("image/png", "png"),
    "JPEG": ("image/jpeg", "jpg"),
}


def _missing():
    return problem(404, "BACKGROUND_MISSING", "/layout/background/path",
                   "The referenced background is unavailable", "Choose a local PNG or JPEG")


def _unsupported():
    return problem(415, "BACKGROUND_UNSUPPORTED", "/layout/background/path",
                   "The file is not a supported raster image", "Choose a readable PNG or JPEG")


def _too_large():
    return problem(413, "BACKGROUND_TOO_LARGE", "/layout/background/path",
                   "Background exceeds 20 MiB or 40 million pixels", "Use a smaller PNG or JPEG")


def _decode(data: bytes, media_type: str | None = None) -> tuple[str, str, int, int]:
    if len(data) > MAX_BYTES:
        raise _too_large()
    if media_type is not None and media_type not in {entry[0] for entry in _IMAGE_TYPES.values()}:
        raise _unsupported()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data), formats=tuple(_IMAGE_TYPES)) as image:
                raster_type = _IMAGE_TYPES.get(image.format)
                if raster_type is None:
                    raise _unsupported()
                width, height = image.size
                if width * height > MAX_PIXELS:
                    raise _too_large()
                actual_type, extension = raster_type
                if media_type is not None and actual_type != media_type:
                    raise _unsupported()
                image.verify()
            with Image.open(BytesIO(data), formats=tuple(_IMAGE_TYPES)) as image:
                image.load()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise _too_large() from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, TypeError) as exc:
        raise _unsupported() from exc
    return actual_type, extension, width, height


def _target(store: ModelStore, model_id: str, relative: str) -> Path:
    try:
        background_path(relative)
    except ValueError as exc:
        raise problem(422, "PATH_INVALID", "/layout/background/path",
                      "Background path is outside its controlled directory",
                      "Select a relative path inside this model's backgrounds") from exc
    target = _safe_child(store.model_directory(model_id), "backgrounds")
    for part in relative.replace("\\", "/").split("/"):
        target = _safe_child(target, part)
    source = store.device_config.resolve()
    if target == source or (target.is_file() and source.is_file() and target.samefile(source)):
        raise problem(422, "PATH_INVALID", "/layout/background/path",
                      "Background path overlaps the device source", "Choose a separate image")
    return target


def read_background(store: ModelStore, model_id: str, relative: str) -> tuple[bytes, str]:
    target = _target(store, model_id, relative)
    if target.is_dir():
        raise _missing()
    try:
        with target.open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError) as exc:
        raise _missing() from exc
    media_type, _, _, _ = _decode(data)
    return data, media_type


def background_issues(store: ModelStore, model: Draft):
    """Apply the same path and image rules to a stored or submitted reference."""
    from .errors import ApiError

    reference = model.layout.background
    if reference is None:
        return []
    try:
        read_background(store, model.model_id, reference.path)
    except ApiError as exc:
        if exc.status == 404:
            return []  # E1 reports the retained missing reference.
        if exc.status not in (413, 415):
            return exc.issues
        diagnostic = exc.issues[0]
        return [issue(diagnostic.code, "layout", None, diagnostic.path, diagnostic.message,
                      diagnostic.suggestion, severity="warning")]
    return []


def write_background(store: ModelStore, model_id: str, data: bytes, media_type: str) -> BackgroundUpload:
    _, extension, width, height = _decode(data, media_type)
    relative = f"uploads/{sha256(data).hexdigest()}.{extension}"
    target = _target(store, model_id, relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    target = _target(store, model_id, relative)
    if not target.exists():
        with _staged_file(target, data) as staged:
            try:
                # NTFS rename fails atomically if the destination exists.
                if os.name == "nt":
                    os.rename(staged, target)
                else:
                    os.link(staged, target)
            except FileExistsError:
                pass
    with _target(store, model_id, relative).open("rb") as stream:
        identical = stream.read(MAX_BYTES + 1) == data
    if not identical:
        raise problem(503, "IO_FAILED", "/layout/background/path",
                      "The existing upload does not match its content address",
                      "Check the model background directory")
    return BackgroundUpload(path=relative, width=width, height=height)
