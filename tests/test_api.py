import pytest
from fastapi.testclient import TestClient

from app.handoff import HandoffStore, valid_email
from app.main import create_app


@pytest.fixture
def client(bot, settings):
    app = create_app(bot=bot, handoffs=HandoffStore(settings.handoff_path))
    with TestClient(app) as c:
        yield c


def test_health(client):
    r = client.get("/health").json()
    assert r["ok"] and r["mode"] == "extractive" and r["quarantined"] == 1


def test_chat_answer_shape(client):
    r = client.post("/chat", json={"message": "How much does expedited shipping cost?"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"answer", "citations", "confidence", "needs_human", "status"}
    assert body["citations"][0]["url"].startswith("https://")


def test_chat_validation(client):
    assert client.post("/chat", json={"message": ""}).status_code == 422
    assert client.post("/chat", json={"message": "x" * 2000}).status_code == 422


def test_handoff_roundtrip(client, settings):
    r = client.post("/handoff", json={"email": "Pat@Example.com", "question": "Where is my order 123?"})
    assert r.status_code == 200 and r.json()["ticket_id"].startswith("HO-")
    rows = HandoffStore(settings.handoff_path).list_open()
    assert rows[0]["email"] == "pat@example.com"


def test_handoff_rejects_bad_email(client):
    assert client.post("/handoff", json={"email": "not-an-email", "question": "hi"}).status_code == 422


@pytest.mark.parametrize("email,ok", [("a@b.co", True), ("a@b", False), ("a..b@c.com", False), ("a b@c.com", False)])
def test_email_validation(email, ok):
    assert valid_email(email) is ok
