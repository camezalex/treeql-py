"""Тесты treeql-py через respx (мок HTTP)."""
import httpx
import pytest
import respx
from httpx import Response

from treeql import (
    TreeQL,
    TreeQLSync,
    TreeQLConnectionError,
    TreeQLExecutionError,
    TreeQLSyntaxError,
)
from treeql.client import _bind_params, _rows_to_dicts, _sql_literal, _unwrap


# ---------- _unwrap ----------

def test_unwrap_u64():
    assert _unwrap({"U64": 42}) == 42


def test_unwrap_i64():
    assert _unwrap({"I64": -7}) == -7


def test_unwrap_f64():
    assert _unwrap({"F64": 3.5}) == 3.5


def test_unwrap_text():
    assert _unwrap({"Text": "alice"}) == "alice"


def test_unwrap_null():
    assert _unwrap({"Null": None}) is None


def test_unwrap_unknown_raises():
    with pytest.raises(TreeQLExecutionError):
        _unwrap({"Bogus": 1})


# ---------- _rows_to_dicts ----------

def test_rows_to_dicts_basic():
    columns = ["id", "name"]
    rows = [
        [{"U64": 1}, {"Text": "alice"}],
        [{"U64": 2}, {"Text": "bob"}],
    ]
    assert _rows_to_dicts(columns, rows) == [
        {"id": 1, "name": "alice"},
        {"id": 2, "name": "bob"},
    ]


def test_rows_to_dicts_empty():
    assert _rows_to_dicts(["a"], []) == []


def test_rows_to_dicts_arity_mismatch():
    with pytest.raises(TreeQLExecutionError):
        _rows_to_dicts(["a", "b"], [[{"U64": 1}]])


# ---------- _sql_literal ----------

def test_sql_literal_int():
    assert _sql_literal(42) == "42"


def test_sql_literal_negative():
    assert _sql_literal(-7) == "-7"


def test_sql_literal_float():
    assert _sql_literal(3.5) == "3.5"


def test_sql_literal_str():
    assert _sql_literal("alice") == "'alice'"


def test_sql_literal_escapes_quote():
    assert _sql_literal("it's") == "'it''s'"


def test_sql_literal_none():
    assert _sql_literal(None) == "NULL"


def test_sql_literal_bool():
    assert _sql_literal(True) == "1"
    assert _sql_literal(False) == "0"


def test_sql_literal_unknown_type():
    with pytest.raises(TypeError):
        _sql_literal([1, 2])


# ---------- _bind_params ----------

def test_bind_no_params():
    assert _bind_params("SELECT 1", None) == "SELECT 1"


def test_bind_one_int():
    assert _bind_params("SELECT * FROM t WHERE id = ?", [42]) == \
        "SELECT * FROM t WHERE id = 42"


def test_bind_one_str():
    assert _bind_params("SELECT * FROM t WHERE name = ?", ["alice"]) == \
        "SELECT * FROM t WHERE name = 'alice'"


def test_bind_str_with_quote():
    assert _bind_params("SELECT ?", ["it's"]) == "SELECT 'it''s'"


def test_bind_multiple():
    assert _bind_params("INSERT INTO t VALUES (?, ?)", [1, "x"]) == \
        "INSERT INTO t VALUES (1, 'x')"


def test_bind_none():
    assert _bind_params("INSERT INTO t VALUES (?, ?)", [1, None]) == \
        "INSERT INTO t VALUES (1, NULL)"


def test_bind_count_mismatch():
    with pytest.raises(TreeQLExecutionError):
        _bind_params("SELECT ?, ?", [1])


# ---------- TreeQL (async) ----------

BASE = "http://127.0.0.1:8080"


@pytest.mark.asyncio
@respx.mock
async def test_async_query_select():
    respx.post(f"{BASE}/query").mock(
        return_value=Response(
            200,
            json={
                "columns": ["id", "name"],
                "rows": [
                    [{"U64": 1}, {"Text": "alice"}],
                    [{"U64": 2}, {"Text": "bob"}],
                ],
                "message": None,
            },
        )
    )
    async with TreeQL(BASE) as db:
        rows = await db.query("SELECT * FROM users")
    assert rows == [
        {"id": 1, "name": "alice"},
        {"id": 2, "name": "bob"},
    ]


@pytest.mark.asyncio
@respx.mock
async def test_async_execute_insert():
    respx.post(f"{BASE}/query").mock(
        return_value=Response(
            200,
            json={
                "columns": [],
                "rows": [],
                "message": "Inserted row 1 into 'users'",
            },
        )
    )
    async with TreeQL(BASE) as db:
        msg = await db.execute("INSERT INTO users (name) VALUES (?)", ["alice"])
    assert msg == "Inserted row 1 into 'users'"


@pytest.mark.asyncio
@respx.mock
async def test_async_parse_error():
    respx.post(f"{BASE}/query").mock(
        return_value=Response(
            400, json={"error": "parser: expected From, got Eof"}
        )
    )
    async with TreeQL(BASE) as db:
        with pytest.raises(TreeQLSyntaxError):
            await db.query("SELECT 1")


@pytest.mark.asyncio
@respx.mock
async def test_async_execution_error():
    respx.post(f"{BASE}/query").mock(
        return_value=Response(
            400, json={"error": "Execution: table 'ghosts' not found"}
        )
    )
    async with TreeQL(BASE) as db:
        with pytest.raises(TreeQLExecutionError):
            await db.query("SELECT * FROM ghosts")


@pytest.mark.asyncio
@respx.mock
async def test_async_connection_error():
    respx.post(f"{BASE}/query").mock(side_effect=httpx.ConnectError("refused"))
    async with TreeQL(BASE) as db:
        with pytest.raises(TreeQLConnectionError):
            await db.query("SELECT * FROM users")


@pytest.mark.asyncio
@respx.mock
async def test_async_health_ok():
    respx.get(f"{BASE}/health").mock(
        return_value=Response(200, json={"status": "ok"})
    )
    async with TreeQL(BASE) as db:
        assert await db.health() is True


@pytest.mark.asyncio
@respx.mock
async def test_async_health_down():
    respx.get(f"{BASE}/health").mock(
        return_value=Response(500, text="server error")
    )
    async with TreeQL(BASE) as db:
        assert await db.health() is False


# ---------- TreeQLSync ----------

@respx.mock
def test_sync_query():
    respx.post(f"{BASE}/query").mock(
        return_value=Response(
            200,
            json={
                "columns": ["id"],
                "rows": [[{"U64": 1}], [{"U64": 2}]],
                "message": None,
            },
        )
    )
    with TreeQLSync(BASE) as db:
        rows = db.query("SELECT id FROM t")
    assert rows == [{"id": 1}, {"id": 2}]


@respx.mock
def test_sync_execute():
    respx.post(f"{BASE}/query").mock(
        return_value=Response(
            200,
            json={"columns": [], "rows": [], "message": "Updated 3 rows"},
        )
    )
    with TreeQLSync(BASE) as db:
        msg = db.execute("UPDATE t SET x = 1")
    assert msg == "Updated 3 rows"


@respx.mock
def test_sync_params_bound_in_body():
    """Проверяем, что ? заменяется до отправки — в теле уходит готовый SQL."""
    route = respx.post(f"{BASE}/query").mock(
        return_value=Response(200, json={"columns": [], "rows": [], "message": "ok"})
    )
    with TreeQLSync(BASE) as db:
        db.execute("INSERT INTO t VALUES (?, ?)", [1, "alice"])
    sent = route.calls[0].request
    body = sent.read().decode()
    assert "INSERT INTO t VALUES (1, 'alice')" in body