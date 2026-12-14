import io
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from Nexa.nxlang import InterIOERR, ModuleERR, NXLang, interlib


class EchoHandler(BaseHTTPRequestHandler):
    """Small local server used by the InterIO tests."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _request_body(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        return self.rfile.read(length) if length else b""

    def _respond(self, status, payload=b"", content_type="text/plain"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if self.command != "HEAD" and payload:
            self.wfile.write(payload)

    def _handle(self):
        path = self.path.split("?", 1)[0]
        if path == "/slow":
            time.sleep(1.0)
        if path == "/json":
            self._respond(200, b'{"ok": true, "n": 3}', "application/json")
            return
        if path == "/badjson":
            self._respond(200, b"not json", "application/json")
            return
        if path == "/missing":
            self._respond(404, b"missing", "text/plain")
            return
        body = self._request_body()
        data = {
            "method": self.command,
            "path": self.path,
            "headers": dict(self.headers),
            "body": body.decode("utf-8", "replace"),
        }
        self._respond(200, json.dumps(data).encode("utf-8"), "application/json")

    do_GET = _handle
    do_POST = _handle
    do_PUT = _handle
    do_PATCH = _handle
    do_DELETE = _handle
    do_HEAD = _handle
    do_OPTIONS = _handle


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    """The timeout test intentionally aborts a connection; keep output clean."""

    def handle_error(self, request, client_address):
        pass


@pytest.fixture(scope="module")
def base_url():
    server = QuietThreadingHTTPServer(("127.0.0.1", 0), EchoHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def run_nx(source):
    stream = io.StringIO()
    NXLang(stream=stream).run(source)
    return stream.getvalue()


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


# ---------------------------------------------------------------------------
# Bootstrap module
# ---------------------------------------------------------------------------


def test_bootstrap_module_is_internal_and_not_a_python_import():
    with pytest.raises(ModuleERR, match="_inter_lib_bootstrap"):
        run_nx("include <<_inter_lib_bootstrap_missing>> as ilb\n")


def test_bootstrap_module_can_be_included_as_internal_module(base_url):
    source = f"""
include <<_inter_lib_bootstrap>> as ilb
r = ilb.fetch("GET", "{base_url}/get")
print(r.status)
"""
    assert run_nx(source) == "200\n"


# ---------------------------------------------------------------------------
# Basic requests and shortcuts
# ---------------------------------------------------------------------------


def test_get_request(base_url):
    source = f"""
include <interio> as io
r = io.get("{base_url}/get")
print(r.status)
print(r.ok)
print(r.json()["method"])
print(r.url)
"""
    output = run_nx(source).splitlines()
    assert output[0] == "200"
    assert output[1] == "True"
    assert output[2] == "GET"
    assert output[3] == f"{base_url}/get"


def test_post_request_with_a_body(base_url):
    source = f"""
include <interio> as io
r = io.post("{base_url}/post", "hello body")
print(r.status)
print(r.json()["method"])
print(r.json()["body"])
"""
    assert run_nx(source) == "200\nPOST\nhello body\n"


def test_custom_headers(base_url):
    source = f"""
include <interio> as io
r = io.get("{base_url}/get", [["X-Test", "yes"], ["Accept", "application/json"]])
print(r.json()["headers"]["X-Test"])
print(r.json()["headers"]["Accept"])
"""
    assert run_nx(source) == "yes\napplication/json\n"


def test_query_parameters(base_url):
    source = f"""
include <interio> as io
r = io.get("{base_url}/get", None, [["q", "nx"], ["n", 2]])
print(r.json()["path"])
"""
    assert run_nx(source) == "/get?q=nx&n=2\n"


def test_json_response_decoding(base_url):
    source = f"""
include <interio> as io
r = io.get("{base_url}/json")
data = r.json()
print(data["ok"])
print(data["n"])
"""
    assert run_nx(source) == "True\n3\n"


def test_invalid_json_raises_interioerr(base_url):
    source = f"""
include <interio> as io
do {{
    r = io.get("{base_url}/badjson")
    r.json()
}}
unless InterIOERR as e {{
    print("invalid json")
}}
"""
    assert run_nx(source) == "invalid json\n"


# ---------------------------------------------------------------------------
# HTTP status versus transport errors
# ---------------------------------------------------------------------------


def test_http_404_still_returns_a_response(base_url):
    source = f"""
include <interio> as io
r = io.get("{base_url}/missing")
print(r.status)
print(r.ok)
print(r.reason)
print(r.text)
"""
    assert run_nx(source) == "404\nFalse\nNot Found\nmissing\n"


def test_invalid_url_raises_interioerr(base_url):
    source = """
include <interio> as io
do {
    io.get("not-a-url")
}
unless InterIOERR as e {
    print("invalid url")
}
"""
    assert run_nx(source) == "invalid url\n"

    with pytest.raises(InterIOERR, match="Invalid URL"):
        interlib.get("ftp://example.com")


def test_connection_failure_raises_interioerr():
    source = f"""
include <interio> as io
do {{
    io.get("http://127.0.0.1:{free_port()}/")
}}
unless InterIOERR as e {{
    print("connection failed")
}}
"""
    assert run_nx(source) == "connection failed\n"


def test_timeout_raises_interioerr(base_url):
    source = f"""
include <interio> as io
do {{
    io.fetch("GET", "{base_url}/slow", None, None, None, 0.2)
}}
unless InterIOERR as e {{
    print("timed out")
}}
"""
    assert run_nx(source) == "timed out\n"


def test_invalid_http_method_raises_interioerr(base_url):
    source = f"""
include <interio> as io
do {{
    io.fetch("TRACE", "{base_url}/get")
}}
unless InterIOERR as e {{
    print("invalid method")
}}
"""
    assert run_nx(source) == "invalid method\n"


def test_unsupported_body_type_raises_interioerr(base_url):
    with pytest.raises(InterIOERR, match="Unsupported request body type"):
        interlib.post(f"{base_url}/post", object())


# ---------------------------------------------------------------------------
# Response API
# ---------------------------------------------------------------------------


def test_response_properties_are_available_in_nxlang(base_url):
    source = f"""
include <interio> as io
r = io.get("{base_url}/json")
print(r.status == 200)
print(r.ok)
print(r.reason)
print(r.url)
print(len(r.content) > 0)
print(r.headers["Content-Type"])
print(r.text)
"""
    assert run_nx(source) == (
        "True\nTrue\nOK\n"
        f"{base_url}/json\nTrue\napplication/json\n"
        '{"ok": true, "n": 3}\n'
    )


def test_response_properties(base_url):
    response = interlib.get(f"{base_url}/json")

    assert response.status == 200
    assert response.ok is True
    assert response.reason == "OK"
    assert response.url == f"{base_url}/json"
    assert isinstance(response.headers, dict)
    assert response.headers["Content-Type"] == "application/json"
    assert isinstance(response.content, bytes)
    assert b'"n": 3' in response.content
    assert 'n' in response.json()
    assert response.json()["n"] == 3
    assert "HTTPResponse" in repr(response)


def test_all_http_shortcut_functions(base_url):
    source = f"""
include <interio> as io
print(io.get("{base_url}/get").json()["method"])
print(io.post("{base_url}/post", "x").json()["method"])
print(io.put("{base_url}/put", "x").json()["method"])
print(io.patch("{base_url}/patch", "x").json()["method"])
print(io.delete("{base_url}/delete").json()["method"])
print(io.head("{base_url}/head").status)
print(io.options("{base_url}/options").json()["method"])
"""
    assert run_nx(source) == "GET\nPOST\nPUT\nPATCH\nDELETE\n200\nOPTIONS\n"


def test_fetch_accepts_full_request_configuration(base_url):
    source = f"""
include <interio> as io
    r = io.fetch("POST", "{base_url}/submit", [["X-Token", "abc"]], [["page", 2]], "payload", 10)

print(r.status)
print(r.json()["method"])
print(r.json()["path"])
print(r.json()["headers"]["X-Token"])
print(r.json()["body"])
"""
    assert run_nx(source) == "200\nPOST\n/submit?page=2\nabc\npayload\n"

