from tests.conftest import make_user


def test_item_crud(client, auth_headers):
    r = client.post("/items", json={"title": "first", "description": "d"}, headers=auth_headers)
    assert r.status_code == 201
    item_id = r.json()["id"]

    assert client.get(f"/items/{item_id}", headers=auth_headers).json()["title"] == "first"
    assert len(client.get("/items", headers=auth_headers).json()) == 1

    r = client.put(f"/items/{item_id}", json={"title": "new"}, headers=auth_headers)
    assert r.json()["title"] == "new"

    assert client.delete(f"/items/{item_id}", headers=auth_headers).status_code == 204
    assert client.get(f"/items/{item_id}", headers=auth_headers).status_code == 404


def test_users_cannot_access_each_others_items(client, auth_headers):
    item_id = client.post("/items", json={"title": "secret"}, headers=auth_headers).json()["id"]
    bob = make_user(client, "bob", "another-long-password")
    assert client.get(f"/items/{item_id}", headers=bob).status_code == 404
    assert client.put(f"/items/{item_id}", json={"title": "x"}, headers=bob).status_code == 404
    assert client.delete(f"/items/{item_id}", headers=bob).status_code == 404
    assert client.get("/items", headers=bob).json() == []


def test_item_validation_and_pagination(client, auth_headers):
    assert client.post("/items", json={"title": ""}, headers=auth_headers).status_code == 422
    assert client.post("/items", json={"title": "x" * 101}, headers=auth_headers).status_code == 422
    for i in range(3):
        client.post("/items", json={"title": f"t{i}"}, headers=auth_headers)
    assert len(client.get("/items?limit=2", headers=auth_headers).json()) == 2
    assert client.get("/items?limit=1000", headers=auth_headers).status_code == 422


def test_sql_injection_payload_is_inert(client, auth_headers):
    payload = "'; DROP TABLE items; --"
    r = client.post("/items", json={"title": payload}, headers=auth_headers)
    assert r.status_code == 201
    assert client.get("/items", headers=auth_headers).json()[0]["title"] == payload
