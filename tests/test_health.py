"""Tests du contrôle HTTP des services."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from ohana_installer.health import HealthEndpoint, resolve_endpoint, wait_until_healthy


class _Service:
    def __init__(self) -> None:
        self.statuses: list[int] = [200]
        self.requests: list[tuple[str, str | None]] = []
        service = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                service.requests.append((self.path, self.headers.get("Authorization")))
                statuses = service.statuses
                self.send_response(statuses.pop(0) if len(statuses) > 1 else statuses[0])
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def endpoint(self, *paths: str) -> HealthEndpoint:
        return HealthEndpoint("127.0.0.1", self.port, paths or ("/",))


@pytest.fixture
def service() -> Iterator[_Service]:
    running = _Service()
    yield running
    running.server.shutdown()
    running.server.server_close()


def test_active_service_answering_500_is_reported(service: _Service) -> None:
    service.statuses = [500]

    failures = wait_until_healthy(
        ("vision",), timeout=0, resolver=lambda _identifier: service.endpoint("/ui/")
    )

    assert failures == {"vision": "HTTP 500 sur /ui/"}


@pytest.mark.parametrize("status", [200, 307, 401, 404])
def test_any_answer_below_500_is_healthy(service: _Service, status: int) -> None:
    service.statuses = [status]

    assert not wait_until_healthy(
        ("vision",), timeout=0, resolver=lambda _identifier: service.endpoint()
    )


def test_slow_start_is_awaited(service: _Service) -> None:
    service.statuses = [503, 503, 200]

    assert not wait_until_healthy(
        ("vision",),
        timeout=10,
        interval=0.01,
        resolver=lambda _identifier: service.endpoint(),
    )
    assert len(service.requests) == 3


def test_silent_port_is_reported(service: _Service) -> None:
    endpoint = service.endpoint()
    service.server.shutdown()
    service.server.server_close()

    failures = wait_until_healthy(("agent",), timeout=0, resolver=lambda _identifier: endpoint)

    assert f"aucune réponse sur le port {endpoint.port}" in failures["agent"]


def test_unknown_service_is_not_checked() -> None:
    assert wait_until_healthy(("shizune",), timeout=0, resolver=lambda _identifier: None) == {}


def test_endpoints_come_from_installed_configurations(tmp_path: Path) -> None:
    agent = tmp_path / "shikamaru.yaml"
    token = tmp_path / "management.token"
    vision = tmp_path / "vision.yaml"
    agent.write_text(
        "administration:\n  enabled: true\n  host: 127.0.0.1\n  port: 9001\n", encoding="utf-8"
    )
    token.write_text("secret\n", encoding="utf-8")
    vision.write_text("server:\n  host: 0.0.0.0\n  port: 9002\n", encoding="utf-8")
    paths = {
        "agent_configuration_path": agent,
        "agent_token_path": token,
        "vision_configuration_path": vision,
    }

    agent_endpoint = resolve_endpoint("agent", **paths)
    vision_endpoint = resolve_endpoint("vision", **paths)

    assert agent_endpoint is not None and vision_endpoint is not None
    assert (agent_endpoint.host, agent_endpoint.port) == ("127.0.0.1", 9001)
    assert agent_endpoint.headers == {"Authorization": "Bearer secret"}
    assert "secret" not in repr(agent_endpoint)
    assert (vision_endpoint.host, vision_endpoint.port) == ("127.0.0.1", 9002)


@pytest.mark.parametrize("content", [None, "administration:\n  enabled: false\n", "a: [", "- 1\n"])
def test_unusable_configuration_disables_the_check(tmp_path: Path, content: str | None) -> None:
    path = tmp_path / "shikamaru.yaml"
    if content is not None:
        path.write_text(content, encoding="utf-8")

    assert resolve_endpoint("agent", agent_configuration_path=path) is None
