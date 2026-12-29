"""Loopback ASGI service for drafts, the device index and built editor assets."""

from importlib.resources import files
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.exceptions import HTTPException

from psis.topology import ModelStore, TopologyError
from psis.topology.model import Draft, Nonblank, Release, pointer, strict_json
from psis.topology.model_v2 import DraftV2, ReleaseV2, UpgradeBinding
from psis.topology.storage import _model_read_only_error

from . import catalog_source, contracts as api, service
from .backgrounds import MAX_BYTES, read_background, write_background
from .errors import ApiError, problem, topology_error


Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=200)]
Digest = Annotated[str, Query(pattern=r"^[a-f0-9]{64}$")]
QueryString = Annotated[str, Query(min_length=1)]
ModelId = Annotated[Nonblank, Query()]
Revision = Annotated[int, Query(gt=0)]
_MODEL_BYTES = 64 * 1024 * 1024
_ERROR_RESPONSES = {status: {"model": api.ErrorState} for status in (403, 404, 409, 413, 415, 422, 503)}


async def _bytes(request: Request, maximum: int) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > maximum:
            raise problem(413, "BODY_TOO_LARGE", "", "Request exceeds the size limit",
                          "Use a smaller request")
        data.extend(chunk)
    return bytes(data)


def _media_type(request: Request) -> str:
    return request.headers.get("content-type", "").split(";", 1)[0].strip().lower()


def _body_dependency(model):
    async def parse(request: Request):
        if _media_type(request) != "application/json":
            raise problem(415, "MEDIA_UNSUPPORTED", "", "Expected application/json",
                          "Send the request as UTF-8 JSON")
        data = await _bytes(request, _MODEL_BYTES)
        try:
            raw = strict_json(data)
        except (ValueError, RecursionError) as exc:
            raise problem(422, "JSON_INVALID", "",
                          "Provide strict UTF-8 JSON without duplicate keys or non-finite numbers",
                          "Correct the JSON request body") from exc
        try:
            return model.model_validate(raw)
        except ValidationError as exc:
            raise ApiError(422, [_field_issue(entry, "body") for entry in exc.errors()]) from exc
    return parse


async def _image_payload(request: Request):
    media_type = _media_type(request)
    if media_type not in {"image/png", "image/jpeg"}:
        raise problem(415, "BACKGROUND_UNSUPPORTED", "/layout/background/path",
                      "The file is not a supported raster image", "Choose a readable PNG or JPEG")
    return await _bytes(request, MAX_BYTES), media_type


_UNION_LOC_NOISE = frozenset({
    "PlainObjectKey",
    "PurposePermissionKey",
    "VersionedObjectKey",
    "purpose_permission",
    "node",
    "edge",
    "mapping",
    "capability",
    "production_section",
    "baseline_role",
    "production_relation",
    "pvc_oven_mode",
    "rule_applicability",
    "rule",
    "catalog",
    "resource",
    "list[tagged-union[PlainObjectKey,PurposePermissionKey,VersionedObjectKey]]",
})


def _field_issue(entry, boundary):
    parts = list(entry["loc"])
    if parts and parts[0] == boundary:
        parts = parts[1:]
    # Strip Pydantic discriminated-union variant tags inserted after array indices (e.g. confirm_keys/0/purpose_permission/purpose)
    cleaned = []
    for i, part in enumerate(parts):
        if (
            isinstance(part, str)
            and part in _UNION_LOC_NOISE
            and i > 0
            and isinstance(parts[i - 1], int)
        ):
            continue
        cleaned.append(part)
    return problem(422, "FORMAT_INVALID", pointer(*cleaned), "Invalid request field",
                   "Correct the request field").issues[0]


def _json_schema(model):
    return {"requestBody": {"required": True, "content": {
        "application/json": {"schema": {"$ref": f"#/components/schemas/{model.__name__}"}}
    }}}


def create_app(model_root: str | Path, device_config: str | Path, *, port: int = 8765,
               static_root: Path | None = None,
               plc_names: str | Path | None = None) -> FastAPI:
    store = ModelStore(model_root, device_config)
    names_path = plc_names
    recovery_tokens = service.RecoveryTokens()
    static_root = Path(static_root) if static_root is not None else Path(str(
        files("psis.topology_editor").joinpath("static")
    ))
    host = f"127.0.0.1:{port}"
    origin = f"http://{host}"
    app = FastAPI(title="PSIS Process Model Editor", version="1", docs_url=None, redoc_url=None,
                  redirect_slashes=False)
    openapi = app.openapi

    def typed_openapi():
        schema = openapi()
        definitions = schema["components"]["schemas"]
        for doc_model in (Draft, DraftV2, Release, ReleaseV2):
            doc_def = doc_model.model_json_schema(ref_template="#/components/schemas/{model}")
            definitions.update(doc_def.pop("$defs", {}))
            definitions[doc_model.__name__] = doc_def
        binding_def = UpgradeBinding.model_json_schema(ref_template="#/components/schemas/{model}")
        definitions.update(binding_def.pop("$defs", {}))
        definitions["UpgradeBinding"] = binding_def
        for model in (
            api.CreateModel,
            api.CatalogPreviewRequest,
            api.RulePreviewRequest,
            api.EditModel,
            api.SaveModel,
            api.RecoveryRequest,
            api.ExportRequest,
            api.UpgradePreviewRequest,
            api.UpgradeApplyRequest,
        ):
            definition = model.model_json_schema(ref_template="#/components/schemas/{model}")
            definitions.update(definition.pop("$defs", {}))
            if issubclass(model, api.EditModel):
                definition["properties"]["working_copy"] = {
                    "anyOf": [
                        {"$ref": "#/components/schemas/DraftV2"},
                        {"$ref": "#/components/schemas/Draft"},
                        {"type": "null"},
                    ],
                    "default": None,
                }
            definitions[model.__name__] = definition
        if "UpgradeApplyRequest" in definitions:
            definitions["UpgradeApplyRequest"]["properties"]["binding"] = {
                "$ref": "#/components/schemas/UpgradeBinding"
            }
        return schema

    app.openapi = typed_openapi

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        if request.headers.getlist("host") != [host]:
            return problem(403, "ORIGIN_FORBIDDEN", "", "Invalid local Host",
                           "Open the editor at the loopback address printed at startup").response()
        if request.method not in ("GET", "HEAD") and (
            request.headers.getlist("origin") != [origin]
            or request.headers.getlist("x-psis-editor") != ["1"]
        ):
            return problem(403, "ORIGIN_FORBIDDEN", "", "Write requires the same local origin",
                           "Submit the action from the local PSIS editor").response()
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path.startswith(("/api", "/openapi.json")):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ApiError)
    async def api_error(_request: Request, exc: ApiError):
        return exc.response()

    @app.exception_handler(TopologyError)
    async def e1_error(_request: Request, exc: TopologyError):
        return topology_error(exc).response()

    @app.exception_handler(OSError)
    @app.exception_handler(RuntimeError)
    async def io_error(_request: Request, _exc: Exception):
        return problem(503, "IO_FAILED", "", "Required local input or storage is unavailable",
                       "Check local model and device access before retrying").response()

    @app.exception_handler(RequestValidationError)
    async def query_error(_request: Request, exc: RequestValidationError):
        return ApiError(422, [_field_issue(entry, "query") for entry in exc.errors()]).response()

    @app.exception_handler(HTTPException)
    async def unknown_resource(_request: Request, exc: HTTPException):
        code = "NOT_FOUND" if exc.status_code == 404 else "METHOD_UNSUPPORTED"
        response = problem(exc.status_code, code, "", "Resource or operation is unavailable",
                           "Use a supported local editor route").response()
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    @app.get("/api/models", responses=_ERROR_RESPONSES)
    def models() -> api.ModelList:
        return service.list_models(store)

    @app.get("/api/device-labels", responses=_ERROR_RESPONSES)
    def labels(q: str | None = None, plc: str | None = None,
               offset: Offset = 0, limit: Limit = 50) -> api.LabelPage:
        return service.list_labels(store, q, plc, offset, limit)

    @app.get("/api/device-labels/points", responses=_ERROR_RESPONSES)
    def points(process_area: QueryString, expected_device_sha256: Digest,
               plc: str | None = None, q: str | None = None,
               offset: Offset = 0, limit: Limit = 50) -> api.PointPage:
        return service.list_points(store, process_area, expected_device_sha256, q, plc, offset, limit)

    @app.get("/api/plc-names", responses=_ERROR_RESPONSES)
    def plc_names_view() -> api.PlcNames:
        return service.plc_names(names_path)

    @app.get("/api/model", responses=_ERROR_RESPONSES)
    def model(model_id: QueryString) -> api.DraftState:
        return service.open_model(store, model_id)

    @app.post("/api/model", status_code=201, responses=_ERROR_RESPONSES,
              openapi_extra=_json_schema(api.CreateModel))
    def create(edit: Annotated[api.CreateModel, Depends(_body_dependency(api.CreateModel))]) -> api.DraftState:
        return service.create_model(store, edit)

    @app.post("/api/model/validate", responses=_ERROR_RESPONSES, openapi_extra=_json_schema(api.EditModel))
    def validate(edit: Annotated[api.EditModel, Depends(_body_dependency(api.EditModel))]) -> api.ValidationState:
        return service.preview_edit(store, edit)

    @app.post("/api/model/catalogs/preview", response_model=api.CatalogPreviewResponse, responses=_ERROR_RESPONSES,
              openapi_extra=_json_schema(api.CatalogPreviewRequest))
    def preview_catalogs(
        request: Annotated[api.CatalogPreviewRequest, Depends(_body_dependency(api.CatalogPreviewRequest))],
    ) -> api.CatalogPreviewResponse | Response:
        if not isinstance(request.input, api.CatalogPgInput):
            return service.preview_catalogs(store, request)
        try:
            result = service.preview_catalogs(store, request)
        except ApiError as exc:
            response = exc.response()
        except TopologyError as exc:
            response = topology_error(exc).response()
        else:
            response = Response(content=result.model_dump_json(), media_type="application/json")
        if len(response.body) > catalog_source.MAX_BYTES:
            raise problem(422, "FORMAT_INVALID", "/input/pg", "PG catalog preview exceeds 2 MiB",
                          "Reduce the source data or the size of the working copy")
        return response

    @app.post("/api/model/rules/preview", responses=_ERROR_RESPONSES,
              openapi_extra=_json_schema(api.RulePreviewRequest))
    def preview_rules(
        request: Annotated[api.RulePreviewRequest, Depends(_body_dependency(api.RulePreviewRequest))],
    ) -> api.RulePreviewResponse:
        return service.preview_rules(store, request)

    @app.put("/api/model", responses=_ERROR_RESPONSES, openapi_extra=_json_schema(api.SaveModel))
    def save(edit: Annotated[api.SaveModel, Depends(_body_dependency(api.SaveModel))]) -> api.DraftState:
        return service.save_model(store, edit)

    @app.get("/api/model/recovery", responses=_ERROR_RESPONSES)
    def recovery(model_id: QueryString) -> api.RecoveryState:
        return service.preview_recovery(store, model_id, recovery_tokens)

    @app.post("/api/model/recovery", responses=_ERROR_RESPONSES,
              openapi_extra=_json_schema(api.RecoveryRequest))
    def restore(edit: Annotated[api.RecoveryRequest, Depends(_body_dependency(api.RecoveryRequest))]
                ) -> api.DraftState:
        return service.apply_recovery(store, edit, recovery_tokens)

    @app.get("/api/model/export/preview", responses=_ERROR_RESPONSES)
    def export_preview(model_id: ModelId, expected_revision: Revision,
                       expected_device_sha256: Digest) -> api.ExportPreview:
        return service.preview_export(store, api.ExportRequest(
            model_id=model_id, expected_revision=expected_revision, expected_device_sha256=expected_device_sha256,
        ))

    @app.post("/api/model/export", status_code=201, responses=_ERROR_RESPONSES,
              openapi_extra=_json_schema(api.ExportRequest))
    def export(edit: Annotated[api.ExportRequest, Depends(_body_dependency(api.ExportRequest))]
               ) -> api.ExportReceipt:
        return service.export_model(store, edit)

    @app.get("/api/model/release", response_model=api.ReleaseState, responses=_ERROR_RESPONSES | {
        200: {"headers": {"Content-Disposition": {"schema": {"type": "string"},
                                                 "description": "JSON attachment when download=true"}}}
    })
    def release(model_id: QueryString, revision: Revision, download: bool = False):
        model, data = store.read_release(model_id, revision)
        if download:
            filename = f"{store.model_directory(model_id).name}-{revision}.json"
            return Response(data, media_type="application/json",
                            headers={"Content-Disposition": f'attachment; filename="{filename}"'})
        return service.release_view(model)

    @app.post("/api/model/upgrade/preview", responses=_ERROR_RESPONSES,
              openapi_extra=_json_schema(api.UpgradePreviewRequest))
    def upgrade_preview(
        req: Annotated[api.UpgradePreviewRequest, Depends(_body_dependency(api.UpgradePreviewRequest))]
    ) -> api.UpgradePreviewResponse:
        return service.preview_upgrade(store, req)

    @app.post("/api/model/upgrade", status_code=201, responses=_ERROR_RESPONSES,
              openapi_extra=_json_schema(api.UpgradeApplyRequest))
    def upgrade_apply(
        req: Annotated[api.UpgradeApplyRequest, Depends(_body_dependency(api.UpgradeApplyRequest))]
    ) -> api.UpgradeApplyResponse:
        return service.apply_upgrade(store, req)

    @app.post("/api/backgrounds", status_code=201, responses=_ERROR_RESPONSES, openapi_extra={
        "requestBody": {"required": True, "content": {
            media: {"schema": {"type": "string", "format": "binary"}}
            for media in ("image/png", "image/jpeg")
        }}
    })
    def background_upload(model_id: QueryString,
                          payload: Annotated[tuple[bytes, str], Depends(_image_payload)]) -> api.BackgroundUpload:
        try:
            draft = store.read_stored_draft(model_id)
        except TopologyError as exc:
            raise service.resource_error(store, model_id, exc) from exc
        if isinstance(draft, Draft):
            raise topology_error(_model_read_only_error(model_id), model_id=model_id)
        return write_background(store, model_id, *payload)

    @app.get("/api/backgrounds", response_class=Response, responses=_ERROR_RESPONSES | {
        200: {"content": {media: {"schema": {"type": "string", "format": "binary"}}
                          for media in ("image/png", "image/jpeg")}}
    })
    def background(model_id: QueryString, path: QueryString):
        try:
            store.read_stored_draft(model_id)
        except TopologyError as exc:
            raise service.resource_error(store, model_id, exc) from exc
        data, media = read_background(store, model_id, path)
        return Response(data, media_type=media)

    if (static_root / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=static_root / "assets"), name="editor-assets")

    @app.get("/", include_in_schema=False)
    def ui():
        index = static_root / "index.html"
        if not index.is_file():
            raise problem(503, "EDITOR_ASSETS_MISSING", "", "Built editor assets are unavailable",
                          "Build the frontend or install the wheel containing its assets")
        return FileResponse(index, media_type="text/html", headers={"Cache-Control": "no-store"})

    return app
