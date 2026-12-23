"""Tests de chargement et de validation du manifeste."""

from __future__ import annotations

from pathlib import Path

import pytest

from ohana_installer.commands.install import _display_manifest
from ohana_installer.environment import MINIMUM_PYTHON_VERSION
from ohana_installer.manifest import (
    ManifestError,
    build_release_download_url,
    load_manifest,
    parse_manifest,
)

VALID_MANIFEST = {
    "schema_version": 1,
    "platform": {
        "name": "Ohana",
        "version": "1.0.0",
    },
    "runtime": {
        "python": {
            "minimum_version": "3.12",
        },
    },
    "profile": {
        "id": "infra-01",
        "name": "INFRA-01",
        "utilities": ["age"],
        "capabilities": {
            "dhcp": {
                "name": "Attribution des adresses IP",
                "implementation": "dnsmasq",
                "package": "dnsmasq",
                "service": "dnsmasq.service",
                "activation": "explicit",
            },
            "time-reference": {
                "name": "Référence temporelle",
                "implementation": "chrony",
                "package": "chrony",
                "service": "chrony.service",
                "activation": "automatic",
            },
        },
    },
    "components": {
        "agent": {
            "name": "Ohana-Agent",
            "repository": "cedric-HAOS/Ohana-Agent",
            "version": "1.0.0",
            "release_tag": "v1.0.0",
            "package": {
                "type": "wheel",
                "filename": "ohana_agent-1.0.0-py3-none-any.whl",
            },
            "configuration": {
                "directory": "/etc/ohana-agent",
                "files": [
                    {
                        "source": "shikamaru.yaml",
                        "destination": "shikamaru.yaml",
                    },
                    {
                        "source": "infrastructure.yaml",
                        "destination": "infrastructure.yaml",
                    },
                    {
                        "source": "dns.yaml",
                        "destination": "plugins/dns.yaml",
                    },
                ],
            },
            "service": {
                "filename": "ohana-agent.service",
                "description": "Ohana Agent",
                "user": "ohana",
                "group": "ohana",
                "working_directory": "/opt/ohana-agent",
                "executable": "/opt/ohana-agent/venv/bin/ohana-agent",
                "arguments": [
                    "--config",
                    "/etc/ohana-agent/shikamaru.yaml",
                    "--infrastructure",
                    "/etc/ohana-agent/infrastructure.yaml",
                    "--dns-config",
                    "/etc/ohana-agent/plugins/dns.yaml",
                ],
            },
        },
        "vision": {
            "name": "Ohana-Vision",
            "repository": "cedric-HAOS/Ohana-Vision",
            "version": "1.0.0",
            "release_tag": "v1.0.0",
            "package": {
                "type": "wheel",
                "filename": "ohana_vision-1.0.0-py3-none-any.whl",
            },
            "service": {
                "filename": "ohana-vision.service",
                "description": "Ohana Vision",
                "user": "ohana",
                "group": "ohana",
                "working_directory": "/opt/ohana-vision",
                "executable": "/opt/ohana-vision/venv/bin/ohana-vision",
                "arguments": [],
            },
        },
    },
    "compatibility": {
        "operating_system": {
            "family": "Linux",
            "service_manager": "systemd",
        },
    },
}


def test_parse_manifest_returns_validated_manifest() -> None:
    manifest = parse_manifest(VALID_MANIFEST)

    assert manifest.schema_version == 1
    assert manifest.platform_name == "Ohana"
    assert manifest.platform_version == "1.0.0"
    assert manifest.runtime.minimum_python_version == "3.12"
    assert manifest.compatibility.operating_system_family == "Linux"
    assert manifest.compatibility.service_manager == "systemd"
    assert manifest.profile is not None
    assert manifest.profile.identifier == "infra-01"
    assert manifest.profile.utilities == ("age",)
    assert tuple(capability.identifier for capability in manifest.profile.capabilities) == (
        "dhcp",
        "time-reference",
    )

    assert len(manifest.components) == 2
    assert manifest.components[0].identifier == "agent"
    assert manifest.components[1].identifier == "vision"


def test_load_manifest_reads_yaml_file(tmp_path: Path) -> None:
    manifest_path = tmp_path / "release-manifest.yaml"
    manifest_path.write_text(
        """
schema_version: 1

platform:
  name: Ohana
  version: "1.0.0"

runtime:
  python:
    minimum_version: "3.12"

components:
  agent:
    name: Ohana-Agent
    repository: cedric-HAOS/Ohana-Agent
    version: "1.0.0"
    release_tag: v1.0.0
    package:
      type: wheel
      filename: ohana_agent-1.0.0-py3-none-any.whl

compatibility:
  operating_system:
    family: Linux
    service_manager: systemd
""".strip(),
        encoding="utf-8",
    )

    manifest = load_manifest(manifest_path)

    assert manifest.platform_version == "1.0.0"
    assert manifest.components[0].name == "Ohana-Agent"


def test_load_manifest_fails_when_file_does_not_exist(
    tmp_path: Path,
) -> None:
    manifest_path = tmp_path / "missing.yaml"

    with pytest.raises(ManifestError, match="Impossible de lire"):
        load_manifest(manifest_path)


def test_load_manifest_fails_with_invalid_yaml(tmp_path: Path) -> None:
    manifest_path = tmp_path / "invalid.yaml"
    manifest_path.write_text(
        "platform: [invalid",
        encoding="utf-8",
    )

    with pytest.raises(ManifestError, match="YAML invalide"):
        load_manifest(manifest_path)


def test_parse_manifest_rejects_invalid_schema_version() -> None:
    raw_manifest = {
        **VALID_MANIFEST,
        "schema_version": 2,
    }

    with pytest.raises(
        ManifestError,
        match="Version de schéma non prise en charge",
    ):
        parse_manifest(raw_manifest)


def test_parse_manifest_rejects_missing_platform() -> None:
    raw_manifest = dict(VALID_MANIFEST)
    raw_manifest.pop("platform")

    with pytest.raises(
        ManifestError,
        match="platform doit être un objet YAML",
    ):
        parse_manifest(raw_manifest)


def test_parse_manifest_rejects_empty_components() -> None:
    raw_manifest = {
        **VALID_MANIFEST,
        "components": {},
    }

    with pytest.raises(
        ManifestError,
        match="components ne peut pas être vide",
    ):
        parse_manifest(raw_manifest)


def test_parse_manifest_rejects_unsafe_capability_activation() -> None:
    raw_manifest = {
        **VALID_MANIFEST,
        "profile": {
            **VALID_MANIFEST["profile"],
            "capabilities": {
                "dhcp": {
                    **VALID_MANIFEST["profile"]["capabilities"]["dhcp"],
                    "activation": "immediate",
                }
            },
        },
    }

    with pytest.raises(ManifestError, match=r"automatic.*explicit"):
        parse_manifest(raw_manifest)


def test_parse_manifest_rejects_invalid_repository() -> None:
    raw_manifest = {
        **VALID_MANIFEST,
        "components": {
            "agent": {
                **VALID_MANIFEST["components"]["agent"],
                "repository": "Ohana-Agent",
            },
        },
    }

    with pytest.raises(
        ManifestError,
        match="owner/repository",
    ):
        parse_manifest(raw_manifest)


@pytest.mark.parametrize(
    "repository",
    [
        "../Ohana-Agent",
        "cedric-HAOS/../Ohana-Agent",
        "cedric HAOS/Ohana-Agent",
    ],
)
def test_parse_manifest_rejects_unsafe_repository(repository: str) -> None:
    raw_manifest = {
        **VALID_MANIFEST,
        "components": {
            "agent": {
                **VALID_MANIFEST["components"]["agent"],
                "repository": repository,
            },
        },
    }

    with pytest.raises(
        ManifestError,
        match="owner/repository",
    ):
        parse_manifest(raw_manifest)


def test_parse_manifest_rejects_non_wheel_package() -> None:
    raw_manifest = {
        **VALID_MANIFEST,
        "components": {
            "agent": {
                **VALID_MANIFEST["components"]["agent"],
                "package": {
                    "type": "archive",
                    "filename": "ohana-agent.tar.gz",
                },
            },
        },
    }

    with pytest.raises(
        ManifestError,
        match="doit être égal à 'wheel' ou 'static'",
    ):
        parse_manifest(raw_manifest)


def test_parse_manifest_accepts_static_component() -> None:
    raw_manifest = {
        **VALID_MANIFEST,
        "components": {
            "shizune": {
                "name": "Ohana-Shizune",
                "repository": "cedric-HAOS/Ohana-Shizune",
                "version": "0.1.0",
                "release_tag": "v0.1.0",
                "package": {
                    "type": "static",
                    "filename": "shizune-pwa-0.1.0.tar.gz",
                },
                "static": {"directory": "/var/www/shizune"},
            }
        },
    }

    manifest = parse_manifest(raw_manifest)

    assert manifest.components[0].package.type == "static"
    assert manifest.components[0].static is not None
    assert manifest.components[0].static.directory == Path("/var/www/shizune")


def test_parse_manifest_rejects_invalid_wheel_filename() -> None:
    raw_manifest = {
        **VALID_MANIFEST,
        "components": {
            "agent": {
                **VALID_MANIFEST["components"]["agent"],
                "package": {
                    "type": "wheel",
                    "filename": "ohana-agent.tar.gz",
                },
            },
        },
    }

    with pytest.raises(
        ManifestError,
        match=r"fichier \.whl",
    ):
        parse_manifest(raw_manifest)


def test_parse_manifest_rejects_package_path() -> None:
    raw_manifest = {
        **VALID_MANIFEST,
        "components": {
            "agent": {
                **VALID_MANIFEST["components"]["agent"],
                "package": {
                    "type": "wheel",
                    "filename": "../agent.whl",
                },
            },
        },
    }

    with pytest.raises(
        ManifestError,
        match="simple nom de fichier",
    ):
        parse_manifest(raw_manifest)


def test_parse_manifest_rejects_release_tag_version_mismatch() -> None:
    raw_manifest = {
        **VALID_MANIFEST,
        "components": {
            "agent": {
                **VALID_MANIFEST["components"]["agent"],
                "release_tag": "v2.0.0",
            },
        },
    }

    with pytest.raises(
        ManifestError,
        match="doit correspondre à la version",
    ):
        parse_manifest(raw_manifest)


def test_build_release_download_url() -> None:
    manifest = parse_manifest(VALID_MANIFEST)
    component = manifest.components[0]

    url = build_release_download_url(component)

    assert url == (
        "https://github.com/cedric-HAOS/Ohana-Agent/releases/download/"
        "v1.0.0/ohana_agent-1.0.0-py3-none-any.whl"
    )


def test_repository_manifest_is_valid() -> None:
    repository_root = Path(__file__).resolve().parents[1]
    manifest_path = repository_root / "config" / "release-manifest.yaml"

    manifest = load_manifest(manifest_path)

    assert manifest.platform_name == "Ohana"
    assert manifest.platform_version == "1.0.171"
    assert manifest.runtime.minimum_python_version == "3.13"
    assert any(pin.startswith("fastapi==") for pin in manifest.runtime.python_constraints)
    assert {component.identifier for component in manifest.components} == {
        "agent",
        "vision",
        "shizune",
    }
    assert manifest.profile is not None
    assert manifest.profile.identifier == "infra-01"
    assert tuple(
        (capability.identifier, capability.package, capability.activation)
        for capability in manifest.profile.capabilities
    ) == (
        ("dhcp", "dnsmasq", "explicit"),
        ("adguard-sync", "adguardhome-sync", "explicit"),
        ("time-reference", "chrony", "automatic"),
    )

    agent = next(component for component in manifest.components if component.identifier == "agent")
    vision = next(
        component for component in manifest.components if component.identifier == "vision"
    )

    assert agent.version == "1.64.1"
    assert agent.release_tag == "v1.64.1"
    assert agent.package.filename == ("ohana_agent-1.64.1-py3-none-any.whl")
    assert agent.configuration is not None
    assert agent.service is not None
    assert agent.service.user == "ohana-agent"
    assert agent.service.group == "ohana-agent"
    assert tuple(
        (configuration_file.source, configuration_file.destination.as_posix())
        for configuration_file in agent.configuration.files
    ) == (
        ("shikamaru.example.yaml", "shikamaru.yaml"),
        ("infrastructure.example.yaml", "infrastructure.yaml"),
        ("dns.example.yaml", "plugins/dns.yaml"),
        ("adguard-sync.example.yaml", "plugins/adguard-sync.yaml"),
        ("ntp.example.yaml", "plugins/ntp.yaml"),
        ("mqtt.example.yaml", "plugins/mqtt.yaml"),
        ("network.example.yaml", "plugins/network.yaml"),
        ("dhcp.example.yaml", "plugins/dhcp.yaml"),
        ("backup.example.yaml", "plugins/backup.yaml"),
        ("wireguard.example.yaml", "plugins/wireguard.yaml"),
        ("home-assistant-telemetry.example.yaml", "plugins/home-assistant-telemetry.yaml"),
        ("teleinformation.example.yaml", "plugins/teleinformation.yaml"),
        ("zwave.example.yaml", "plugins/zwave.yaml"),
        ("power-plug.example.yaml", "plugins/power-plug.yaml"),
    )
    assert agent.service.arguments == (
        "--config",
        "/etc/ohana-agent/shikamaru.yaml",
        "--infrastructure",
        "/etc/ohana-agent/infrastructure.yaml",
        "--dns-config",
        "/etc/ohana-agent/plugins/dns.yaml",
        "--adguard-sync-config",
        "/etc/ohana-agent/plugins/adguard-sync.yaml",
        "--ntp-config",
        "/etc/ohana-agent/plugins/ntp.yaml",
        "--mqtt-config",
        "/etc/ohana-agent/plugins/mqtt.yaml",
        "--network-config",
        "/etc/ohana-agent/plugins/network.yaml",
        "--dhcp-config",
        "/etc/ohana-agent/plugins/dhcp.yaml",
        "--backup-config",
        "/etc/ohana-agent/plugins/backup.yaml",
        "--home-assistant-telemetry-config",
        "/etc/ohana-agent/plugins/home-assistant-telemetry.yaml",
        "--teleinformation-config",
        "/etc/ohana-agent/plugins/teleinformation.yaml",
        "--wireguard-config",
        "/etc/ohana-agent/plugins/wireguard.yaml",
        "--zwave-config",
        "/etc/ohana-agent/plugins/zwave.yaml",
    )

    assert vision.version == "1.52.0"
    assert vision.release_tag == "v1.52.0"
    assert vision.package.filename == ("ohana_vision-1.52.0-py3-none-any.whl")
    assert vision.configuration is not None
    assert vision.service is not None
    assert vision.service.user == "ohana-vision"
    assert vision.service.group == "ohana-vision"
    assert tuple(
        configuration_file.source for configuration_file in vision.configuration.files
    ) == ("vision.example.yaml",)

    shizune = next(
        component for component in manifest.components if component.identifier == "shizune"
    )
    assert shizune.version == "0.7.2"
    assert shizune.package.type == "static"
    assert shizune.package.filename == "shizune-pwa-0.7.2.tar.gz"
    assert shizune.static is not None
    assert shizune.static.directory == Path("/var/www/shizune")


def test_repository_manifest_displays_age_utility(capsys) -> None:
    manifest = load_manifest(Path("config/release-manifest.yaml"))

    _display_manifest(manifest)

    assert "✓ Utilitaire de chiffrement — age" in capsys.readouterr().out


def test_repository_manifest_runtime_matches_installer() -> None:
    repository_root = Path(__file__).resolve().parents[1]
    manifest = load_manifest(repository_root / "config" / "release-manifest.yaml")
    expected_version = ".".join(str(part) for part in MINIMUM_PYTHON_VERSION)

    assert manifest.runtime.minimum_python_version == expected_version


def test_parse_manifest_reads_agent_configuration() -> None:
    manifest = parse_manifest(VALID_MANIFEST)

    agent = next(component for component in manifest.components if component.identifier == "agent")

    assert agent.configuration is not None
    assert agent.configuration.directory == Path("/etc/ohana-agent")
    assert agent.configuration.files[0].source == "shikamaru.yaml"
    assert agent.configuration.files[2].destination == Path("plugins/dns.yaml")


def test_parse_manifest_accepts_component_without_configuration() -> None:
    manifest = parse_manifest(VALID_MANIFEST)

    vision = next(
        component for component in manifest.components if component.identifier == "vision"
    )

    assert vision.configuration is None


def test_parse_manifest_rejects_relative_configuration_directory() -> None:
    raw_manifest = {
        **VALID_MANIFEST,
        "components": {
            **VALID_MANIFEST["components"],
            "agent": {
                **VALID_MANIFEST["components"]["agent"],
                "configuration": {
                    "directory": "etc/ohana-agent",
                    "files": [
                        {
                            "source": "shikamaru.yaml",
                            "destination": "shikamaru.yaml",
                        },
                    ],
                },
            },
        },
    }

    with pytest.raises(
        ManifestError,
        match="doit être un chemin absolu",
    ):
        parse_manifest(raw_manifest)


def test_parse_manifest_rejects_absolute_configuration_destination() -> None:
    raw_manifest = {
        **VALID_MANIFEST,
        "components": {
            **VALID_MANIFEST["components"],
            "agent": {
                **VALID_MANIFEST["components"]["agent"],
                "configuration": {
                    "directory": "/etc/ohana-agent",
                    "files": [
                        {
                            "source": "shikamaru.yaml",
                            "destination": "/etc/passwd",
                        },
                    ],
                },
            },
        },
    }

    with pytest.raises(
        ManifestError,
        match="destination doit être relatif",
    ):
        parse_manifest(raw_manifest)


def test_parse_manifest_rejects_parent_directory_in_destination() -> None:
    raw_manifest = {
        **VALID_MANIFEST,
        "components": {
            **VALID_MANIFEST["components"],
            "agent": {
                **VALID_MANIFEST["components"]["agent"],
                "configuration": {
                    "directory": "/etc/ohana-agent",
                    "files": [
                        {
                            "source": "shikamaru.yaml",
                            "destination": "../passwd",
                        },
                    ],
                },
            },
        },
    }

    with pytest.raises(
        ManifestError,
        match="ne peut pas contenir",
    ):
        parse_manifest(raw_manifest)


def test_parse_manifest_reads_component_services() -> None:
    manifest = parse_manifest(VALID_MANIFEST)

    agent = next(component for component in manifest.components if component.identifier == "agent")
    vision = next(
        component for component in manifest.components if component.identifier == "vision"
    )

    assert agent.service is not None
    assert agent.service.filename == "ohana-agent.service"
    assert agent.service.user == "ohana"
    assert agent.service.arguments[0] == "--config"

    assert vision.service is not None
    assert vision.service.filename == "ohana-vision.service"
    assert vision.service.arguments == ()


def _manifest_with_constraints(constraints: object) -> dict:
    runtime = {"python": {"minimum_version": "3.13", "constraints": constraints}}
    return {**VALID_MANIFEST, "runtime": runtime}


def test_manifest_reads_pinned_dependencies() -> None:
    manifest = parse_manifest(_manifest_with_constraints(["fastapi==0.141.1"]))

    assert manifest.runtime.python_constraints == ("fastapi==0.141.1",)
    # Les releases Platform publiées avant cette liste restent installables.
    assert parse_manifest(VALID_MANIFEST).runtime.python_constraints == ()


@pytest.mark.parametrize(
    "constraints",
    [
        "fastapi==0.141.1",
        [1],
        ["fastapi>=0.141"],
        ["fastapi"],
        ["--index-url=https://example.invalid/=="],
        ["fastapi==0.141.1\n--index-url https://example.invalid/"],
        ["fastapi @ https://example.invalid/fastapi.whl"],
    ],
)
def test_manifest_rejects_anything_but_exact_versions(constraints: object) -> None:
    with pytest.raises(ManifestError, match="versions exactes"):
        parse_manifest(_manifest_with_constraints(constraints))
