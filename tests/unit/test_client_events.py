"""The collector for browsers' faults: merged by app and fingerprint, each batch counted once."""

import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from strataagent import clientevents


def batch(
    batch_id: str, count: int = 2, sent: str = "2026-12-29T08:00:00Z", age: int = 0, fingerprint: str = "slow|a|"
) -> dict[str, Any]:
    at = (datetime.datetime.fromisoformat(sent) - datetime.timedelta(seconds=age)).isoformat()
    group = {
        "fingerprint": fingerprint,
        "kind": "slow",
        "message": "POST /api/attempts",
        "count": count,
        "first": at,
        "last": at,
        "sample": {"page": "/play", "ms": 18000, "trail": [{"at": sent, "request": "GET /api/a", "ms": 5}]},
    }
    return {"id": batch_id, "app": "flashtap", "agent": "tablet", "sentAt": sent, "dropped": 0, "events": [group]}


def test_a_batch_is_counted_once_and_later_ones_merge(client: TestClient):
    for body in (batch("a" * 32), batch("a" * 32), batch("b" * 32, count=3)):
        assert client.post("/api/client-events", json=body).status_code == 204
    [row] = client.get("/api/client-events").json()
    assert (row["app"], row["count"], row["sample"]["ms"]) == ("flashtap", 5, 18000)
    assert client.get("/api/client-events?app=other").json() == []


def test_a_resolved_fault_seen_again_reopens(client: TestClient):
    client.post("/api/client-events", json=batch("a" * 32))
    [row] = client.get("/api/client-events").json()
    done = client.patch(f"/api/client-events/{row['id']}", json={"status": "resolved"})
    assert done.json()["status"] == "resolved"
    client.post("/api/client-events", json=batch("d" * 32, sent="2026-12-29T08:00:00Z", age=3600))
    assert client.get("/api/client-events").json()[0]["status"] == "resolved"  # older than what resolved it
    client.post("/api/client-events", json=batch("c" * 32))
    assert client.get("/api/client-events").json()[0]["status"] == "open"
    assert client.patch("/api/client-events/999", json={"status": "resolved"}).status_code == 404


def test_a_full_table_drops_a_resolved_fault_for_a_new_one(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(clientevents, "MAX_ROWS", 2)
    for i, name in enumerate("abc"):
        client.post("/api/client-events", json=batch(name * 32, fingerprint=name))
        if i == 1:
            [first] = [r for r in client.get("/api/client-events").json() if r["id"] == 1]
            client.patch(f"/api/client-events/{first['id']}", json={"status": "resolved"})
    assert sorted(r["id"] for r in client.get("/api/client-events").json()) == [2, 3]
