import builtins
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from wsgiref.util import setup_testing_defaults

import pytest

from Nexa import NXserver, jsonify, request
from Nexa.tson import (
    DATAtype,
    TemplateError,
    ValidationError,
    any,
    bool,
    dict,
    float,
    integer,
    null,
    optany,
    optbool,
    optfloat,
    optint,
    optstr,
    parse,
    string,
)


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


class optional_custom(DATAtype):
    opt = True

    def __called__(self):
        return self.defaults(string)

    def __validate__(self, value):
        return isinstance(value, builtins.str) and len(value) >= 3


class required_custom(DATAtype):
    def __called__(self):
        return self.defaults(integer)

    def __validate__(self, value):
        return isinstance(value, builtins.int) and value > 0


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
        for data_type in (
            string,
            integer,
            float,
            bool,
            any,
            null,
            dict,
            optstr,
            optint,
            optfloat,
            optbool,
            optany,
        )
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


def test_required_optional_and_required_position_modifiers():
    result = parse(
        {"username": "{<str>:%username%}", "age": "{<opt:int>:%age%}"},
        {"username": "Faizan"},
    )
    assert result.username == "Faizan"
    assert "age" not in result.to_dict()

    result = parse(
        {"username": "{<str>:%username%}", "age": "{<opt:int>:%age%}"},
        {"username": "Faizan", "age": 20},
    )
    assert result.age == 20

    with pytest.raises(ValidationError, match="Missing required field 'age'"):
        parse(
            {"username": "{<str>:%username%}", "age": "{<int:opt>:%age%}"},
            {"username": "Faizan"},
        )


def test_optional_field_without_variable_is_not_extracted():
    result = parse({"age": "{<opt:int>}"}, {"age": 20})
    assert result.to_dict() == {}

    result = parse({"age": "{<opt:int>}"}, {})
    assert result.to_dict() == {}

    result = parse({"value": "{<int>}"}, {"value": 7})
    assert result.to_dict() == {}


@pytest.mark.parametrize(
    ("datatype", "value"),
    [
        (optstr, "text"),
        (optstr, None),
        (optint, 7),
        (optint, None),
        (optfloat, 2.5),
        (optfloat, None),
        (optbool, True),
        (optbool, None),
        (optany, None),
        (optany, {"nested": [1, True, None]}),
        (null, None),
        (dict, {"role": "admin", "active": True}),
    ],
)
def test_nullable_and_dictionary_builtin_types(datatype, value):
    data = parse({"value": "{<" + datatype.__name__ + ">:%value%}"}, {"value": value})
    assert data.value is value


@pytest.mark.parametrize(
    ("datatype", "value"),
    [
        ("null", 0),
        ("dict", []),
        ("dict", {1: "bad-key"}),
        ("dict", {"bad": {1: "bad-key"}}),
        ("dict", {"bad": object()}),
        ("dict", {"bad": builtins.float("inf")}),
        ("optint", True),
        ("optfloat", 2),
        ("optfloat", True),
        ("optfloat", builtins.float("inf")),
        ("optbool", 1),
        ("optstr", 1),
        ("optany", object()),
        ("optany", {"bad": object()}),
    ],
)
def test_nullable_dict_and_json_values_reject_invalid_payloads(datatype, value):
    with pytest.raises(ValidationError):
        parse({"value": "{<" + datatype + ">:%value%}"}, {"value": value})


@pytest.mark.parametrize(
    "modifier",
    ["str", "int", "float", "bool", "any", "null", "dict",
     "optstr", "optint", "optfloat", "optbool", "optany", "optional_custom"],
)
def test_optional_modifier_supports_every_builtin_and_custom_type(modifier):
    result = parse({"value": "{<opt:" + modifier + ">}"}, {})
    assert result.to_dict() == {}


@pytest.mark.parametrize(
    ("datatype", "valid_value", "invalid_value"),
    [
        ("str", "text", 1),
        ("int", 7, True),
        ("float", 2.5, 2),
        ("bool", True, 1),
        ("any", {"nested": [1, None]}, object()),
        ("null", None, 0),
        ("dict", {"key": True}, []),
        ("optstr", None, 1),
        ("optint", None, True),
        ("optfloat", None, builtins.float("inf")),
        ("optbool", None, 1),
        ("optany", None, object()),
    ],
)
def test_optional_modifier_validates_supplied_builtin_values(
    datatype, valid_value, invalid_value
):
    assert parse(
        {"value": "{<opt:" + datatype + ">:%value%}"}, {"value": valid_value}
    ).value is valid_value
    with pytest.raises(ValidationError):
        parse(
            {"value": "{<opt:" + datatype + ">:%value%}"}, {"value": invalid_value}
        )


def test_optional_and_required_custom_datatypes():
    assert parse(
        {"name": "{<opt:optional_custom>:%name%}"}, {}
    ).to_dict() == {}
    assert parse(
        {"name": "{<opt:optional_custom>:%name%}"}, {"name": "Ada"}
    ).name == "Ada"

    with pytest.raises(ValidationError):
        parse(
            {"name": "{<opt:optional_custom>:%name%}"}, {"name": "A"}
        )
    with pytest.raises(ValidationError):
        parse(
            {"name": "{<optional_custom:opt>:%name%}"}, {}
        )
    assert parse(
        {"count": "{<required_custom>:%count%}"}, {"count": 3}
    ).count == 3
    with pytest.raises(ValidationError):
        parse(
            {"count": "{<required_custom>:%count%}"}, {"count": 0}
        )


def test_class_level_opt_is_distinct_from_template_modifier():
    assert parse({"name": "{<optional_custom>:%name%}"}, {}).to_dict() == {}
    with pytest.raises(ValidationError):
        parse({"name": "{<optional_custom:opt>:%name%}"}, {})


@pytest.mark.parametrize(
    "template",
    [
        {"value": "{<opt>:%value%}"},
        {"value": "{<opt:int:extra>%value%}"},
        {"value": "{<int>:%value%:extra}"},
        {"value": "{<int:%value%}"},
        {"value": "{<int>:%value"},
        {"value": "{<missing>:%value%}"},
    ],
)
def test_invalid_optional_and_modifier_syntax(template):
    with pytest.raises(TemplateError):
        parse(template, {"value": 1})
