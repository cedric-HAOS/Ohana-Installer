"""HTTPS et connexion de Vision : autorité locale, certificat et configuration.

L'autorité est dédiée à Vision et limitée à son nom et à son adresse : si sa clé
fuitait, elle ne permettrait pas d'imiter un autre site. Sa clé reste sur INFRA-01,
hors de `/etc/ohana-vision` que l'Agent sauvegarde.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from ohana_installer.administration import (
    OPENSSL_PATH,
    VISION_CONFIGURATION_DIRECTORY,
    VISION_CONFIGURATION_PATH,
    AdministrationPreparationError,
    _append_section_if_missing,
    _secure_mutable_path,
    _secure_root_secret,
)

VISION_GROUP = "ohana-vision"
VISION_TLS_DIRECTORY = VISION_CONFIGURATION_DIRECTORY / "tls"
VISION_AUTHORITY_DIRECTORY = Path("/var/lib/ohana-installer/vision-ca")
DEFAULT_NAME = "vision.ohana.lan"
DEFAULT_ADDRESS = "192.168.1.10"
HTTPS_PORT = 8443
AUTHORITY_DAYS = 3650
# Limite acceptée par iOS.
CERTIFICATE_DAYS = 825
RENEWAL_SECONDS = 60 * 24 * 3600

NAME_PATTERN = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+")


class VisionAccessError(RuntimeError):
    """Erreur pendant la préparation de l'accès à Vision."""


@dataclass(frozen=True)
class VisionCertificates:
    """Fichiers du certificat de Vision et de son autorité."""

    tls_directory: Path = VISION_TLS_DIRECTORY
    authority_directory: Path = VISION_AUTHORITY_DIRECTORY
    openssl_path: Path = OPENSSL_PATH
    secure_ownership: bool = True

    @property
    def certificate(self) -> Path:
        return self.tls_directory / "vision.crt"

    @property
    def private_key(self) -> Path:
        return self.tls_directory / "vision.key"

    @property
    def public_authority(self) -> Path:
        return self.tls_directory / "ohana-vision-ca.crt"

    @property
    def authority_certificate(self) -> Path:
        return self.authority_directory / "ca.crt"

    @property
    def authority_key(self) -> Path:
        return self.authority_directory / "ca.key"

    def authority_available(self) -> bool:
        """La clé est absente après une restauration d'INFRA-01 : elle n'est pas sauvegardée."""
        return self.authority_certificate.is_file() and self.authority_key.is_file()

    def needs_renewal(self) -> bool:
        """Un certificat absent ou proche de sa fin est à refaire."""
        if not (self.certificate.is_file() and self.private_key.is_file()):
            return True
        return not self._succeeds(
            "x509", "-checkend", str(RENEWAL_SECONDS), "-noout", "-in", str(self.certificate)
        )

    def subject(self) -> tuple[str, str] | None:
        """Nom et adresse du certificat en place."""
        if not self.certificate.is_file():
            return None
        output = self._run("x509", "-noout", "-ext", "subjectAltName", "-in", str(self.certificate))
        name = re.search(r"DNS:([^,\s]+)", output)
        address = re.search(r"IP Address:([^,\s]+)", output)
        return (name[1], address[1]) if name and address else None

    def fingerprint(self) -> str:
        """Empreinte à comparer en installant l'autorité sur un appareil."""
        output = self._run(
            "x509", "-noout", "-fingerprint", "-sha256", "-in", str(self.public_authority)
        )
        return output.strip().rpartition("=")[2]

    def issue(self, *, name: str, address: str) -> bool:
        """Émettre le certificat ; rendre True si une nouvelle autorité a été créée."""
        for directory in (self.authority_directory, self.tls_directory):
            directory.mkdir(parents=True, exist_ok=True)
        self.authority_directory.chmod(0o700)

        with tempfile.TemporaryDirectory(dir=self.authority_directory) as temporary:
            work = Path(temporary)
            created = not self.authority_available()
            authority = work if created else self.authority_directory
            if created:
                self._create_authority(work, name=name, address=address)
            self._run(
                *("req", "-new", "-newkey", "rsa:3072", "-sha256", "-nodes"),
                *("-subj", f"/CN={name}"),
                *("-addext", f"subjectAltName=DNS:{name},IP:{address}"),
                *("-addext", "basicConstraints=critical,CA:FALSE"),
                *("-addext", "keyUsage=critical,digitalSignature,keyEncipherment"),
                *("-addext", "extendedKeyUsage=serverAuth"),
                *("-keyout", str(work / "vision.key"), "-out", str(work / "vision.csr")),
            )
            self._run(
                *("x509", "-req", "-in", str(work / "vision.csr")),
                *("-CA", str(authority / "ca.crt"), "-CAkey", str(authority / "ca.key")),
                *("-CAserial", str(work / "ca.srl"), "-CAcreateserial"),
                *("-days", str(CERTIFICATE_DAYS), "-sha256", "-copy_extensions", "copy"),
                *("-out", str(work / "vision.crt")),
            )
            # Refuse aussi un nom ou une adresse que l'autorité n'a pas le droit de signer.
            self._run(
                *("verify", "-x509_strict", "-CAfile", str(authority / "ca.crt")),
                str(work / "vision.crt"),
            )
            if created:
                (work / "ca.key").replace(self.authority_key)
                (work / "ca.crt").replace(self.authority_certificate)
            self._publish(work)
        return created

    def _create_authority(self, work: Path, *, name: str, address: str) -> None:
        self._run(
            *("req", "-x509", "-newkey", "rsa:3072", "-sha256", "-nodes"),
            *("-days", str(AUTHORITY_DAYS), "-subj", "/CN=Ohana Vision Local CA"),
            *("-addext", "basicConstraints=critical,CA:TRUE,pathlen:0"),
            *("-addext", "keyUsage=critical,keyCertSign,cRLSign"),
            "-addext",
            f"nameConstraints=critical,permitted;DNS:{name},permitted;IP:{address}/255.255.255.255",
            *("-keyout", str(work / "ca.key"), "-out", str(work / "ca.crt")),
        )

    def _publish(self, work: Path) -> None:
        (work / "ohana-vision-ca.crt").write_bytes(self.authority_certificate.read_bytes())
        if self.secure_ownership:
            _secure_root_secret(self.authority_key)
            _secure_mutable_path(self.tls_directory, group_name=VISION_GROUP, mode=0o750)
        for path, mode in (
            (self.private_key, 0o640),
            (self.certificate, 0o644),
            (self.public_authority, 0o644),
        ):
            replacement = path.with_name(f"{path.name}.new")
            replacement.unlink(missing_ok=True)
            replacement.touch(mode=0o600)
            replacement.write_bytes((work / path.name).read_bytes())
            if self.secure_ownership:
                _secure_mutable_path(replacement, group_name=VISION_GROUP, mode=mode)
            replacement.replace(path)

    def _succeeds(self, *arguments: str) -> bool:
        return self._execute(arguments).returncode == 0

    def _run(self, *arguments: str) -> str:
        completed = self._execute(arguments)
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout).strip()
            raise VisionAccessError(f"OpenSSL a échoué ({arguments[0]}) : {detail}")
        return completed.stdout

    def _execute(self, arguments: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                [str(self.openssl_path), *arguments],
                check=False,
                capture_output=True,
                text=True,
            )
        except OSError as error:
            raise VisionAccessError(f"OpenSSL est introuvable : {error}") from error


def security_section(path: Path = VISION_CONFIGURATION_PATH) -> dict[str, Any] | None:
    """Section `security` de Vision ; None tant que la connexion n'est pas activée."""
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise VisionAccessError(f"Configuration de Vision illisible : {error}") from error
    section = document.get("security") if isinstance(document, dict) else None
    return section if isinstance(section, dict) else None


def add_security_section(path: Path, *, name: str, certificates: VisionCertificates) -> None:
    """Activer HTTPS et la connexion dans `vision.yaml`."""
    _append_section_if_missing(
        path,
        section_name="security",
        content="\n".join(
            (
                "security:",
                f"  https_port: {HTTPS_PORT}",
                f"  public_name: {name}",
                f"  certificate_file: {certificates.certificate.as_posix()}",
                f"  private_key_file: {certificates.private_key.as_posix()}",
                f"  authority_file: {certificates.public_authority.as_posix()}",
                "  database_path: /var/lib/ohana-vision/access.db",
                "",
            )
        ),
    )


def renew_during_update(
    *,
    configuration_path: Path = VISION_CONFIGURATION_PATH,
    certificates: VisionCertificates | None = None,
) -> str | None:
    """Renouveler un certificat proche de sa fin ; rendre le message à afficher.

    Une mise à jour n'échoue jamais pour cette raison, et ne remplace jamais
    l'autorité : tous les appareils cesseraient de faire confiance à Vision.
    """
    certificates = certificates or VisionCertificates()
    try:
        if not configuration_path.is_file() or security_section(configuration_path) is None:
            return None
        if not certificates.needs_renewal():
            return None
        subject = certificates.subject()
        if subject is None or not certificates.authority_available():
            return (
                "⚠ Le certificat de Vision est à refaire et son autorité est absente : "
                "lancez « sudo ohana vision-access »."
            )
        name, address = subject
        certificates.issue(name=name, address=address)
    except (VisionAccessError, AdministrationPreparationError, OSError) as error:
        return f"⚠ Certificat de Vision non renouvelé : {error}"
    return "✓ Certificat de Vision renouvelé."
