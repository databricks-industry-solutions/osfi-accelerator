"""Run parameterized statements on the SQL warehouse, as the client it is built with: the
signed-in user's for reads and checks, the app service principal's for sign-off writes."""

from __future__ import annotations

import json
import logging
import time

logger = logging.getLogger("mrm_app")

_DONE = {"SUCCEEDED", "FAILED", "CANCELED", "CLOSED"}
_ARRAYISH = {"ARRAY", "MAP", "STRUCT", "VARIANT"}
_INTS = {"INT", "BIGINT", "SMALLINT", "TINYINT", "LONG", "SHORT", "BYTE"}
_FLOATS = {"DOUBLE", "FLOAT", "DECIMAL"}


class StatementError(RuntimeError):
    """A statement failed on the warehouse. ``code`` is the warehouse error code, if any."""

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code

    @property
    def missing_object(self) -> bool:
        text = f"{self.code or ''} {self}".upper()
        return "TABLE_OR_VIEW_NOT_FOUND" in text or "SCHEMA_NOT_FOUND" in text


def _convert(value, type_name: str | None):
    if value is None:
        return None
    t = (type_name or "").upper()
    try:
        if t in _ARRAYISH:
            return json.loads(value)
        if t in _INTS:
            return int(value)
        if t in _FLOATS:
            return float(value)
        if t == "BOOLEAN":
            return str(value).lower() == "true"
    except (TypeError, ValueError):
        return value
    return value


def rows_from_response(response, fetch_chunk=None) -> list[dict]:
    """Turn a StatementResponse (JSON_ARRAY / INLINE) into a list of dicts."""
    manifest = response.manifest
    if manifest is None or manifest.schema is None:
        return []
    cols = [(c.name, c.type_name.value if hasattr(c.type_name, "value") else c.type_name)
            for c in (manifest.schema.columns or [])]
    out: list[dict] = []
    result = response.result
    while result is not None:
        for raw in result.data_array or []:
            out.append({name: _convert(v, t) for (name, t), v in zip(cols, raw, strict=False)})
        nxt = getattr(result, "next_chunk_index", None)
        result = fetch_chunk(nxt) if (nxt is not None and fetch_chunk) else None
    return out


class SqlExecutor:
    """Executes a statement with named parameters and returns rows as dicts."""

    def __init__(self, client, warehouse_id: str, timeout_s: float = 90.0):
        self._w = client
        self._warehouse = warehouse_id
        self._timeout = timeout_s

    def run(self, statement: str, params: dict) -> list[dict]:
        from databricks.sdk.service.sql import (
            Disposition,
            Format,
            StatementParameterListItem,
        )

        parameters = [
            StatementParameterListItem(name=k, value=None if v is None else str(v))
            for k, v in params.items()
        ]
        api = self._w.statement_execution
        resp = api.execute_statement(
            statement=statement,
            warehouse_id=self._warehouse,
            parameters=parameters,
            wait_timeout="30s",
            disposition=Disposition.INLINE,
            format=Format.JSON_ARRAY,
        )
        deadline = time.monotonic() + self._timeout
        while _state(resp) not in _DONE:
            if time.monotonic() > deadline:
                api.cancel_execution(resp.statement_id)
                raise StatementError("The query timed out on the SQL warehouse", "TIMEOUT")
            time.sleep(0.5)
            resp = api.get_statement(resp.statement_id)
        if _state(resp) != "SUCCEEDED":
            err = resp.status.error if resp.status else None
            code = getattr(getattr(err, "error_code", None), "value", None) or (
                str(err.error_code) if err and err.error_code else None
            )
            raise StatementError(getattr(err, "message", None) or _state(resp), code)
        return rows_from_response(
            resp, lambda i: api.get_statement_result_chunk_n(resp.statement_id, i)
        )


def _state(resp) -> str:
    state = resp.status.state if resp.status else None
    return getattr(state, "value", state) or "UNKNOWN"
