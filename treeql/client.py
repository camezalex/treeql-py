"""HTTP-клиент для TreeQL."""
from __future__ import annotations

import re
from typing import Any, Optional

import httpx

from .errors import (
    TreeQLConnectionError,
    TreeQLExecutionError,
    TreeQLSyntaxError,
)


# ---------- Распаковка Value ----------

def _unwrap(value: dict) -> Any:
    """{"U64": 1} -> 1, {"Text": "x"} -> "x", {"Null": null} -> None."""
    if "U64" in value:
        return value["U64"]
    if "I64" in value:
        return value["I64"]
    if "F64" in value:
        return value["F64"]
    if "Text" in value:
        return value["Text"]
    if "Null" in value:
        return None
    raise TreeQLExecutionError(f"unknown value shape: {value!r}")


def _rows_to_dicts(columns: list[str], rows: list[list[dict]]) -> list[dict[str, Any]]:
    """[[{"U64":1},{"Text":"alice"}]] -> [{"id":1,"name":"alice"}]."""
    out = []
    for row in rows:
        if len(row) != len(columns):
            raise TreeQLExecutionError(
                f"row has {len(row)} values, columns has {len(columns)}"
            )
        out.append({col: _unwrap(v) for col, v in zip(columns, row)})
    return out


# ---------- Параметризация ----------

_PLACEHOLDER = re.compile(r"\?")


def _sql_literal(value: Any) -> str:
    """Привести Python-значение к SQL-литералу."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    raise TypeError(f"unsupported parameter type: {type(value).__name__}")


def _bind_params(sql: str, params: Optional[list[Any]]) -> str:
    """Заменить `?` на SQL-литералы. Число `?` должно совпадать с len(params)."""
    if params is None:
        return sql
    count = len(_PLACEHOLDER.findall(sql))
    if count != len(params):
        raise TreeQLExecutionError(
            f"SQL has {count} placeholders, {len(params)} params given"
        )
    it = iter(params)
    return _PLACEHOLDER.sub(lambda _: _sql_literal(next(it)), sql)


# ---------- Парсинг ошибок ----------

def _raise_for_error(error_text: str) -> None:
    """Разобрать `{"error": "..."}` в правильный класс исключения.

    Сервер шлёт префиксы из Rust-`SqlError`: `lexer: ...`, `parser: ...`, `executor: ...`.
    Лексер и парсер — синтаксис, исполнитель — выполнение.
    """
    if error_text.startswith("lexer:") or error_text.startswith("parser:"):
        raise TreeQLSyntaxError(error_text)
    raise TreeQLExecutionError(error_text)


# ---------- Async клиент ----------

class TreeQL:
    """Асинхронный клиент для FastAPI.

    >>> db = TreeQL("http://127.0.0.1:8080")
    >>> rows = await db.query("SELECT * FROM users")
    >>> await db.query("INSERT INTO users (name) VALUES (?)", ["alice"])
    """

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8080",
        *,
        timeout: float = 30.0,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self._url = base_url.rstrip("/")
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=timeout)

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> TreeQL:
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    async def query(
        self, sql: str, params: Optional[list[Any]] = None
    ) -> list[dict[str, Any]]:
        """Выполнить SELECT, вернуть список словарей."""
        result = await self._raw_query(sql, params)
        return _rows_to_dicts(result["columns"], result["rows"])

    async def execute(
        self, sql: str, params: Optional[list[Any]] = None
    ) -> Optional[str]:
        """Выполнить INSERT/UPDATE/DELETE/CREATE/DROP, вернуть message."""
        result = await self._raw_query(sql, params)
        return result.get("message")

    async def query_raw(
        self, sql: str, params: Optional[list[Any]] = None
    ) -> dict[str, Any]:
        """Вернуть сырой ответ сервера (columns, rows, message)."""
        return await self._raw_query(sql, params)

    async def health(self) -> bool:
        """GET /health — True, если сервер жив."""
        try:
            r = await self._client.get(f"{self._url}/health")
            return r.status_code == 200
        except httpx.HTTPError as e:
            raise TreeQLConnectionError(str(e)) from e

    async def _raw_query(
        self, sql: str, params: Optional[list[Any]]
    ) -> dict[str, Any]:
        bound = _bind_params(sql, params)
        try:
            r = await self._client.post(
                f"{self._url}/query", json={"sql": bound}
            )
        except httpx.HTTPError as e:
            raise TreeQLConnectionError(str(e)) from e

        try:
            data = r.json()
        except Exception as e:
            raise TreeQLExecutionError(
                f"bad server response (HTTP {r.status_code}): {r.text!r}"
            ) from e

        if r.status_code >= 400:
            _raise_for_error(data.get("error", f"HTTP {r.status_code}"))
        return data


# ---------- Sync клиент ----------

class TreeQLSync:
    """Синхронный клиент (для скриптов, тестов, миграций).

    >>> db = TreeQLSync()
    >>> db.query("SELECT * FROM users")
    """

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8080",
        *,
        timeout: float = 30.0,
        client: Optional[httpx.Client] = None,
    ) -> None:
        self._url = base_url.rstrip("/")
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=timeout)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> TreeQLSync:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def query(
        self, sql: str, params: Optional[list[Any]] = None
    ) -> list[dict[str, Any]]:
        result = self._raw_query(sql, params)
        return _rows_to_dicts(result["columns"], result["rows"])

    def execute(
        self, sql: str, params: Optional[list[Any]] = None
    ) -> Optional[str]:
        result = self._raw_query(sql, params)
        return result.get("message")

    def query_raw(
        self, sql: str, params: Optional[list[Any]] = None
    ) -> dict[str, Any]:
        return self._raw_query(sql, params)

    def health(self) -> bool:
        try:
            r = self._client.get(f"{self._url}/health")
            return r.status_code == 200
        except httpx.HTTPError as e:
            raise TreeQLConnectionError(str(e)) from e

    def _raw_query(
        self, sql: str, params: Optional[list[Any]]
    ) -> dict[str, Any]:
        bound = _bind_params(sql, params)
        try:
            r = self._client.post(
                f"{self._url}/query", json={"sql": bound}
            )
        except httpx.HTTPError as e:
            raise TreeQLConnectionError(str(e)) from e

        try:
            data = r.json()
        except Exception as e:
            raise TreeQLExecutionError(
                f"bad server response (HTTP {r.status_code}): {r.text!r}"
            ) from e

        if r.status_code >= 400:
            _raise_for_error(data.get("error", f"HTTP {r.status_code}"))
        return data