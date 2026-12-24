"""The command line's calls to the running service."""

import json
import urllib.error
import urllib.request
from typing import Any


class ServiceError(RuntimeError):
    pass


def call(url: str, body: dict[str, object] | None = None, *, timeout: float = 600) -> dict[str, Any]:
    """GET `url`, or POST `body` to it, and return the JSON answer. Queueing can take minutes (a brief is prepared first)."""
    if not url.startswith(("http://", "https://")):
        raise ServiceError(f"The service address must be http(s), not {url!r}.")
    request = urllib.request.Request(  # noqa: S310 - the scheme is checked above
        url,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:  # noqa: S310
            return json.load(answer)
    except urllib.error.HTTPError as e:
        raise ServiceError(f"The service refused ({e.code}): {e.read().decode(errors='replace')[:2000]}") from e
    except OSError as e:
        raise ServiceError(f"Cannot reach the service at {url}: {e}. Is strata-agent.service running?") from e
