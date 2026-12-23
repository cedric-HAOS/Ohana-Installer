"""HTTPS et connexion de Vision : certificats, activation et retour arrière."""

from __future__ import annotations

import argparse
import shutil
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from ohana_installer import vision_access
from ohana_installer.commands import vision_access as command
from ohana_installer.environment import EnvironmentCheck
from ohana_installer.health import resolve_endpoint, wait_until_healthy
from ohana_installer.vision_access import (
    VisionAccessError,
    VisionCertificates,
    add_security_section,
    renew_during_update,
    security_section,
)

OPENSSL = shutil.which("openssl")
pytestmark = pytest.mark.skipif(OPENSSL is None, reason="openssl absent")

NAME = "vision.ohana.lan"
ADDRESS = "192.168.1.10"
CONFIGURATION = "name: Ohana Vision\nserver:\n  host: 0.0.0.0\n  port: 8000\n"


@pytest.fixture
def certificates(tmp_path: Path) -> VisionCertificates:
    return VisionCertificates(
        tls_directory=tmp_path / "etc" / "tls",
        authority_directory=tmp_path / "lib" / "vision-ca",
        openssl_path=Path(OPENSSL or ""),
        secure_ownership=False,
    )


@pytest.fixture
def configuration(tmp_path: Path) -> Path:
    path = tmp_path / "vision.yaml"
    path.write_text(CONFIGURATION, encoding="utf-8")
    return path


def test_certificate_is_trusted_for_vision_only(certificates: VisionCertificates) -> None:
    assert certificates.needs_renewal()
    assert certificates.issue(name=NAME, address=ADDRESS)

    assert certificates.subject() == (NAME, ADDRESS)
    assert not certificates.needs_renewal()
    assert len(certificates.fingerprint().split(":")) == 32
    # Seuls les fichiers utiles sont près de Vision ; la clé de l'autorité n'y est pas.
    assert {path.name for path in certificates.tls_directory.iterdir()} == {
        "vision.crt",
        "vision.key",
        "ohana-vision-ca.crt",
    }
    assert {path.name for path in certificates.authority_directory.iterdir()} == {
        "ca.crt",
        "ca.key",
    }
    with pytest.raises(VisionAccessError):
        certificates.issue(name="bank.ohana.lan", address=ADDRESS)
    assert certificates.subject() == (NAME, ADDRESS)


def test_devices_keep_trusting_a_renewed_certificate(
    certificates: VisionCertificates,
) -> None:
    certificates.issue(name=NAME, address=ADDRESS)
    authority = certificates.public_authority.read_bytes()
    first = certificates.certificate.read_bytes()

    assert not certificates.issue(name=NAME, address=ADDRESS)

    assert certificates.public_authority.read_bytes() == authority
    assert certificates.certificate.read_bytes() != first


def test_update_renews_only_an_ending_certificate(
    certificates: VisionCertificates,
    configuration: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def renew() -> str | None:
        return renew_during_update(configuration_path=configuration, certificates=certificates)

    assert renew() is None
    assert not certificates.certificate.exists()

    monkeypatch.setattr(vision_access, "CERTIFICATE_DAYS", 59)
    certificates.issue(name=NAME, address=ADDRESS)
    add_security_section(configuration, name=NAME, certificates=certificates)
    monkeypatch.setattr(vision_access, "CERTIFICATE_DAYS", 825)

    assert renew() == "✓ Certificat de Vision renouvelé."
    assert renew() is None


def test_update_never_replaces_a_lost_authority(
    certificates: VisionCertificates,
    configuration: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(vision_access, "CERTIFICATE_DAYS", 59)
    certificates.issue(name=NAME, address=ADDRESS)
    add_security_section(configuration, name=NAME, certificates=certificates)
    certificates.authority_key.unlink()
    before = certificates.certificate.read_bytes()

    message = renew_during_update(configuration_path=configuration, certificates=certificates)

    assert message is not None and "vision-access" in message
    assert certificates.certificate.read_bytes() == before


def test_health_check_covers_https(
    certificates: VisionCertificates, configuration: Path, tmp_path: Path
) -> None:
    """Vision qui ne répondrait qu'en HTTP serait inutilisable : ce n'est pas sain."""
    certificates.issue(name=NAME, address=ADDRESS)

    class Handler(BaseHTTPRequestHandler):
        status = 200

        def do_GET(self) -> None:
            self.send_response(self.status)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args: object) -> None:
            pass

    class Failing(Handler):
        status = 500

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificates.certificate, certificates.private_key)
    servers = [ThreadingHTTPServer(("127.0.0.1", 0), kind) for kind in (Handler, Handler, Failing)]
    for server in servers[1:]:
        server.socket = context.wrap_socket(server.socket, server_side=True)
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    plain, secure, failing = (server.server_address[1] for server in servers)

    def reason(https_port: int) -> str | None:
        configuration.write_text(
            f"server: {{port: {plain}}}\nsecurity: {{https_port: {https_port}}}\n",
            encoding="utf-8",
        )
        return wait_until_healthy(
            ("vision",),
            timeout=0,
            resolver=lambda name: resolve_endpoint(name, vision_configuration_path=configuration),
        ).get("vision")

    try:
        assert reason(secure) is None
        assert reason(failing) == "HTTP 500 sur /ui/"
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
    assert "aucune réponse" in (reason(secure) or "")


class _House:
    """INFRA-01 sans systemd ni Vision : on note ce que la commande demande."""

    def __init__(self) -> None:
        self.help = "--set-password"
        self.password_code = 0
        self.failures: list[str | None] = []
        self.actions: list[str] = []

    def run(self, arguments: list[str], **_options: object) -> subprocess.CompletedProcess[str]:
        if arguments[-1] == "--help":
            return subprocess.CompletedProcess(arguments, 0, self.help, "")
        assert arguments[:4] == ["runuser", "-u", "ohana-vision", "--"]
        self.actions.append("password")
        return subprocess.CompletedProcess(arguments, self.password_code)

    def healthy(self, _names: tuple[str, ...], *, timeout: float) -> dict[str, str]:
        self.actions.append("check")
        reason = self.failures.pop(0) if self.failures else None
        return {"vision": reason} if reason else {}


@pytest.fixture
def house(
    certificates: VisionCertificates,
    configuration: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> _House:
    fake = _House()
    executable = tmp_path / "ohana-vision"
    executable.touch()

    class Subprocess:
        run = staticmethod(fake.run)

    monkeypatch.setattr(command, "subprocess", Subprocess)
    monkeypatch.setattr(command, "VISION_EXECUTABLE", executable)
    monkeypatch.setattr(command, "VISION_CONFIGURATION_PATH", configuration)
    monkeypatch.setattr(command, "VisionCertificates", lambda: certificates)
    monkeypatch.setattr(command, "wait_until_healthy", fake.healthy)
    monkeypatch.setattr(command, "stop_systemd_service", lambda _name: fake.actions.append("stop"))
    monkeypatch.setattr(
        command, "start_systemd_service", lambda _name: fake.actions.append("start")
    )
    monkeypatch.setattr(
        command, "check_administrator", lambda: EnvironmentCheck("Privilèges", True, "")
    )
    return fake


def _run(name: str | None = None, address: str | None = None) -> int:
    return command.run(argparse.Namespace(name=name, address=address))


def test_first_run_activates_https(
    house: _House,
    configuration: Path,
    certificates: VisionCertificates,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _run() == 0

    assert house.actions == ["password", "stop", "start", "check"]
    document = yaml.safe_load(configuration.read_text(encoding="utf-8"))
    assert document["server"] == {"host": "0.0.0.0", "port": 8000}
    assert document["security"]["public_name"] == NAME
    assert document["security"]["certificate_file"] == certificates.certificate.as_posix()
    output = capsys.readouterr().out
    assert f"https://{NAME}:8443" in output
    assert certificates.fingerprint() in output


def test_next_runs_only_change_the_password(house: _House, configuration: Path) -> None:
    _run()
    house.actions.clear()
    before = configuration.read_bytes()

    assert _run() == 0
    assert _run(name="autre.ohana.lan") == command.VISION_ACCESS_ERROR

    assert house.actions == ["password"]
    assert configuration.read_bytes() == before


def test_abandoned_password_changes_nothing(
    house: _House, configuration: Path, certificates: VisionCertificates
) -> None:
    house.password_code = 1

    assert _run() == command.VISION_ACCESS_ERROR

    assert house.actions == ["password"]
    assert configuration.read_text(encoding="utf-8") == CONFIGURATION
    assert not certificates.certificate.exists()


def test_vision_returns_to_its_previous_access_when_https_fails(
    house: _House, configuration: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    house.failures = ["aucune réponse sur le port 8443"]

    assert _run() == command.VISION_ACCESS_ERROR

    assert configuration.read_text(encoding="utf-8") == CONFIGURATION
    assert house.actions == ["password", *["stop", "start", "check"] * 2]
    assert "revenue à son accès précédent" in capsys.readouterr().out
    # Un nouvel essai réussit et réaffiche ce qu'il reste à faire.
    assert _run() == 0
    assert "ohana-vision-ca.crt" in capsys.readouterr().out


def test_older_vision_is_left_alone(house: _House, configuration: Path) -> None:
    house.help = "--config --version"

    assert _run() == command.VISION_ACCESS_ERROR

    assert house.actions == []
    assert security_section(configuration) is None


@pytest.mark.parametrize(
    ("name", "address"),
    [("vision", None), ("a b.lan", None), ("x.lan\nport: 1", None), (None, "192.168.1.999")],
)
def test_invalid_name_or_address_is_refused(
    house: _House, name: str | None, address: str | None
) -> None:
    assert _run(name=name, address=address) == command.VISION_ACCESS_ERROR
    assert house.actions == []
