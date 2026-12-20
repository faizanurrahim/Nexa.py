import asyncio
import decimal
import io
import json
import uuid
from wsgiref.util import setup_testing_defaults

import pytest

from Nexa import NXserver, jsonify, request
from Nexa.gateway_interfaces import (
    NSGIREQUEST,
    NSGIRESPONSE,
    NXSGI,
    WSGI,
    asyncNXSGI,
    asyncSGI,
)
from Nexa.tson import (
    TemplateError,
    ValidationError,
    alnum,
    alpha,
    dictint,
    dictstr,
    digit,
    list,
    listany,
    listbool,
    listfloat,
    listint,
    liststr,
    lower,
    negative,
    number,
    parse,
    positive,
    slug,
    tuple,
    uint,
    upper,
    url,
)
from Nexa.tson import (
    bytes as tson_bytes,
)
from Nexa.tson import (
    decimal as tson_decimal,
)
from Nexa.tson import (
    uuid as tson_uuid,
)


def call_wsgi(app, method="GET", path="/", body=b"", headers=None):
    environ = {}
    setup_testing_defaults(environ)
    environ.update(
        {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "QUERY_STRING": "",
            "SERVER_NAME": "testserver",
            "SERVER_PORT": "8080",
            "REMOTE_ADDR": "127.0.0.1",
            "wsgi.url_scheme": "http",
            "wsgi.input": io.BytesIO(body),
        }
    )
    headers = dict(headers or {})
    for name, value in headers.items():
        key = name.upper().replace("-", "_")
        if name.lower() in ("content-type", "content-length"):
            environ[key if key.startswith("CONTENT") else "HTTP_" + key] = value
        else:
            environ["HTTP_" + key] = value
    captured = {}

    def start_response(status, response_headers, exc_info=None):
        captured["status"] = status
        captured["headers"] = response_headers

    result = app(environ, start_response)
    captured["body"] = b"".join(result)
    return captured


def status_code(response):
    return int(response["status"].split(" ", 1)[0])


@pytest.mark.parametrize(
    ("datatype", "value"),
    [
        (list, [1, "two"]),
        (tuple, (1, "two")),
        (tuple, [1, "two"]),
        (tson_bytes, b"\x00data"),
        (number, 12),
        (number, 2.5),
        (tson_decimal, decimal.Decimal("12.50")),
        (tson_decimal, 12),
        (positive, 3),
        (positive, 1.25),
        (negative, -3),
        (negative, -1.25),
        (uint, 0),
        (uint, 42),
    ],
)
def test_basic_numeric_collection_and_bytes_datatypes(datatype, value):
    marker = datatype.__name__
    data = parse({"value": "{<" + marker + ">:%value%}"}, {"value": value})
    assert data.value is value


@pytest.mark.parametrize(
    ("datatype", "value"),
    [
        (number, True),
        (number, float("inf")),
        (tson_decimal, float("inf")),
        (positive, 0),
        (positive, True),
        (negative, 0),
        (negative, True),
        (uint, -1),
        (uint, True),
        (tson_bytes, "not bytes"),
        (tuple, [object()]),
    ],
)
def test_numeric_collection_and_bytes_datatypes_reject_invalid_values(datatype, value):
    with pytest.raises(ValidationError):
        parse(
            {"value": "{<" + datatype.__name__ + ">:%value%}"},
            {"value": value},
        )


@pytest.mark.parametrize(
    ("datatype", "value"),
    [
        (alpha, "Ada"),
        (alnum, "Ada42"),
        (digit, "123"),
        (lower, "ada"),
        (upper, "ADA"),
        (slug, "ada-lovelace"),
        (url, "https://example.com/docs"),
        (tson_uuid, str(uuid.uuid4())),
    ],
)
def test_string_validation_datatypes(datatype, value):
    data = parse({"value": "{<" + datatype.__name__ + ">:%value%}"}, {"value": value})
    assert data.value == value


@pytest.mark.parametrize(
    ("datatype", "value"),
    [
        (alpha, "Ada42"),
        (alnum, "Ada-42"),
        (digit, "12a"),
        (lower, "Ada"),
        (upper, "Ada"),
        (slug, "Ada Lovelace"),
        (url, "not a url"),
        (tson_uuid, "not-a-uuid"),
    ],
)
def test_string_validation_datatypes_reject_invalid_values(datatype, value):
    with pytest.raises(ValidationError):
        parse(
            {"value": "{<" + datatype.__name__ + ">:%value%}"},
            {"value": value},
        )


@pytest.mark.parametrize(
    ("datatype", "value"),
    [
        (liststr, ["Ada", "Grace"]),
        (listint, [1, 2]),
        (listfloat, [1.5, 2.25]),
        (listbool, [True, False]),
        (listany, ["Ada", 2, None, {"ok": True}]),
        (dictstr, {"name": "Ada", "role": "engineer"}),
        (dictint, {"Ada": 1, "Grace": 2}),
    ],
)
def test_collection_datatypes_accept_matching_values(datatype, value):
    data = parse({"value": "{<" + datatype.__name__ + ">:%value%}"}, {"value": value})
    assert data.value == value


@pytest.mark.parametrize(
    ("datatype", "value"),
    [
        (liststr, ["Ada", 2]),
        (listint, [1, True]),
        (listfloat, [1.5, 2]),
        (listbool, [True, 1]),
        (listany, [object()]),
        (dictstr, {"name": "Ada", "year": 1815}),
        (dictint, {"Ada": 1, "Grace": True}),
    ],
)
def test_collection_datatypes_reject_invalid_values(datatype, value):
    with pytest.raises(ValidationError):
        parse(
            {"value": "{<" + datatype.__name__ + ">:%value%}"},
            {"value": value},
        )


def test_optional_and_nullable_semantics_remain_separate():
    assert parse(
        {"nickname": "{<optstr>:%nickname%}"},
        {},
    ).to_dict() == {}
    assert parse(
        {"nickname": "{<optstr>:%nickname%}"},
        {"nickname": None},
    ).nickname is None
    assert parse(
        {"age": "{<opt:int>:%age%}"},
        {},
    ).to_dict() == {}
    with pytest.raises(ValidationError):
        parse({"age": "{<opt:int>:%age%}"}, {"age": None})
    with pytest.raises(TemplateError):
        parse({"value": "{<opt>:%value%}"}, {"value": 1})


def test_gateway_initialization_and_unsupported_values():
    wsgi_app = NXserver("wsgi", gateway=WSGI)
    asgi_app = NXserver("asgi", gateway=asyncSGI)
    nxsgi_app = NXserver("nxsgi", gateway=NXSGI)
    async_nxsgi_app = NXserver("async-nxsgi", gateway=asyncNXSGI)

    assert callable(wsgi_app.client)
    assert callable(asgi_app.client)
    assert callable(nxsgi_app.client)
    assert callable(async_nxsgi_app.client)
    assert isinstance(wsgi_app.client, WSGI)
    assert isinstance(asgi_app.client, asyncSGI)
    assert isinstance(nxsgi_app.client, NXSGI)
    assert isinstance(async_nxsgi_app.client, asyncNXSGI)
    assert wsgi_app.client is not wsgi_app

    with pytest.raises(ValueError, match="Unsupported Nexa gateway"):
        NXserver("bad", gateway="unsupported")
    with pytest.raises(TypeError, match="Unsupported gateway value"):
        NXserver("bad", gateway=object())


def test_wsgi_gateway_request_response_and_async_route():
    app = NXserver("wsgi-gateway", gateway=WSGI)

    @app.post("/echo")
    def echo():
        payload = request.json
        return jsonify(payload, status=201)

    @app.get("/async")
    async def async_route():
        return "async result"

    response = call_wsgi(
        app.client,
        "POST",
        "/echo",
        json.dumps({"hello": "world"}).encode(),
        {"Content-Type": "application/json"},
    )
    assert status_code(response) == 201
    assert json.loads(response["body"]) == {"hello": "world"}

    async_response = call_wsgi(app.client, "GET", "/async")
    assert status_code(async_response) == 200
    assert async_response["body"] == b"async result"
    assert status_code(call_wsgi(app.client, "GET", "/missing")) == 404


def test_asgi_gateway_http_lifecycle_and_async_route():
    app = NXserver("asgi-gateway", gateway=asyncSGI)

    @app.post("/echo")
    async def echo():
        return jsonify(request.json)

    async def run():
        messages = [
            {"type": "http.request", "body": b'{"ok":true}', "more_body": False}
        ]
        sent = []

        async def receive():
            return messages.pop(0)

        async def send(message):
            sent.append(message)

        await app.client(
            {
                "type": "http",
                "method": "POST",
                "path": "/echo",
                "query_string": b"",
                "headers": [(b"content-type", b"application/json")],
            },
            receive,
            send,
        )
        assert sent[0]["status"] == 200
        assert json.loads(sent[1]["body"]) == {"ok": True}

        missing_sent = []

        async def missing_receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def missing_send(message):
            missing_sent.append(message)

        await app.client(
            {
                "type": "http",
                "method": "GET",
                "path": "/missing",
                "query_string": b"",
                "headers": [],
            },
            missing_receive,
            missing_send,
        )
        assert missing_sent[0]["status"] == 404

    asyncio.run(run())


def test_nxsgi_blueprint_style_and_sync_handler():
    app = NXserver("nxsgi-gateway", gateway=NXSGI)

    @app.client.get("/")
    def index(nxrequest):
        assert isinstance(nxrequest, NSGIREQUEST)
        return NSGIRESPONSE(status=200, payload="Hello from Nexa", headers={"X-NXSGI": "yes"})

    response = app.client.handle(NSGIREQUEST(method="GET", path="/"))
    assert isinstance(response, NSGIRESPONSE)
    assert response.status == 200
    assert response.payload == b"Hello from Nexa"
    assert response.headers["X-NXSGI"] == "yes"

    missing = app.client.handle(NSGIREQUEST(method="GET", path="/missing"))
    assert missing.status == 404


def test_async_nxsgi_gateway_supports_async_and_sync_handlers():
    app = NXserver("async-nxsgi-gateway", gateway=asyncNXSGI)

    @app.get("/sync")
    def sync_handler():
        return "sync"

    @app.get("/async")
    async def async_handler():
        await asyncio.sleep(0)
        return "async"

    async def run():
        sync_response = await app.client.handle(NSGIREQUEST(method="GET", path="/sync"))
        async_response = await app.client.handle(NSGIREQUEST(method="GET", path="/async"))
        missing = await app.client.handle(NSGIREQUEST(method="GET", path="/missing"))
        assert sync_response.status == 200
        assert sync_response.payload == b"sync"
        assert async_response.status == 200
        assert async_response.payload == b"async"
        assert missing.status == 404

    asyncio.run(run())
