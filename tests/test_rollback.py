"""Tests des versions précédentes et de la mise à jour avec retour arrière."""

from __future__ import annotations

import signal
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

from ohana_installer.administration import AdministrationPreparation
from ohana_installer.commands import update
from ohana_installer.github import DownloadedComponent
from ohana_installer.manifest import (
    CompatibilityManifest,
    ComponentManifest,
    ComponentPackage,
    PlatformManifest,
    RuntimeManifest,
    StaticInstallation,
)
from ohana_installer.python_package import InstalledPythonComponent, PackageInstallationError
from ohana_installer.rollback import (
    PreviousVersions,
    ProtectedComponent,
    exclusive_update,
    leftover_paths,
    previous_path,
)
from ohana_installer.static_site import InstalledStaticComponent
from ohana_installer.systemd import (
    GeneratedSystemdService,
    InstalledSystemdService,
    SystemdServiceStatus,
)

IDENTIFIERS = ("agent", "vision", "shizune")


def _write_database(path: Path, *, schema: int, rows: tuple[str, ...]) -> None:
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE IF NOT EXISTS observations (value TEXT)")
        connection.executemany("INSERT INTO observations VALUES (?)", [(row,) for row in rows])
        connection.execute(f"PRAGMA user_version={schema}")
        connection.commit()


def _read_database(path: Path) -> tuple[int, list[str]]:
    with closing(sqlite3.connect(path)) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        rows = connection.execute("SELECT value FROM observations").fetchall()
    return version, [row[0] for row in rows]


class Platform:
    """Installation Ohana 1.0.0 dans un répertoire temporaire, mise à jour vers 1.1.0."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.database = root / "lib/vision.db"
        self.vision_yaml = root / "etc/ohana-vision/vision.yaml"
        self.unit = root / "systemd/ohana-vision.service"
        self.running: set[str] = {"agent", "vision"}
        self.broken: dict[str, set[str]] = {}
        self.operations: list[str] = []
        for path in (self.database, self.vision_yaml, self.unit):
            path.parent.mkdir(parents=True)
        for identifier in IDENTIFIERS:
            self.write(identifier, "1.0.0")
        _write_database(self.database, schema=2, rows=("avant",))
        self.vision_yaml.write_text("name: avant\n", encoding="utf-8")
        for unit in (self.unit, self.unit.with_name("ohana-agent.service")):
            unit.write_text("[Unit]\nDescription=avant\n", encoding="utf-8")

    def path(self, identifier: str) -> Path:
        return self.root / f"opt/ohana-{identifier}"

    def write(self, identifier: str, version: str) -> None:
        self.path(identifier).mkdir(parents=True, exist_ok=True)
        (self.path(identifier) / "version").write_text(version, encoding="utf-8")

    def version(self, identifier: str) -> str:
        return (self.path(identifier) / "version").read_text(encoding="utf-8")

    def versions(self) -> list[str]:
        return [self.version(identifier) for identifier in IDENTIFIERS]

    def previous(self) -> PreviousVersions:
        return PreviousVersions(
            components=tuple(
                ProtectedComponent(
                    identifier,
                    f"Ohana-{identifier.title()}",
                    self.path(identifier),
                    (self.database,) if identifier == "vision" else (),
                )
                for identifier in IDENTIFIERS
            ),
            directory=self.root / "rollback",
            configuration_directories=(self.vision_yaml.parent,),
            system_directory=self.unit.parent,
        )

    def leftovers(self) -> list[Path]:
        found = list(leftover_paths(self.previous().components))
        return [*found, *(path for path in (self.root / "rollback",) if path.exists())]

    def health(self, identifiers, **_options) -> dict[str, str]:
        return {
            identifier: "HTTP 500 sur /ui/"
            for identifier in identifiers
            if self.version(identifier) in self.broken.get(identifier, set())
            or identifier not in self.running
        }


@pytest.fixture
def platform(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Platform:
    platform = Platform(tmp_path)

    def replace_package(identifier: str):
        def install(_components, *, replace: bool):
            assert replace
            # Un environnement Python neuf : rien de l'ancien ne doit être réutilisé.
            assert not platform.path(identifier).exists()
            assert not platform.running
            platform.write(identifier, "1.1.0")
            if identifier == "shizune":
                return InstalledStaticComponent("Shizune", "1.1.0", platform.path(identifier))
            return InstalledPythonComponent(
                f"Ohana-{identifier.title()}", "1.1.0", tmp_path, tmp_path
            )

        return install

    def replace_units(services) -> tuple[InstalledSystemdService, ...]:
        platform.unit.write_text("[Unit]\nDescription=après\n", encoding="utf-8")
        return tuple(
            InstalledSystemdService(service.component, service.path, service.path, False, True)
            for service in services
        )

    def identifier_of(name: str) -> str:
        return name.removeprefix("ohana-").removesuffix(".service")

    def start(name: str) -> None:
        platform.operations.append(f"start:{name}")
        platform.running.add(identifier_of(name))

    def stop(name: str) -> None:
        platform.operations.append(f"stop:{name}")
        platform.running.discard(identifier_of(name))

    def install_configurations(_files) -> tuple[()]:
        platform.vision_yaml.write_text("name: après\n", encoding="utf-8")
        return ()

    def prepare_administration(**_options) -> AdministrationPreparation:
        return AdministrationPreparation(configured=True, dhcp_enabled=False, token_created=False)

    replacements = {
        "PreviousVersions": platform.previous,
        "SYSTEMD_SYSTEM_DIRECTORY": platform.unit.parent,
        "_prepare_dependencies": lambda _manifest, components, _directory: components,
        "wait_until_healthy": platform.health,
        "_download_components": lambda manifest, directory: tuple(
            DownloadedComponent(component, directory / component.package.filename)
            for component in manifest.components
        ),
        "_download_configurations": lambda *_args: (),
        "_ensure_service_accounts": lambda _manifest: (),
        "_generate_services": lambda manifest, directory: tuple(
            GeneratedSystemdService(
                component, directory / f"ohana-{component.identifier}.service", ""
            )
            for component in manifest.components
            if component.package.type == "wheel"
        ),
        "_install_configurations": install_configurations,
        "ensure_rclone": lambda: "1.0",
        "refresh_local_identity": lambda: ("age1managedrecipient", None),
        "stop_systemd_service": stop,
        "start_systemd_service": start,
        "reload_systemd_daemon": lambda: platform.operations.append("reload"),
        "_reload_systemd": lambda: None,
        "prepare_administration": prepare_administration,
        "activate_administration": lambda _administration: None,
        "_replace_services": replace_units,
        "_enable_services": lambda _services: None,
        "_start_services": lambda services: [
            start(service.source_path.name) for service in services
        ],
        "_check_services": lambda services: tuple(
            SystemdServiceStatus(service.source_path.name, True, "active") for service in services
        ),
    }
    for identifier in IDENTIFIERS:
        replacements[f"_install_{identifier}"] = replace_package(identifier)
    for name, value in replacements.items():
        monkeypatch.setattr(update, name, value)
    return platform


def _plan() -> update._UpdatePlan:
    components = tuple(
        ComponentManifest(
            identifier=identifier,
            name=f"Ohana-{identifier.title()}",
            repository=f"cedric-HAOS/Ohana-{identifier.title()}",
            version="1.1.0",
            release_tag="v1.1.0",
            package=ComponentPackage(
                type="static" if identifier == "shizune" else "wheel",
                filename=f"{identifier}-1.1.0",
            ),
            static=StaticInstallation(directory=Path("/var/www/shizune"))
            if identifier == "shizune"
            else None,
        )
        for identifier in IDENTIFIERS
    )
    manifest = PlatformManifest(
        schema_version=1,
        platform_name="Ohana",
        platform_version="1.1.0",
        runtime=RuntimeManifest(minimum_python_version="3.13"),
        components=components,
        compatibility=CompatibilityManifest(
            operating_system_family="Linux", service_manager="systemd"
        ),
    )
    return update._UpdatePlan(manifest, components)


def _assert_previous_platform_is_back(platform: Platform) -> None:
    assert platform.versions() == ["1.0.0"] * 3
    assert platform.running == {"agent", "vision"}
    assert platform.vision_yaml.read_text(encoding="utf-8") == "name: avant\n"
    assert "avant" in platform.unit.read_text(encoding="utf-8")
    assert platform.leftovers() == []


def test_successful_update_leaves_nothing_behind(platform: Platform, tmp_path: Path) -> None:
    assert update._apply_update(_plan(), tmp_path) == 0

    assert platform.versions() == ["1.1.0"] * 3
    assert platform.running == {"agent", "vision"}
    assert platform.vision_yaml.read_text(encoding="utf-8") == "name: après\n"
    assert platform.leftovers() == []


def test_active_service_answering_500_rolls_everything_back(
    platform: Platform, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """4 décembre 2026 : Vision était active et répondait 500 à tout."""
    platform.broken = {"vision": {"1.1.0"}}

    assert update._apply_update(_plan(), tmp_path) == update.UPDATE_ERROR

    _assert_previous_platform_is_back(platform)
    output = capsys.readouterr().out
    assert "ohana-vision.service ne répond pas : HTTP 500" in output
    assert "Les versions précédentes sont de nouveau en service" in output


@pytest.mark.parametrize("step", ["_install_vision", "prepare_administration", "_start_services"])
@pytest.mark.parametrize("error", [PackageInstallationError("panne"), OSError("disque plein")])
def test_failure_at_any_step_rolls_everything_back(
    platform: Platform,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    step: str,
    error: Exception,
) -> None:
    def fail(*_args, **_options):
        raise error

    monkeypatch.setattr(update, step, fail)

    if isinstance(error, OSError):
        with pytest.raises(OSError, match="disque plein"):
            update._apply_update(_plan(), tmp_path)
    else:
        assert update._apply_update(_plan(), tmp_path) == update.UPDATE_ERROR

    _assert_previous_platform_is_back(platform)


def test_unavailable_dependency_never_stops_a_service(
    platform: Platform, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_args):
        raise PackageInstallationError("réseau coupé")

    monkeypatch.setattr(update, "_prepare_dependencies", fail)

    with pytest.raises(PackageInstallationError, match="réseau coupé"):
        update._apply_update(_plan(), tmp_path)

    assert platform.operations == []
    _assert_previous_platform_is_back(platform)


def test_already_broken_service_does_not_block_its_fix(
    platform: Platform, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    platform.broken = {"vision": {"1.0.0", "1.1.0"}}

    assert update._apply_update(_plan(), tmp_path) == update.UPDATE_DEGRADED

    assert platform.versions() == ["1.1.0"] * 3
    assert platform.leftovers() == []
    assert "ne répondait déjà pas avant la mise à jour" in capsys.readouterr().out


def test_already_broken_service_does_not_hide_another_regression(
    platform: Platform, tmp_path: Path
) -> None:
    platform.broken = {"vision": {"1.0.0", "1.1.0"}, "agent": {"1.1.0"}}

    assert update._apply_update(_plan(), tmp_path) == update.UPDATE_ERROR

    _assert_previous_platform_is_back(platform)


def test_migrated_database_returns_to_its_previous_schema(platform: Platform) -> None:
    previous = platform.previous()
    previous.set_aside(("vision",))
    platform.write("vision", "1.1.0")
    _write_database(platform.database, schema=3, rows=("après",))

    assert previous.restore() == (["Ohana-Vision"], [])

    assert _read_database(platform.database) == (2, ["avant"])
    assert platform.leftovers() == []


def test_unmigrated_database_keeps_its_latest_data(platform: Platform) -> None:
    previous = platform.previous()
    previous.set_aside(("vision",))
    _write_database(platform.database, schema=2, rows=("après",))

    previous.restore()

    assert _read_database(platform.database) == (2, ["avant", "après"])


def test_next_update_finishes_an_interrupted_one(
    platform: Platform, capsys: pytest.CaptureFixture[str]
) -> None:
    """Coupure de courant pendant pip : la nouvelle installation est incomplète."""
    platform.running = set()
    platform.previous().set_aside(IDENTIFIERS)
    platform.path("agent").mkdir()
    _write_database(platform.database, schema=3, rows=("après",))

    update._recover_interrupted_update()

    _assert_previous_platform_is_back(platform)
    assert _read_database(platform.database) == (2, ["avant"])
    assert "a été interrompue" in capsys.readouterr().out


def test_interruption_during_final_cleanup_keeps_the_new_version(platform: Platform) -> None:
    platform.previous().set_aside(("agent",))
    platform.write("agent", "1.1.0")
    # Coupure entre le renommage et la suppression.
    previous_path(platform.path("agent")).rename(platform.root / "opt/ohana-agent.obsolete")

    update._recover_interrupted_update()

    assert platform.version("agent") == "1.1.0"
    assert platform.operations == []
    assert platform.leftovers() == []


def test_one_unrestorable_component_does_not_prevent_the_others(
    platform: Platform, monkeypatch: pytest.MonkeyPatch
) -> None:
    previous = platform.previous()
    previous.set_aside(IDENTIFIERS)
    rename = Path.rename

    def refuse_vision(path: Path, target: Path) -> Path:
        if path.name == "ohana-vision.previous":
            raise PermissionError("refusé")
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", refuse_vision)
    restored, errors = previous.restore()

    assert restored == ["Ohana-Agent", "Ohana-Shizune"]
    assert len(errors) == 1 and "refusé" in errors[0]
    # Rien de ce qui permet une nouvelle tentative n'est effacé.
    assert [component.identifier for component in previous.pending()] == ["vision"]
    assert (platform.root / "rollback").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="signaux POSIX")
def test_closed_session_rolls_back(
    platform: Platform, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = signal.getsignal(signal.SIGHUP)
    monkeypatch.setattr(
        update, "_install_vision", lambda *_args, **_options: signal.raise_signal(signal.SIGHUP)
    )

    with pytest.raises(SystemExit):
        update._apply_update(_plan(), tmp_path)

    _assert_previous_platform_is_back(platform)
    assert signal.getsignal(signal.SIGHUP) is before


@pytest.mark.skipif(sys.platform == "win32", reason="verrou POSIX")
def test_second_simultaneous_update_is_refused(tmp_path: Path) -> None:
    lock = tmp_path / "update.lock"

    with (
        exclusive_update(lock),
        pytest.raises(PackageInstallationError, match="déjà en cours"),
        exclusive_update(lock),
    ):
        pass

    with exclusive_update(lock):
        pass
