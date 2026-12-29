"""The collector for browsers' faults: merged by app and fingerprint, each batch counted once."""

from typing import Any

from fastapi.testclient import TestClient


def batch(batch_id: str, count: int = 2, sent: str = "2026-12-29T08:00:00Z") -> dict[str, Any]:
    group = {
        "fingerprint": "slow|POST /api/attempts|",
        "kind": "slow",
        "message": "POST /api/attempts",
        "count": count,
        "first": sent,
        "last": sent,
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
    client.post("/api/client-events", json=batch("c" * 32))
    assert client.get("/api/client-events").json()[0]["status"] == "open"
    assert client.patch("/api/client-events/999", json={"status": "resolved"}).status_code == 404
