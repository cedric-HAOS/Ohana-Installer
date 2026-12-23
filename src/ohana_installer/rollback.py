"""Versions précédentes conservées pendant une mise à jour.

Un environnement Python ne se déplace pas : ses commandes contiennent son chemin
absolu. L'ancienne installation est donc renommée en `<chemin>.previous`, la
nouvelle est construite au chemin définitif, puis l'ancienne est supprimée ou remise
en place par simple renommage.

La présence d'un répertoire `.previous` signifie toujours qu'une mise à jour n'est
pas terminée, même après une coupure de courant : la commande suivante la reprend.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path

from ohana_installer.administration import (
    AGENT_CONFIGURATION_DIRECTORY,
    VISION_CONFIGURATION_DIRECTORY,
)
from ohana_installer.commands.install import (
    AGENT_IDENTIFIER,
    AGENT_INSTALLATION_PATH,
    SHIZUNE_IDENTIFIER,
    SHIZUNE_INSTALLATION_PATH,
    VISION_IDENTIFIER,
    VISION_INSTALLATION_PATH,
)
from ohana_installer.python_package import PackageInstallationError
from ohana_installer.systemd import SYSTEMD_SYSTEM_DIRECTORY

PREVIOUS_SUFFIX = ".previous"
OBSOLETE_SUFFIX = ".obsolete"
ROLLBACK_DIRECTORY = Path("/var/lib/ohana-installer/rollback")
LOCK_PATH = Path("/run/ohana-update.lock")


@dataclass(frozen=True)
class ProtectedComponent:
    """Installation remplacée par une mise à jour et bases qu'elle peut migrer."""

    identifier: str
    name: str
    installation_path: Path
    databases: tuple[Path, ...] = ()


# Seules les bases dont la version de schéma est vérifiée au démarrage : une ancienne
# version refuse de démarrer sur un schéma plus récent.
PROTECTED_COMPONENTS = (
    ProtectedComponent(
        AGENT_IDENTIFIER,
        "Ohana-Agent",
        AGENT_INSTALLATION_PATH,
        (Path("/var/lib/ohana-agent/vision-outbox.db"),),
    ),
    ProtectedComponent(
        VISION_IDENTIFIER,
        "Ohana-Vision",
        VISION_INSTALLATION_PATH,
        (Path("/var/lib/ohana-vision/vision.db"),),
    ),
    ProtectedComponent(SHIZUNE_IDENTIFIER, "Ohana-Shizune", SHIZUNE_INSTALLATION_PATH),
)


def previous_path(installation_path: Path) -> Path:
    """Emplacement de la version précédente d'une installation."""

    return installation_path.with_name(installation_path.name + PREVIOUS_SUFFIX)


def _obsolete_path(installation_path: Path) -> Path:
    return installation_path.with_name(installation_path.name + OBSOLETE_SUFFIX)


def leftover_paths(
    components: Iterable[ProtectedComponent] = PROTECTED_COMPONENTS,
) -> tuple[Path, ...]:
    """Répertoires laissés par une mise à jour interrompue."""

    return tuple(
        path
        for component in components
        for path in (
            previous_path(component.installation_path),
            _obsolete_path(component.installation_path),
        )
        if path.exists()
    )


@dataclass
class PreviousVersions:
    """Mettre de côté, remettre en place ou oublier les versions précédentes."""

    components: tuple[ProtectedComponent, ...] = PROTECTED_COMPONENTS
    directory: Path = ROLLBACK_DIRECTORY
    configuration_directories: tuple[Path, ...] = (
        AGENT_CONFIGURATION_DIRECTORY,
        VISION_CONFIGURATION_DIRECTORY,
    )
    system_directory: Path = SYSTEMD_SYSTEM_DIRECTORY
    _files: dict[Path, bytes] = field(default_factory=dict, repr=False)

    def pending(self) -> tuple[ProtectedComponent, ...]:
        """Composants dont une version précédente attend encore."""

        return tuple(
            component
            for component in self.components
            if previous_path(component.installation_path).exists()
        )

    def remember_files(self) -> None:
        """Retenir les configurations YAML et les unités avant toute écriture.

        En mémoire seulement : elles peuvent contenir des secrets. Les autres
        fichiers (jetons, session iCloud) sont renouvelés pendant la mise à jour et
        ne doivent pas revenir en arrière.
        """

        paths = list(self.system_directory.glob("ohana-*"))
        for directory in self.configuration_directories:
            paths.extend(directory.rglob("*.yaml"))
        try:
            self._files = {
                path: path.read_bytes()
                for path in paths
                if path.is_file() and not path.is_symlink()
            }
        except OSError as error:
            raise PackageInstallationError(
                f"Lecture des configurations actuelles impossible : {error}"
            ) from error

    def set_aside(self, identifiers: Iterable[str]) -> None:
        """Conserver les versions installées; les services doivent être arrêtés."""

        selected = set(identifiers)
        for component in self.components:
            path = component.installation_path
            if component.identifier not in selected or not path.exists():
                continue
            if path.is_symlink() or not path.is_dir():
                raise PackageInstallationError(
                    f"Le chemin d'installation {path} n'est pas un répertoire sûr."
                )
            previous = previous_path(path)
            if previous.exists():
                raise PackageInstallationError(f"Une version précédente existe déjà : {previous}.")
            try:
                for database in component.databases:
                    self._copy_database(component, database)
                path.rename(previous)
            except (OSError, sqlite3.Error) as error:
                raise PackageInstallationError(
                    f"Impossible de conserver la version actuelle de {component.name} : {error}"
                ) from error

    def restore(self) -> tuple[list[str], list[str]]:
        """Remettre ce qui a été conservé; rendre les composants remis et les erreurs.

        Un échec sur un élément n'empêche pas de remettre les autres.
        """

        restored: list[str] = []
        errors: list[str] = []

        for component in self.pending():
            path = component.installation_path
            obsolete = _obsolete_path(path)
            try:
                # Les bases d'abord : `.previous` reste le témoin d'un retour inachevé.
                for database in component.databases:
                    self._restore_database(component, database)
                if path.exists():
                    if obsolete.exists():
                        shutil.rmtree(obsolete)
                    path.rename(obsolete)
                previous_path(path).rename(path)
            except (OSError, sqlite3.Error) as error:
                errors.append(f"{component.name} : {error}")
                continue
            restored.append(component.name)

        for path, content in self._files.items():
            try:
                # Réécriture sur place : propriétaire et droits sont conservés.
                if path.is_file() and path.read_bytes() != content:
                    path.write_bytes(content)
            except OSError as error:
                errors.append(f"{path} : {error}")

        if not self.pending():
            self.clean()
        return restored, errors

    def forget(self) -> None:
        """Valider la mise à jour et supprimer les versions précédentes."""

        for component in self.pending():
            path = component.installation_path
            obsolete = _obsolete_path(path)
            try:
                if obsolete.exists():
                    shutil.rmtree(obsolete)
                # Un renommage est indivisible : une suppression interrompue ne laisse
                # jamais une version précédente incomplète qui serait remise en place.
                previous_path(path).rename(obsolete)
            except OSError as error:
                raise PackageInstallationError(
                    f"Impossible de supprimer {previous_path(path)} : {error}"
                ) from error
        self.clean()

    def clean(self) -> None:
        """Supprimer les restes sans utilité, sans jamais échouer."""

        for component in self.components:
            shutil.rmtree(_obsolete_path(component.installation_path), ignore_errors=True)
        shutil.rmtree(self.directory, ignore_errors=True)

    def _copy_path(self, component: ProtectedComponent, database: Path) -> Path:
        return self.directory / f"{component.identifier}-{database.name}"

    def _copy_database(self, component: ProtectedComponent, database: Path) -> None:
        if not database.is_file():
            return
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        destination = self._copy_path(component, database)
        partial = destination.with_name(destination.name + ".partial")
        partial.unlink(missing_ok=True)
        _copy_sqlite(database, partial)
        partial.replace(destination)

    def _restore_database(self, component: ProtectedComponent, database: Path) -> None:
        """Remettre une base seulement si la nouvelle version a changé son schéma.

        Sinon la base actuelle, qui contient les dernières données, est gardée.
        """

        copy = self._copy_path(component, database)
        if not copy.is_file():
            return
        if database.is_file() and _schema_version(database) == _schema_version(copy):
            return
        _copy_sqlite(copy, database)


def _schema_version(path: Path) -> int:
    with closing(sqlite3.connect(path)) as connection:
        return int(connection.execute("PRAGMA user_version").fetchone()[0])


def _copy_sqlite(source: Path, destination: Path) -> None:
    """Copier par SQLite, qui inclut un journal WAL et garde le fichier de destination."""

    with (
        closing(sqlite3.connect(source)) as source_connection,
        closing(sqlite3.connect(destination)) as destination_connection,
    ):
        source_connection.backup(destination_connection)


@contextmanager
def exclusive_update(path: Path = LOCK_PATH) -> Iterator[None]:
    """Refuser deux mises à jour simultanées (minuteur et commande manuelle).

    Sans ce verrou, la seconde prendrait la première pour une mise à jour
    interrompue et remettrait l'ancienne version sous ses pieds.
    """

    try:
        import fcntl
    except ImportError:  # Windows, développement seulement.
        yield
        return

    try:
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as error:
        raise PackageInstallationError(f"Verrou de mise à jour impossible : {error}") from error
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise PackageInstallationError("Une autre mise à jour est déjà en cours.") from error
        yield
    finally:
        with suppress(OSError):
            os.close(descriptor)
