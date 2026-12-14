import builtins
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from wsgiref.util import setup_testing_defaults

import pytest

from Nexa import NXserver, jsonify, request
from Nexa.tson import DATAtype, any, bool, float, integer, string


class email(DATAtype):
    def __called__(self):
        return self.defaults(string)

    def __validate__(self, value):
        return (
            isinstance(value, builtins.str)
            and "@" in value
            and "." in value.split("@")[-1]
        )


class customdt(DATAtype):
    def __called__(self):
        return self.defaults(string, integer, bool)


def call_wsgi(app, body, content_type="application/json"):
    environ = {}
    setup_testing_defaults(environ)
    environ.update(
        {
            "REQUEST_METHOD": "POST",
            "PATH_INFO": "/",
            "QUERY_STRING": "",
            "CONTENT_TYPE": content_type,
            "CONTENT_LENGTH": str(len(body)),
            "wsgi.input": io.BytesIO(body),
        }
    )
    captured = {}

    def start_response(status, headers, exc_info=None):
        captured["status"] = status
        captured["headers"] = headers

    result = app(environ, start_response)
    captured["body"] = b"".join(result)
    return captured


def json_request(app, payload):
    return call_wsgi(app, json.dumps(payload).encode("utf-8"))


def status_code(response):
    return int(response["status"].split(" ", 1)[0])


def test_builtin_data_type_classes_are_public():
    assert all(
        isinstance(data_type, builtins.type)
        and issubclass(data_type, DATAtype)
        for data_type in (string, integer, float, bool, any)
    )


def test_builtin_types_extract_fields_through_nxserver():
    app = NXserver("TsonBuiltins")
    template = {
        "name": "{<str>:%name%}",
        "count": "{<int>:%count%}",
        "price": "{<float>:%price%}",
        "enabled": "{<bool>:%enabled%}",
    }

    @app.post("/")
    def endpoint():
        request.tsonify(template)
        return jsonify(
            {
                "name": request.tson.name,
                "count": request.tson.count,
                "price": request.tson.price,
                "enabled": request.tson.enabled,
            }
        )

    response = json_request(
        app, {"name": "Nexa", "count": 3, "price": 2.5, "enabled": True}
    )

    assert status_code(response) == 200
    assert json.loads(response["body"]) == {
        "name": "Nexa",
        "count": 3,
        "price": 2.5,
        "enabled": True,
    }


@pytest.mark.parametrize(
    "value",
    ["text", 7, 3.25, True, [1, "two"], {"nested": None}, None],
)
def test_any_accepts_every_json_value_through_nxserver(value):
    app = NXserver("TsonAny")

    @app.post("/")
    def endpoint():
        request.tsonify({"value": "{<any>:%value%}"})
        return jsonify({"value": request.tson.value})

    response = json_request(app, {"value": value})

    assert status_code(response) == 200
    assert json.loads(response["body"]) == {"value": value}


@pytest.mark.parametrize(
    ("specification", "value"),
    [
        ("{<int>:%value%}", True),
        ("{<float>:%value%}", 2),
        ("{<float>:%value%}", True),
        ("{<bool>:%value%}", "true"),
        ("{<str>:%value%}", 4),
    ],
)
def test_builtin_types_reject_values_of_the_wrong_type(specification, value):
    app = NXserver("TsonWrongType")

    @app.post("/")
    def endpoint():
        request.tsonify({"value": specification})
        return jsonify({"ok": True})

    response = json_request(app, {"value": value})

    assert status_code(response) == 400
    assert json.loads(response["body"])["error"] == "Bad Request"
    assert "field 'value'" in json.loads(response["body"])["detail"].lower()


def test_missing_required_field_returns_http_400():
    app = NXserver("TsonMissing")

    @app.post("/")
    def endpoint():
        request.tsonify({"name": "{<str>:%name%}"})
        return jsonify({"ok": True})

    response = json_request(app, {})

    assert status_code(response) == 400
    assert "Missing required field 'name'" in json.loads(response["body"])["detail"]


def test_malformed_json_returns_existing_bad_request_response():
    app = NXserver("TsonMalformed")

    @app.post("/")
    def endpoint():
        request.tsonify({"name": "{<str>:%name%}"})
        return jsonify({"ok": True})

    response = call_wsgi(app, b'{"name":')

    assert status_code(response) == 400
    assert "Malformed JSON body" in json.loads(response["body"])["detail"]


@pytest.mark.parametrize(
    "value",
    ["ada@example.com", "ada@example"],
)
def test_custom_data_type_validates_default_and_custom_rules(value):
    app = NXserver("TsonCustom")

    @app.post("/")
    def endpoint():
        request.tsonify({"email": "{<email>:%address%}"})
        return jsonify({"email": request.tson.address})

    response = json_request(app, {"email": value})

    if value == "ada@example.com":
        assert status_code(response) == 200
        assert json.loads(response["body"]) == {"email": value}
    else:
        assert status_code(response) == 400
        assert "field 'email'" in json.loads(response["body"])["detail"].lower()


def test_custom_data_type_rejects_non_string_before_custom_rule():
    app = NXserver("TsonCustomBaseType")

    @app.post("/")
    def endpoint():
        request.tsonify({"email": "{<email>:%address%}"})
        return jsonify({"ok": True})

    response = json_request(app, {"email": 12})

    assert status_code(response) == 400


@pytest.mark.parametrize("value", ["text", 7, True])
def test_custom_type_accepts_multiple_declared_builtin_types(value):
    app = NXserver("TsonCustomDefaults")

    @app.post("/")
    def endpoint():
        request.tsonify({"value": "{<customdt>:%value%}"})
        return jsonify({"value": request.tson.value})

    response = json_request(app, {"value": value})

    assert status_code(response) == 200
    assert json.loads(response["body"]) == {"value": value}


@pytest.mark.parametrize(
    "template",
    [
        [],
        {"value": "not a Tsonify marker"},
        {"value": "{<missing>:%value%}"},
        {"value": "{<int>:%same%}", "other": "{<str>:%same%}"},
        {"value": "{<str>:%class%}"},
        {"value": "{<str>:%_private%}"},
    ],
)
def test_invalid_templates_return_http_400(template):
    app = NXserver("TsonInvalidTemplate")

    @app.post("/")
    def endpoint():
        request.tsonify(template)
        return jsonify({"ok": True})

    response = json_request(app, {"value": "x", "other": "y"})

    assert status_code(response) == 400
    assert json.loads(response["body"])["error"] == "Bad Request"


def test_json_request_access_and_jsonify_remain_unchanged():
    app = NXserver("TsonCompatibility")

    @app.post("/")
    def endpoint():
        return jsonify({"payload": request.json})

    response = json_request(app, {"original": True})

    assert status_code(response) == 200
    assert json.loads(response["body"]) == {"payload": {"original": True}}


def test_concurrent_requests_have_isolated_tson_values():
    app = NXserver("TsonIsolation")
    both_entered = threading.Barrier(2)

    @app.post("/")
    def endpoint():
        request.tsonify({"value": "{<str>:%value%}"})
        both_entered.wait(timeout=3)
        return jsonify({"value": request.tson.value})

    def send(value):
        response = json_request(app, {"value": value})
        return status_code(response), json.loads(response["body"])

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = executor.map(send, ("first", "second"))

    assert first == (200, {"value": "first"})
    assert second == (200, {"value": "second"})


def test_tson_data_supports_mapping_access_and_returns_copy():
    app = NXserver("TsonMapping")

    @app.post("/")
    def endpoint():
        data = request.tsonify({"value": "{<int>:%count%}"})
        values = data.to_dict()
        values["count"] = 99
        return jsonify({"attribute": data.count, "item": data["count"]})

    response = json_request(app, {"value": 4})

    assert json.loads(response["body"]) == {"attribute": 4, "item": 4}
