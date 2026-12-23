"""Contrôle HTTP réel des services Ohana.

`systemctl is-active` ne suffit pas : le 4 décembre 2026, Vision était « active »
et répondait 500 à toutes les requêtes. Une unité `Type=simple` est aussi vue
active pendant les premières secondes d'un service qui va tomber.
"""

from __future__ import annotations

import http.client
import ssl
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ohana_installer.administration import (
    AGENT_CONFIGURATION_PATH,
    AGENT_TOKEN_PATH,
    VISION_CONFIGURATION_PATH,
)

REQUEST_TIMEOUT_SECONDS = 5.0
RETRY_INTERVAL_SECONDS = 2.0


@dataclass(frozen=True)
class HealthEndpoint:
    """Adresse locale d'un service et chemins qui doivent répondre."""

    host: str
    port: int
    paths: tuple[str, ...]
    headers: dict[str, str] = field(default_factory=dict, repr=False)
    https_port: int | None = None


type EndpointResolver = Callable[[str], HealthEndpoint | None]


def resolve_endpoint(
    identifier: str,
    *,
    agent_configuration_path: Path = AGENT_CONFIGURATION_PATH,
    agent_token_path: Path = AGENT_TOKEN_PATH,
    vision_configuration_path: Path = VISION_CONFIGURATION_PATH,
) -> HealthEndpoint | None:
    """Lire l'adresse d'un service; None s'il n'expose aucune API connue."""

    if identifier == "vision":
        server = _section(vision_configuration_path, "server")
        if server is None:
            return None
        security = _section(vision_configuration_path, "security")
        return HealthEndpoint(
            host=_local_host(server.get("host")),
            port=int(server.get("port", 8000)),
            paths=("/ui/", "/api/runtime/vitals"),
            https_port=int(security.get("https_port", 8443)) if security is not None else None,
        )

    if identifier == "agent":
        administration = _section(agent_configuration_path, "administration")
        if administration is None or not administration.get("enabled", False):
            return None
        try:
            token = agent_token_path.read_text(encoding="utf-8").strip()
        except OSError:
            token = ""
        return HealthEndpoint(
            host=_local_host(administration.get("host")),
            port=int(administration.get("port", 8765)),
            paths=("/v1/capabilities",),
            headers={"Authorization": f"Bearer {token}"} if token else {},
        )

    return None


def wait_until_healthy(
    identifiers: Iterable[str],
    *,
    timeout: float,
    interval: float = RETRY_INTERVAL_SECONDS,
    resolver: EndpointResolver = resolve_endpoint,
) -> dict[str, str]:
    """Attendre que chaque service réponde; rendre la cause de ceux qui échouent."""

    deadline = time.monotonic() + timeout
    waiting = {
        identifier: endpoint
        for identifier in identifiers
        if (endpoint := resolver(identifier)) is not None
    }

    while True:
        failures = {
            identifier: reason
            for identifier, endpoint in waiting.items()
            if (reason := _failure(endpoint)) is not None
        }
        if not failures or time.monotonic() >= deadline:
            return failures
        waiting = {identifier: waiting[identifier] for identifier in failures}
        time.sleep(interval)


def _failure(endpoint: HealthEndpoint) -> str | None:
    """Une réponse inférieure à 500 prouve que l'application traite les requêtes.

    Un 401 ou un 404 reste donc accepté : une version plus ancienne, installée avec
    `--allow-downgrade`, peut ne pas connaître un de ces chemins.
    """

    for port, path in (
        *((endpoint.port, path) for path in endpoint.paths),
        *((endpoint.https_port, path) for path in endpoint.paths if endpoint.https_port),
    ):
        connection = _connection(endpoint, port)
        try:
            connection.request("GET", path, headers=endpoint.headers)
            status = connection.getresponse().status
        except (OSError, http.client.HTTPException) as error:
            return f"aucune réponse sur le port {port} ({error or type(error).__name__})"
        finally:
            connection.close()
        if status >= 500:
            return f"HTTP {status} sur {path}"
    return None


def _connection(endpoint: HealthEndpoint, port: int) -> http.client.HTTPConnection:
    if port != endpoint.https_port:
        return http.client.HTTPConnection(endpoint.host, port, timeout=REQUEST_TIMEOUT_SECONDS)
    # Service local, aucun secret envoyé : on contrôle qu'il répond, pas son identité.
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return http.client.HTTPSConnection(
        endpoint.host, port, timeout=REQUEST_TIMEOUT_SECONDS, context=context
    )


def _section(path: Path, name: str) -> dict[str, Any] | None:
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return None
    section = document.get(name) if isinstance(document, dict) else None
    return section if isinstance(section, dict) else None


def _local_host(host: object) -> str:
    """Une écoute sur toutes les interfaces se contrôle depuis la boucle locale."""

    return "127.0.0.1" if host in (None, "", "0.0.0.0", "::") else str(host)
