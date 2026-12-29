"""Read complete, bounded vehicle catalog snapshots without editing the model."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import dotenv_values

from psis.cache_query.pg import ConnectionConfigError
from psis.topology.model import error, pointer

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 20_000
QUERIES = {
    "body_type": "SELECT body_type, type_name FROM ods.vehicle_body_types",
    "color": "SELECT color_code, color_name FROM ods.vehicle_color_codes",
}
_SOURCE_ROOT = Path(__file__).resolve().parents[2]
_DOTENV_PATH = _SOURCE_ROOT.parents[1] / ".env" if _SOURCE_ROOT.name == "src" else None
_FIELD = re.compile(r'("(?:[^"]|"")*"|[^",\r\n]*)(,|\r\n|\n|\r|\Z)')
_NEWLINE = re.compile(r"\r\n|\n|\r")


class SourceUnavailable(RuntimeError):
    """The complete PG snapshot could not be collected."""


def _invalid(path, message):
    return error("FORMAT_INVALID", path, message, "Correct the catalog source and try again")


def _size(text, path):
    try:
        return len(text.encode("utf-8"))
    except UnicodeEncodeError:
        raise _invalid(path, "Catalog source must be UTF-8") from None


def normalized_text(value, path):
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise _invalid(path, "Expected nonblank text")
    return value.strip()


def _add(rows, code, label, path):
    code = normalized_text(code, f"{path}/code")
    label = normalized_text(label, f"{path}/label")
    if code in rows:
        raise _invalid(f"{path}/code", "Duplicate code for this catalog kind")
    rows[code] = label


def parse_csv(raw):
    path = "/input/text"
    if _size(raw, path) > MAX_BYTES:
        raise _invalid(path, "CSV exceeds 2 MiB")
    raw = raw.removeprefix("\ufeff")
    offset = 0
    line = 1
    result = {}
    count = 0
    while offset < len(raw):
        line_path = pointer("input", "text", line)
        row = []
        for field in ("kind", "code", "label"):
            match = _FIELD.match(raw, offset)
            if match is None:
                raise _invalid(f"{line_path}/{field}", "Malformed CSV quoting")
            value, delimiter = match.groups()
            if value.startswith('"'):
                value = value[1:-1].replace('""', '"')
            row.append(value)
            line += len(_NEWLINE.findall(value)) + (delimiter not in {",", ""})
            offset = match.end()
            if delimiter != ",":
                break
        if delimiter == ",":
            raise _invalid(line_path, "Expected exactly three CSV fields")
        if count == 0:
            if row != ["kind", "code", "label"]:
                raise _invalid(line_path, "Expected exactly the header kind,code,label")
        else:
            if count > MAX_ROWS:
                raise _invalid(line_path, "CSV exceeds 20,000 data rows")
            if len(row) != 3:
                raise _invalid(line_path, "Expected exactly three CSV fields")
            kind, code, label = row
            if kind not in QUERIES:
                raise _invalid(f"{line_path}/kind", "Unknown CSV catalog kind")
            _add(result.setdefault(kind, {}), code, label, line_path)
        count += 1
    if not result:
        raise _invalid(path, "CSV contains no catalog rows")
    return result


def _connection_settings():
    settings = {}
    try:
        if _DOTENV_PATH is not None:
            # Preserve access errors that python-dotenv's path lookup can hide.
            _DOTENV_PATH.stat()
            with _DOTENV_PATH.open(encoding="utf-8") as stream:
                settings = dotenv_values(stream=stream)
    except FileNotFoundError:
        pass
    except (UnicodeDecodeError, PermissionError):
        raise SourceUnavailable() from None
    settings = {key: value for key, value in settings.items() if value is not None}
    settings.update(os.environ)

    def integer(key, default, maximum=None):
        try:
            value = int(settings.get(key, default))
        except ValueError:
            value = 0
        if value < 1 or (maximum is not None and value > maximum):
            raise ConnectionConfigError(f"Invalid positive integer for {key}")
        return value

    dsn = {
        "host": settings.get("DSS_DB_HOST", "127.0.0.1"),
        "port": integer("DSS_DB_PORT", 5432, 65535),
        "dbname": settings.get("DSS_DB_NAME", "analytics_db"),
        "user": settings.get("DSS_DB_USER", "root"),
        "connect_timeout": integer("DSS_DB_CONNECT_TIMEOUT", 10),
    }
    if password := settings.get("DSS_DB_PASSWORD"):
        dsn["password"] = password
    return dsn, integer("DSS_DB_QUERY_TIMEOUT", 30) * 1000


def read_pg_snapshot():
    """Collect both dimensions in one read-only transaction and one connection."""
    try:
        import psycopg2
    except ImportError:
        raise SourceUnavailable() from None

    try:
        dsn, query_ms = _connection_settings()
        connection = psycopg2.connect(**dsn)
        try:
            connection.set_session(isolation_level="REPEATABLE READ", readonly=True, autocommit=False)
            with connection:
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL TIME ZONE 'Asia/Shanghai'")
                    cursor.execute("SET LOCAL statement_timeout = %s", (query_ms,))
                    rows = _read_tables(cursor)
                try:
                    factory_tz = ZoneInfo("Asia/Shanghai")
                except ZoneInfoNotFoundError:
                    factory_tz = timezone(timedelta(hours=8))
                collected_at = datetime.now(factory_tz).isoformat(timespec="seconds")
        finally:
            connection.close()
    except (ConnectionConfigError, psycopg2.Error):
        raise SourceUnavailable() from None
    return rows, collected_at


def _read_tables(cursor):
    result = {}
    count, size = 0, 0
    for kind, query in QUERIES.items():
        cursor.execute(query)
        result[kind] = rows = {}
        for index, (code, label) in enumerate(cursor, start=1):
            path = pointer("input", "pg", kind, index)
            count += 1
            if count > MAX_ROWS:
                raise _invalid(path, "PG snapshot exceeds 20,000 rows")
            _add(rows, code, label, path)
            size += _size(json.dumps([kind, code, label], ensure_ascii=False), path) + 1
            if size > MAX_BYTES:
                raise _invalid(path, "PG snapshot exceeds 2 MiB")
        if not rows:
            raise _invalid(pointer("input", "pg", kind), "PG catalog contains no rows")
    return result
