"""Tests de préparation du flux d'administration graphique."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from ohana_installer import administration as administration_module
from ohana_installer.administration import (
    CHRONY_RESTART_PATH_NAME,
    DHCP_RELOAD_HELPER_PATH,
    DHCP_RELOAD_PATH_NAME,
    AdministrationPreparation,
    activate_administration,
    prepare_administration,
)


@pytest.fixture(autouse=True)
def isolated_apt(tmp_path: Path, monkeypatch) -> None:
    """Never touch the real /etc/apt, whatever the machine running the tests.

    A CI runner has /usr/bin/apt-get, so a test that does not ask for apt would
    otherwise try to write /etc/apt/apt.conf.d (Permission denied).
    """
    defaults = prepare_administration.__kwdefaults__
    monkeypatch.setitem(defaults, "apt_get_executable", tmp_path / "missing-apt-get")
    monkeypatch.setitem(defaults, "apt_configuration_directory", tmp_path / "apt.conf.d")


def make_configuration_files(
    temporary_path: Path,
) -> tuple[Path, Path, Path]:
    """Créer les trois configurations nécessaires."""
    agent_directory = temporary_path / "ohana-agent"
    vision_directory = temporary_path / "ohana-vision"
    agent_directory.mkdir()
    vision_directory.mkdir()
    agent_configuration = agent_directory / "shikamaru.yaml"
    infrastructure = agent_directory / "infrastructure.yaml"
    vision_configuration = vision_directory / "vision.yaml"
    agent_configuration.write_text(
        "version: 1\n",
        encoding="utf-8",
    )
    infrastructure.write_text(
        "infrastructure:\n  id: ohana-house\n  name: Ohana House\n",
        encoding="utf-8",
    )
    vision_configuration.write_text(
        "name: Ohana Vision\n",
        encoding="utf-8",
    )
    return (
        agent_configuration,
        infrastructure,
        vision_configuration,
    )


def test_prepare_administration_migrates_existing_configuration(
    tmp_path: Path,
) -> None:
    (
        agent_configuration,
        infrastructure,
        vision_configuration,
    ) = make_configuration_files(tmp_path)
    agent_token = agent_configuration.parent / "management.token"
    vision_token = vision_configuration.parent / "management.token"

    result = prepare_administration(
        agent_configuration_path=agent_configuration,
        agent_infrastructure_path=infrastructure,
        agent_token_path=agent_token,
        vision_configuration_path=vision_configuration,
        vision_token_path=vision_token,
        dnsmasq_executable=tmp_path / "missing-dnsmasq",
        dnsmasq_configuration_directory=(tmp_path / "dnsmasq.d"),
        systemd_directory=tmp_path / "systemd",
        require_linux=False,
        secure_ownership=False,
    )

    assert result.configured is True
    assert result.dhcp_enabled is False
    assert result.token_created is True
    assert agent_token.read_text(encoding="utf-8") == (vision_token.read_text(encoding="utf-8"))
    assert "administration:\n  enabled: true" in agent_configuration.read_text(encoding="utf-8")
    assert "    enabled: false" in agent_configuration.read_text(encoding="utf-8")
    assert "agent:\n  administration_enabled: true" in vision_configuration.read_text(
        encoding="utf-8"
    )


def test_prepare_administration_configures_dnsmasq_once(
    tmp_path: Path,
) -> None:
    (
        agent_configuration,
        infrastructure,
        vision_configuration,
    ) = make_configuration_files(tmp_path)
    dnsmasq = tmp_path / "dnsmasq"
    dnsmasq.touch()
    dnsmasq_directory = tmp_path / "dnsmasq.d"
    dnsmasq_directory.mkdir()
    systemd_directory = tmp_path / "systemd"
    arguments = {
        "agent_configuration_path": agent_configuration,
        "agent_infrastructure_path": infrastructure,
        "agent_token_path": (agent_configuration.parent / "management.token"),
        "vision_configuration_path": vision_configuration,
        "vision_token_path": (vision_configuration.parent / "management.token"),
        "dnsmasq_executable": dnsmasq,
        "dnsmasq_configuration_directory": (dnsmasq_directory),
        "chronyd_executable": tmp_path / "missing-chronyd",
        "systemd_directory": systemd_directory,
        "require_linux": False,
        "secure_ownership": False,
    }

    first = prepare_administration(**arguments)
    second = prepare_administration(**arguments)

    assert first.dhcp_enabled is True
    assert len(first.units_installed) == 2
    assert second.token_created is False
    assert agent_configuration.read_text(encoding="utf-8").count("administration:") == 1
    assert (systemd_directory / "ohana-dhcp-reload.path").is_file()
    assert "PathChanged=/run/ohana-agent/dhcp-reload.request" in (
        systemd_directory / "ohana-dhcp-reload.path"
    ).read_text(encoding="utf-8")
    reload_service = (systemd_directory / "ohana-dhcp-reload.service").read_text(encoding="utf-8")
    assert f"ExecStart={DHCP_RELOAD_HELPER_PATH}" in reload_service
    assert "ReadWritePaths=/var/lib/misc" in reload_service


def test_prepare_administration_keeps_legacy_reload_for_agent_1_11_0(
    tmp_path: Path,
) -> None:
    agent_configuration, infrastructure, vision_configuration = make_configuration_files(tmp_path)
    dnsmasq = tmp_path / "dnsmasq"
    dnsmasq.touch()
    dnsmasq_directory = tmp_path / "dnsmasq.d"
    dnsmasq_directory.mkdir()
    systemd_directory = tmp_path / "systemd"

    prepare_administration(
        agent_configuration_path=agent_configuration,
        agent_infrastructure_path=infrastructure,
        agent_token_path=agent_configuration.parent / "management.token",
        vision_configuration_path=vision_configuration,
        vision_token_path=vision_configuration.parent / "management.token",
        dnsmasq_executable=dnsmasq,
        dnsmasq_configuration_directory=dnsmasq_directory,
        systemd_directory=systemd_directory,
        require_linux=False,
        secure_ownership=False,
        agent_version="1.11.0",
    )

    reload_service = (systemd_directory / "ohana-dhcp-reload.service").read_text(encoding="utf-8")
    assert "systemctl reload-or-restart dnsmasq.service" in reload_service
    assert str(DHCP_RELOAD_HELPER_PATH) not in reload_service


def test_prepare_administration_migrates_legacy_dnsmasq_name(
    tmp_path: Path,
) -> None:
    (
        agent_configuration,
        infrastructure,
        vision_configuration,
    ) = make_configuration_files(tmp_path)
    dnsmasq = tmp_path / "dnsmasq"
    dnsmasq.touch()
    dnsmasq_directory = tmp_path / "dnsmasq.d"
    dnsmasq_directory.mkdir()
    legacy = dnsmasq_directory / "00-ohanna.conf"
    legacy.write_text(
        "interface=eth0\n",
        encoding="utf-8",
    )

    prepare_administration(
        agent_configuration_path=agent_configuration,
        agent_infrastructure_path=infrastructure,
        agent_token_path=(agent_configuration.parent / "management.token"),
        vision_configuration_path=vision_configuration,
        vision_token_path=(vision_configuration.parent / "management.token"),
        dnsmasq_executable=dnsmasq,
        dnsmasq_configuration_directory=dnsmasq_directory,
        systemd_directory=tmp_path / "systemd",
        require_linux=False,
        secure_ownership=False,
    )

    corrected = dnsmasq_directory / "00-ohana.conf"
    assert corrected.read_text(encoding="utf-8") == ("interface=eth0\n")
    assert not legacy.exists()


def test_activate_administration_starts_path_unit(
    monkeypatch,
) -> None:
    enabled: list[str] = []
    started: list[str] = []
    monkeypatch.setattr(
        "ohana_installer.administration.enable_systemd_service",
        enabled.append,
    )
    monkeypatch.setattr(
        "ohana_installer.administration.start_systemd_service",
        started.append,
    )

    activate_administration(
        AdministrationPreparation(
            configured=True,
            dhcp_enabled=True,
            token_created=True,
        )
    )

    assert enabled == [DHCP_RELOAD_PATH_NAME]
    assert started == [DHCP_RELOAD_PATH_NAME]


def _prepare_with_chrony(tmp_path: Path, monkeypatch, *, agent_version: str | None, chronyd: bool):
    # Only the chrony helper is under test: no Katsuyu TLS nor network helper.
    for name in ("supports_distributed_jobs_tls", "supports_network_administration"):
        monkeypatch.setattr(administration_module, name, lambda _version: False)
    agent_configuration, infrastructure, vision_configuration = make_configuration_files(tmp_path)
    chronyd_path = tmp_path / "chronyd"
    if chronyd:
        chronyd_path.touch()
    systemd_directory = tmp_path / "systemd"
    result = prepare_administration(
        agent_configuration_path=agent_configuration,
        agent_infrastructure_path=infrastructure,
        agent_token_path=agent_configuration.parent / "management.token",
        vision_configuration_path=vision_configuration,
        vision_token_path=vision_configuration.parent / "management.token",
        dnsmasq_executable=tmp_path / "missing-dnsmasq",
        dnsmasq_configuration_directory=tmp_path / "dnsmasq.d",
        chronyd_executable=chronyd_path,
        systemd_directory=systemd_directory,
        require_linux=False,
        secure_ownership=False,
        agent_version=agent_version,
    )
    return result, systemd_directory


def test_prepare_administration_installs_the_restricted_chrony_helper(
    tmp_path: Path, monkeypatch
) -> None:
    result, systemd_directory = _prepare_with_chrony(
        tmp_path, monkeypatch, agent_version="1.34.0", chronyd=True
    )

    assert result.chrony_restart_enabled is True
    assert result.dhcp_enabled is False
    assert [path.name for path in result.units_installed] == [
        "ohana-chrony-restart.service",
        "ohana-chrony-restart.path",
    ]
    path_unit = (systemd_directory / "ohana-chrony-restart.path").read_text(encoding="utf-8")
    assert "PathChanged=/run/ohana-agent/chrony-restart.request" in path_unit
    assert "Unit=ohana-chrony-restart.service" in path_unit
    assert "WantedBy=multi-user.target" in path_unit
    service = (systemd_directory / "ohana-chrony-restart.service").read_text(encoding="utf-8")
    # The root service has one fixed command: the request cannot choose it.
    exec_lines = [line for line in service.splitlines() if line.startswith("Exec")]
    assert exec_lines == ["ExecStart=/usr/bin/systemctl restart chrony.service"]
    assert "Type=oneshot" in service


@pytest.mark.parametrize(
    ("agent_version", "chronyd"),
    [("1.33.0", True), ("1.34.0", False)],
)
def test_prepare_administration_skips_chrony_helper_when_unusable(
    tmp_path: Path, monkeypatch, agent_version: str, chronyd: bool
) -> None:
    result, systemd_directory = _prepare_with_chrony(
        tmp_path, monkeypatch, agent_version=agent_version, chronyd=chronyd
    )

    assert result.chrony_restart_enabled is False
    assert result.units_installed == ()
    assert not (systemd_directory / "ohana-chrony-restart.path").exists()


def test_activate_administration_starts_the_chrony_path_unit(monkeypatch) -> None:
    enabled: list[str] = []
    started: list[str] = []
    monkeypatch.setattr("ohana_installer.administration.enable_systemd_service", enabled.append)
    monkeypatch.setattr("ohana_installer.administration.start_systemd_service", started.append)

    activate_administration(
        AdministrationPreparation(
            configured=True,
            dhcp_enabled=True,
            token_created=False,
            chrony_restart_enabled=True,
        )
    )

    assert enabled == started == [DHCP_RELOAD_PATH_NAME, CHRONY_RESTART_PATH_NAME]


def _prepare_with_system_update(
    tmp_path: Path, monkeypatch, *, agent_version: str | None, apt: bool
):
    for name in ("supports_distributed_jobs_tls", "supports_network_administration"):
        monkeypatch.setattr(administration_module, name, lambda _version: False)
    agent_configuration, infrastructure, vision_configuration = make_configuration_files(tmp_path)
    apt_get = tmp_path / "apt-get"
    if apt:
        apt_get.touch()
    systemd_directory = tmp_path / "systemd"
    apt_directory = tmp_path / "apt.conf.d"
    result = prepare_administration(
        agent_configuration_path=agent_configuration,
        agent_infrastructure_path=infrastructure,
        agent_token_path=agent_configuration.parent / "management.token",
        vision_configuration_path=vision_configuration,
        vision_token_path=vision_configuration.parent / "management.token",
        dnsmasq_executable=tmp_path / "missing-dnsmasq",
        dnsmasq_configuration_directory=tmp_path / "dnsmasq.d",
        chronyd_executable=tmp_path / "missing-chronyd",
        apt_get_executable=apt_get,
        apt_configuration_directory=apt_directory,
        systemd_directory=systemd_directory,
        require_linux=False,
        secure_ownership=False,
        agent_version=agent_version,
    )
    return result, systemd_directory, apt_directory


def test_prepare_administration_installs_the_fixed_apt_helpers(tmp_path: Path, monkeypatch) -> None:
    result, systemd_directory, apt_directory = _prepare_with_system_update(
        tmp_path, monkeypatch, agent_version="1.54.0", apt=True
    )

    assert result.system_update_enabled is True
    assert [path.name for path in result.units_installed] == [
        "ohana-system-refresh.service",
        "ohana-system-refresh.path",
        "ohana-system-upgrade.service",
        "ohana-system-upgrade.path",
        "ohana-system-reboot.service",
        "ohana-system-reboot.path",
    ]
    for action, command in (
        ("refresh", "ExecStart=/usr/bin/apt-get update"),
        (
            "upgrade",
            "ExecStart=/usr/bin/apt-get -y --with-new-pkgs "
            "-o Dpkg::Options::=--force-confold "
            "-o Dpkg::Options::=--force-confdef upgrade",
        ),
        ("reboot", "ExecStart=/usr/bin/systemctl reboot"),
    ):
        path_unit = (systemd_directory / f"ohana-system-{action}.path").read_text(encoding="utf-8")
        assert f"PathChanged=/run/ohana-agent/system-{action}.request" in path_unit
        assert f"Unit=ohana-system-{action}.service" in path_unit
        service = (systemd_directory / f"ohana-system-{action}.service").read_text(encoding="utf-8")
        # One fixed command per root service: a request cannot choose another.
        assert [line for line in service.splitlines() if line.startswith("ExecStart=")] == [command]
        assert [line for line in service.splitlines() if line.startswith("Exec")] == (
            ["ExecStartPre=/usr/bin/sleep 5", command] if action == "reboot" else [command]
        )
        assert "Type=oneshot" in service
        assert "Environment=DEBIAN_FRONTEND=noninteractive" in service
    # The restart only waits briefly so the Agent can answer the owner's click.
    reboot_service = (systemd_directory / "ohana-system-reboot.service").read_text(encoding="utf-8")
    assert "ExecStartPre=/usr/bin/sleep 5" in reboot_service
    # Never removes packages and never reboots.
    upgrade = (systemd_directory / "ohana-system-upgrade.service").read_text(encoding="utf-8")
    assert "dist-upgrade" not in upgrade
    assert "reboot" not in upgrade
    lists = (apt_directory / "20ohana-lists").read_text(encoding="utf-8")
    assert 'APT::Periodic::Update-Package-Lists "1";' in lists
    assert "Unattended-Upgrade" not in lists


@pytest.mark.parametrize(("agent_version", "apt"), [("1.53.0", True), ("1.54.0", False)])
def test_prepare_administration_skips_apt_helpers_when_unusable(
    tmp_path: Path, monkeypatch, agent_version: str, apt: bool
) -> None:
    result, systemd_directory, apt_directory = _prepare_with_system_update(
        tmp_path, monkeypatch, agent_version=agent_version, apt=apt
    )

    assert result.system_update_enabled is False
    assert result.units_installed == ()
    assert not (systemd_directory / "ohana-system-upgrade.path").exists()
    assert not (apt_directory / "20ohana-lists").exists()


def test_activate_administration_starts_the_apt_path_units(monkeypatch) -> None:
    enabled: list[str] = []
    started: list[str] = []
    monkeypatch.setattr("ohana_installer.administration.enable_systemd_service", enabled.append)
    monkeypatch.setattr("ohana_installer.administration.start_systemd_service", started.append)

    activate_administration(
        AdministrationPreparation(
            configured=True,
            dhcp_enabled=False,
            token_created=False,
            system_update_enabled=True,
        )
    )

    assert (
        enabled
        == started
        == [
            "ohana-system-refresh.path",
            "ohana-system-upgrade.path",
            "ohana-system-reboot.path",
        ]
    )


def test_prepare_administration_secures_plugin_configurations(
    tmp_path: Path,
    monkeypatch,
) -> None:
    (
        agent_configuration,
        infrastructure,
        vision_configuration,
    ) = make_configuration_files(tmp_path)
    plugins_directory = agent_configuration.parent / "plugins"
    plugins_directory.mkdir()

    for filename in ("dns.yaml", "ntp.yaml", "mqtt.yaml"):
        (plugins_directory / filename).write_text(
            "enabled: true\n",
            encoding="utf-8",
        )

    secured_paths: list[tuple[Path, str, int]] = []
    monkeypatch.setattr(
        "ohana_installer.administration._secure_mutable_path",
        lambda path, *, group_name, mode: secured_paths.append((path, group_name, mode)),
    )

    prepare_administration(
        agent_configuration_path=agent_configuration,
        agent_infrastructure_path=infrastructure,
        agent_token_path=(agent_configuration.parent / "management.token"),
        vision_configuration_path=vision_configuration,
        vision_token_path=(vision_configuration.parent / "management.token"),
        dnsmasq_executable=tmp_path / "missing-dnsmasq",
        dnsmasq_configuration_directory=tmp_path / "dnsmasq.d",
        systemd_directory=tmp_path / "systemd",
        require_linux=False,
        secure_ownership=True,
    )

    assert (
        plugins_directory,
        "ohana-agent",
        0o770,
    ) in secured_paths

    for filename in ("dns.yaml", "ntp.yaml", "mqtt.yaml"):
        assert (
            plugins_directory / filename,
            "ohana-agent",
            0o660,
        ) in secured_paths


def test_prepare_administration_enables_network_helper(
    tmp_path: Path,
) -> None:
    agent_configuration, infrastructure, vision_configuration = make_configuration_files(tmp_path)
    nmcli = tmp_path / "nmcli"
    nmcli.write_text("#!/bin/sh\n", encoding="utf-8")
    nmcli.chmod(0o755)
    entrypoint = tmp_path / "ohana-agent-network-helper"
    entrypoint.write_text("#!/bin/sh\n", encoding="utf-8")
    entrypoint.chmod(0o755)
    helper = tmp_path / "local" / "ohana-network-helper"
    sudoers = tmp_path / "sudoers.d" / "ohana-agent-network"

    result = prepare_administration(
        agent_configuration_path=agent_configuration,
        agent_infrastructure_path=infrastructure,
        agent_token_path=agent_configuration.parent / "management.token",
        vision_configuration_path=vision_configuration,
        vision_token_path=vision_configuration.parent / "management.token",
        dnsmasq_executable=tmp_path / "missing-dnsmasq",
        dnsmasq_configuration_directory=tmp_path / "dnsmasq.d",
        systemd_directory=tmp_path / "systemd",
        require_linux=False,
        secure_ownership=False,
        network_helper_path=helper,
        network_sudoers_path=sudoers,
        network_entrypoint_path=entrypoint,
        nmcli_path=nmcli,
        visudo_path=tmp_path / "missing-visudo",
    )

    content = agent_configuration.read_text(encoding="utf-8")
    assert result.network_enabled is True
    assert "  network:\n    enabled: true" in content
    assert f"    helper_path: {helper.as_posix()}" in content


def test_prepare_administration_omits_network_for_legacy_agent(
    tmp_path: Path,
) -> None:
    agent_configuration, infrastructure, vision_configuration = make_configuration_files(tmp_path)

    result = prepare_administration(
        agent_configuration_path=agent_configuration,
        agent_infrastructure_path=infrastructure,
        agent_token_path=agent_configuration.parent / "management.token",
        vision_configuration_path=vision_configuration,
        vision_token_path=vision_configuration.parent / "management.token",
        dnsmasq_executable=tmp_path / "missing-dnsmasq",
        dnsmasq_configuration_directory=tmp_path / "dnsmasq.d",
        systemd_directory=tmp_path / "systemd",
        require_linux=False,
        secure_ownership=False,
        agent_version="1.7.3",
        nmcli_path=tmp_path / "nmcli",
        network_entrypoint_path=tmp_path / "missing-entrypoint",
    )

    content = agent_configuration.read_text(encoding="utf-8")
    assert result.network_enabled is False
    assert "  network:" not in content
    assert "  dhcp:" in content


def test_prepare_administration_removes_network_before_legacy_downgrade(
    tmp_path: Path,
) -> None:
    agent_configuration, infrastructure, vision_configuration = make_configuration_files(tmp_path)
    agent_configuration.write_text(
        """version: 1
administration:
  enabled: true
  host: 127.0.0.1
  port: 8765
  token_file: /etc/ohana-agent/management.token
  network:
    enabled: true
    helper_path: /usr/local/sbin/ohana-network-helper
    sudo_path: /usr/bin/sudo
    rollback_seconds: 90
  dhcp:
    enabled: false
""",
        encoding="utf-8",
    )

    prepare_administration(
        agent_configuration_path=agent_configuration,
        agent_infrastructure_path=infrastructure,
        agent_token_path=agent_configuration.parent / "management.token",
        vision_configuration_path=vision_configuration,
        vision_token_path=vision_configuration.parent / "management.token",
        dnsmasq_executable=tmp_path / "missing-dnsmasq",
        dnsmasq_configuration_directory=tmp_path / "dnsmasq.d",
        systemd_directory=tmp_path / "systemd",
        require_linux=False,
        secure_ownership=False,
        agent_version="1.10.0",
    )

    content = agent_configuration.read_text(encoding="utf-8")
    assert "  network:" not in content
    assert "  dhcp:\n    enabled: false" in content


def test_prepare_administration_enables_jobs_with_a_dedicated_tls_listener(
    tmp_path: Path,
    monkeypatch,
) -> None:
    agent_configuration, infrastructure, vision_configuration = make_configuration_files(tmp_path)
    openssl = tmp_path / "openssl"
    openssl.write_text("executable", encoding="utf-8")
    tls_directory = agent_configuration.parent / "tls"

    def fake_openssl(command: list[str]) -> None:
        for option in ("-keyout", "-out"):
            if option in command:
                target = Path(command[command.index(option) + 1])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(f"generated {target.name}", encoding="utf-8")

    monkeypatch.setattr(administration_module, "_run_openssl", fake_openssl)

    result = prepare_administration(
        agent_configuration_path=agent_configuration,
        agent_infrastructure_path=infrastructure,
        agent_token_path=agent_configuration.parent / "management.token",
        vision_configuration_path=vision_configuration,
        vision_token_path=vision_configuration.parent / "management.token",
        dnsmasq_executable=tmp_path / "missing-dnsmasq",
        dnsmasq_configuration_directory=tmp_path / "dnsmasq.d",
        systemd_directory=tmp_path / "systemd",
        require_linux=False,
        secure_ownership=False,
        agent_version="1.17.0",
        worker_token_path=agent_configuration.parent / "katsuyu.token",
        worker_tls_directory=tls_directory,
        openssl_path=openssl,
    )

    content = agent_configuration.read_text(encoding="utf-8")
    parsed = yaml.safe_load(content)
    assert result.jobs_enabled is True
    assert result.worker_tls_enabled is True
    assert "  jobs:\n    enabled: true" in content
    assert "    worker_tls:\n      enabled: true" in content
    assert "      host: 0.0.0.0\n      port: 8766" in content
    assert (agent_configuration.parent / "katsuyu.token").stat().st_size > 32
    assert (tls_directory / "ca.crt").is_file()
    assert (tls_directory / "worker.crt").is_file()
    assert parsed["administration"]["jobs"]["worker_tls"]["port"] == 8766
    assert "wake_on_lan" not in parsed["administration"]["jobs"]


def test_wake_on_lan_batching_requires_agent_1_26_4() -> None:
    assert administration_module.supports_wake_on_lan_batching("1.26.3") is False
    assert administration_module.supports_wake_on_lan_batching("1.26.4") is True


def test_infra_log_source_requires_agent_1_26_12() -> None:
    assert administration_module.supports_infra_log_source("1.26.11") is False
    assert administration_module.supports_infra_log_source("1.26.12") is True


def test_infra_log_source_migration_is_additive_and_idempotent(tmp_path: Path) -> None:
    configuration = tmp_path / "shikamaru.yaml"
    configuration.write_text(
        """version: 1
administration:
  enabled: true
  jobs:
    enabled: true
    logs:
      enabled: true
      schedule: "15 4 * * *"
      sources:
        - linky-01
      window_hours: 12
      max_bytes_per_source: 1048576
      timeout_seconds: 600
    worker_tls:
      enabled: true
""",
        encoding="utf-8",
    )

    administration_module._ensure_agent_infra_log_source(configuration)
    administration_module._ensure_agent_infra_log_source(configuration)

    content = configuration.read_text(encoding="utf-8")
    parsed = yaml.safe_load(content)
    logs = parsed["administration"]["jobs"]["logs"]
    assert content.count("        - infra-01") == 1
    assert logs == {
        "enabled": True,
        "schedule": "15 4 * * *",
        "sources": ["infra-01", "linky-01"],
        "window_hours": 12,
        "max_bytes_per_source": 1048576,
        "timeout_seconds": 600,
    }


def test_infra_log_source_migration_repairs_misaligned_existing_sources(
    tmp_path: Path,
) -> None:
    configuration = tmp_path / "shikamaru.yaml"
    configuration.write_text(
        """version: 1
administration:
  enabled: true
  jobs:
    enabled: true
    logs:
      enabled: true
      schedule: "0 5 * * *"
      sources:
      - ha-01
      - linky-01
      - zwave-01
      window_hours: 24
    worker_tls:
      enabled: true
""",
        encoding="utf-8",
    )

    administration_module._ensure_agent_infra_log_source(configuration)
    administration_module._ensure_agent_infra_log_source(configuration)

    content = configuration.read_text(encoding="utf-8")
    parsed = yaml.safe_load(content)
    assert content.count("        - infra-01") == 1
    assert parsed["administration"]["jobs"]["logs"]["sources"] == [
        "infra-01",
        "ha-01",
        "linky-01",
        "zwave-01",
    ]


def test_infra_log_source_migration_does_not_write_invalid_yaml(tmp_path: Path) -> None:
    configuration = tmp_path / "shikamaru.yaml"
    original = """version: 1
administration:
  jobs:
    logs:
      sources:
        - linky-01
  invalid: [
"""
    configuration.write_text(original, encoding="utf-8")

    with pytest.raises(
        administration_module.AdministrationPreparationError,
        match="YAML invalide",
    ):
        administration_module._ensure_agent_infra_log_source(configuration)

    assert configuration.read_text(encoding="utf-8") == original


def test_prepare_administration_adds_wake_on_lan_for_agent_1_18_0(
    tmp_path: Path,
    monkeypatch,
) -> None:
    agent_configuration, infrastructure, vision_configuration = make_configuration_files(tmp_path)
    openssl = tmp_path / "openssl"
    openssl.write_text("executable", encoding="utf-8")
    tls_directory = agent_configuration.parent / "tls"

    def fake_openssl(command: list[str]) -> None:
        for option in ("-keyout", "-out"):
            if option in command:
                target = Path(command[command.index(option) + 1])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(f"generated {target.name}", encoding="utf-8")

    monkeypatch.setattr(administration_module, "_run_openssl", fake_openssl)
    arguments = {
        "agent_configuration_path": agent_configuration,
        "agent_infrastructure_path": infrastructure,
        "agent_token_path": agent_configuration.parent / "management.token",
        "vision_configuration_path": vision_configuration,
        "vision_token_path": vision_configuration.parent / "management.token",
        "vision_companion_ca_path": vision_configuration.parent / "companion-ca.crt",
        "dnsmasq_executable": tmp_path / "missing-dnsmasq",
        "dnsmasq_configuration_directory": tmp_path / "dnsmasq.d",
        "systemd_directory": tmp_path / "systemd",
        "require_linux": False,
        "secure_ownership": False,
        "agent_version": "1.18.0",
        "worker_token_path": agent_configuration.parent / "katsuyu.token",
        "worker_tls_directory": tls_directory,
        "openssl_path": openssl,
    }

    prepare_administration(**arguments)
    prepare_administration(**arguments)

    content = agent_configuration.read_text(encoding="utf-8")
    parsed = yaml.safe_load(content)
    wake_on_lan = parsed["administration"]["jobs"]["wake_on_lan"]
    assert content.count("    wake_on_lan:") == 1
    assert wake_on_lan == {
        "enabled": False,
        "worker_id": "katsuyu-bubule",
        "mac_address": None,
        "broadcast_address": "192.168.1.255",
        "port": 9,
        "wait_timeout_seconds": 180,
        "available_for_seconds": 30,
    }


def test_wake_on_lan_migration_preserves_an_existing_section(tmp_path: Path) -> None:
    configuration = tmp_path / "shikamaru.yaml"
    configuration.write_text(
        """version: 1
administration:
  enabled: true
  jobs:
    enabled: true
    wake_on_lan:
      enabled: true
      worker_id: katsuyu-Bubule
      mac_address: AA:BB:CC:DD:EE:FF
      broadcast_address: 10.0.0.255
      port: 7
      wait_timeout_seconds: 240
      available_for_seconds: 60
    worker_tls:
      enabled: true
  dhcp:
    enabled: true
""",
        encoding="utf-8",
    )

    administration_module._ensure_agent_wake_on_lan_section(configuration)

    parsed = yaml.safe_load(configuration.read_text(encoding="utf-8"))
    assert parsed["administration"]["jobs"]["wake_on_lan"] == {
        "enabled": True,
        "worker_id": "katsuyu-Bubule",
        "mac_address": "AA:BB:CC:DD:EE:FF",
        "broadcast_address": "10.0.0.255",
        "port": 7,
        "wait_timeout_seconds": 240,
        "available_for_seconds": 60,
        "packet_burst_count": 3,
        "burst_interval_seconds": 0.1,
        "retry_count": 2,
        "retry_delay_seconds": 1.0,
        "batch_window_seconds": 600,
        "planned_window_start_hour": 0,
        "planned_window_end_hour": 5,
        "schedule_timezone": "Europe/Paris",
        "minimum_interval_seconds": 7200,
        "shutdown_after_completion": True,
    }


def test_prepare_administration_adds_shizune_listener_without_replacing_local_values(
    tmp_path: Path,
    monkeypatch,
) -> None:
    agent_configuration, infrastructure, vision_configuration = make_configuration_files(tmp_path)
    agent_configuration.write_text(
        """version: 1
administration:
  enabled: true
  host: 192.168.1.10
  port: 9876
  dhcp:
    enabled: false
""",
        encoding="utf-8",
    )
    openssl = tmp_path / "openssl"
    openssl.write_text("executable", encoding="utf-8")
    tls_directory = agent_configuration.parent / "tls"

    def fake_openssl(command: list[str]) -> None:
        for option in ("-keyout", "-out"):
            if option in command:
                target = Path(command[command.index(option) + 1])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(f"generated {target.name}", encoding="utf-8")

    monkeypatch.setattr(administration_module, "_run_openssl", fake_openssl)
    arguments = {
        "agent_configuration_path": agent_configuration,
        "agent_infrastructure_path": infrastructure,
        "agent_token_path": agent_configuration.parent / "management.token",
        "vision_configuration_path": vision_configuration,
        "vision_token_path": vision_configuration.parent / "management.token",
        "dnsmasq_executable": tmp_path / "missing-dnsmasq",
        "dnsmasq_configuration_directory": tmp_path / "dnsmasq.d",
        "systemd_directory": tmp_path / "systemd",
        "require_linux": False,
        "secure_ownership": False,
        "agent_version": "1.24.0",
        "vision_companion_ca_path": vision_configuration.parent / "companion-ca.crt",
        "worker_token_path": agent_configuration.parent / "katsuyu.token",
        "worker_tls_directory": tls_directory,
        "openssl_path": openssl,
    }

    first = prepare_administration(**arguments)
    second = prepare_administration(**arguments)

    content = agent_configuration.read_text(encoding="utf-8")
    parsed = yaml.safe_load(content)
    companion = parsed["administration"]["companion"]
    assert first.companion_enabled is True
    assert second.companion_enabled is True
    assert content.count("  companion:") == 1
    assert parsed["administration"]["host"] == "192.168.1.10"
    assert parsed["administration"]["port"] == 9876
    assert companion["host"] == "0.0.0.0"
    assert companion["port"] == 8767
    assert companion["certificate_file"] == (tls_directory / "worker.crt").as_posix()
    assert companion["push"]["enabled"] is False
    vision = yaml.safe_load(vision_configuration.read_text(encoding="utf-8"))
    assert vision["agent"]["companion_enabled"] is True
    assert vision["agent"]["companion_url"] == "https://infra-01.ohana.lan:8767"
    assert (
        vision["agent"]["companion_ca_file"]
        == (vision_configuration.parent / "companion-ca.crt").as_posix()
    )
    assert (vision_configuration.parent / "companion-ca.crt").read_text(encoding="utf-8") == (
        tls_directory / "ca.crt"
    ).read_text(encoding="utf-8")


def test_companion_migration_preserves_an_existing_section(tmp_path: Path) -> None:
    configuration = tmp_path / "shikamaru.yaml"
    configuration.write_text(
        """version: 1
administration:
  enabled: true
  companion:
    enabled: false
    host: 10.0.0.10
    port: 9443
    credential_ttl_days: 12
  dhcp:
    enabled: true
""",
        encoding="utf-8",
    )

    administration_module._ensure_agent_companion_section(
        configuration,
        ca_certificate_path=Path("/etc/ohana-agent/tls/ca.crt"),
        certificate_path=Path("/etc/ohana-agent/tls/worker.crt"),
        private_key_path=Path("/etc/ohana-agent/tls/worker.key"),
    )

    parsed = yaml.safe_load(configuration.read_text(encoding="utf-8"))
    assert parsed["administration"]["companion"] == {
        "enabled": False,
        "host": "10.0.0.10",
        "port": 9443,
        "credential_ttl_days": 12,
    }


def test_jobs_migration_preserves_existing_retention_and_replaces_only_tls(
    tmp_path: Path,
) -> None:
    configuration = tmp_path / "shikamaru.yaml"
    configuration.write_text(
        """version: 1
administration:
  enabled: true
  host: 127.0.0.1
  port: 8765
  jobs:
    enabled: false
    database_path: /custom/jobs.db
    worker_token_file: /old/token
    retention_days: 7
    max_active_jobs: 42
    worker_tls:
      enabled: false
      port: 9999
  dhcp:
    enabled: true
""",
        encoding="utf-8",
    )

    administration_module._ensure_agent_jobs_section(
        configuration,
        worker_token_path=Path("/etc/ohana-agent/katsuyu.token"),
        ca_certificate_path=Path("/etc/ohana-agent/tls/ca.crt"),
        certificate_path=Path("/etc/ohana-agent/tls/worker.crt"),
        private_key_path=Path("/etc/ohana-agent/tls/worker.key"),
    )

    content = configuration.read_text(encoding="utf-8")
    assert "    enabled: true" in content
    assert "    database_path: /custom/jobs.db" in content
    assert "    retention_days: 7" in content
    assert "    max_active_jobs: 42" in content
    assert content.count("    worker_tls:") == 1
    assert "      port: 8766" in content
    assert "      port: 9999" not in content


def test_generated_worker_certificate_is_a_valid_server_chain(tmp_path: Path) -> None:
    openssl = shutil.which("openssl")
    if openssl is None:
        candidates = (
            Path(r"C:\Program Files\Git\usr\bin\openssl.exe"),
            Path(r"C:\Program Files\Git\mingw64\bin\openssl.exe"),
        )
        openssl = next((str(path) for path in candidates if path.is_file()), None)
    if openssl is None:
        pytest.skip("OpenSSL is unavailable")

    paths = administration_module._prepare_worker_tls(
        directory=tmp_path / "tls",
        openssl_path=Path(openssl),
        dns_name="infra-01.ohana.lan",
        ip_address="192.168.1.10",
        secure_ownership=False,
    )
    verified = subprocess.run(
        [
            openssl,
            "verify",
            "-purpose",
            "sslserver",
            "-CAfile",
            str(paths["ca_certificate"]),
            str(paths["certificate"]),
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert verified.returncode == 0, verified.stderr
