import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import STATIC_DIR, create_app

JS = (STATIC_DIR / "app.js").read_text()
# comments may name the banned APIs (the file header does), so only check real code
JS_CODE = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", JS, flags=re.S))
HTML = (STATIC_DIR / "index.html").read_text()


def test_root_serves_the_ui(client):
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert 'id="auth-form"' in r.text
    assert 'src="/static/app.js"' in r.text


def test_ui_csp_blocks_inline_and_third_party_code(client):
    csp = client.get("/").headers["content-security-policy"]
    assert "script-src 'self'" in csp
    assert "style-src 'self'" in csp
    assert "unsafe-inline" not in csp and "unsafe-eval" not in csp
    assert "frame-ancestors 'none'" in csp
    assert "base-uri 'none'" in csp
    assert "http" not in csp  # no external origins


def test_static_assets_get_the_same_policy(client):
    for name, ctype in (("app.js", "javascript"), ("styles.css", "text/css")):
        r = client.get(f"/static/{name}")
        assert r.status_code == 200 and ctype in r.headers["content-type"]
        assert "script-src 'self'" in r.headers["content-security-policy"]
        assert r.headers["x-content-type-options"] == "nosniff"


def test_api_responses_keep_the_strict_policy(client):
    r = client.get("/health")
    assert r.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert r.headers["cache-control"] == "no-store"


def test_static_path_traversal_is_rejected(client):
    assert client.get("/static/../config.py").status_code in (400, 404)
    assert client.get("/static/%2e%2e/config.py").status_code in (400, 404)
    assert client.get("/static/nope.js").status_code == 404


def test_html_has_no_inline_script_or_handlers():
    assert not re.search(r"<script(?![^>]*\bsrc=)", HTML), "inline <script> block found"
    assert not re.search(r"\son[a-z]+\s*=", HTML, re.I), "inline event handler found"
    assert "javascript:" not in HTML.lower()
    assert not re.search(r"(src|href)=[\"']https?://", HTML), "third-party resource found"
    assert 'lang="en"' in HTML


def test_javascript_avoids_dangerous_apis_and_browser_storage():
    banned = [
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function",
        "localStorage",
        "sessionStorage",
        "document.cookie",
    ]
    found = [b for b in banned if b in JS_CODE]
    assert not found, f"banned APIs used in app.js: {found}"
    assert not re.search(r"setAttribute\(\s*['\"]on", JS_CODE)


def test_user_content_in_api_is_json_and_not_sniffable(client, auth_headers):
    payload = "<script>alert(1)</script>"
    r = client.post("/items", json={"title": payload}, headers=auth_headers)
    assert r.status_code == 201 and r.json()["title"] == payload
    listing = client.get("/items", headers=auth_headers)
    assert listing.headers["content-type"].startswith("application/json")
    assert listing.headers["x-content-type-options"] == "nosniff"


def test_static_requests_are_labelled_not_unmatched(client):
    client.get("/static/app.js")
    client.get("/static/does-not-exist-123.js")
    body = client.get("/metrics").text
    assert 'path="/static"' in body
    assert "does-not-exist-123" not in body


def test_openapi_path_is_labelled_in_metrics(client):
    client.get("/openapi.json")
    assert 'path="/openapi.json"' in client.get("/metrics").text


def test_docs_are_available_in_dev_with_their_own_policy(client):
    r = client.get("/docs")
    assert r.status_code == 200
    assert "cdn.jsdelivr.net" in r.headers["content-security-policy"]


def test_docs_are_disabled_outside_dev(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as c:
            assert c.get("/docs").status_code == 404
            assert c.get("/").status_code == 200  # the UI itself still works
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_static_directory_contains_only_expected_files():
    names = sorted(p.name for p in Path(STATIC_DIR).iterdir())
    assert names == ["app.js", "index.html", "styles.css"]
