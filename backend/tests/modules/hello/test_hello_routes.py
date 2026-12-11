import json

from fastapi.testclient import TestClient

from app.openapi import render


# spec: HELLO-1
def test_hello_greets_by_name(client: TestClient) -> None:
    assert client.get("/hello", params={"name": "Ada"}).json() == {"message": "Hello, Ada!"}


# spec: HELLO-1
def test_hello_without_a_name_greets_the_world(client: TestClient) -> None:
    assert client.get("/hello").json() == {"message": "Hello, world!"}


# spec: HELLO-2
def test_a_name_longer_than_80_characters_is_refused(client: TestClient) -> None:
    assert client.get("/hello", params={"name": "a" * 81}).status_code == 422


# spec: HELLO-4
def test_the_description_names_the_hello_route() -> None:
    assert "/hello" in json.loads(render())["paths"]
