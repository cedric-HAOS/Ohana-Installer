"""Commande `vision-access` : HTTPS et mot de passe de Vision."""

from __future__ import annotations

import argparse
import ipaddress
import subprocess
from pathlib import Path

from ohana_installer.administration import (
    VISION_CONFIGURATION_PATH,
    AdministrationPreparationError,
)
from ohana_installer.environment import check_administrator
from ohana_installer.health import wait_until_healthy
from ohana_installer.systemd import (
    SystemdCommandError,
    start_systemd_service,
    stop_systemd_service,
)
from ohana_installer.vision_access import (
    DEFAULT_ADDRESS,
    DEFAULT_NAME,
    HTTPS_PORT,
    NAME_PATTERN,
    VisionAccessError,
    VisionCertificates,
    add_security_section,
    security_section,
)

VISION_ACCESS_ERROR = 3
VISION_EXECUTABLE = Path("/opt/ohana-vision/venv/bin/ohana-vision")
VISION_SERVICE = "ohana-vision.service"
START_TIMEOUT_SECONDS = 60.0


def configure_parser(subparsers: argparse._SubParsersAction) -> None:
    """Configurer la sous-commande vision-access."""
    parser = subparsers.add_parser(
        "vision-access",
        help="Activer HTTPS et la connexion de Vision, ou changer son mot de passe.",
    )
    parser.add_argument(
        "--name",
        default=None,
        help=f"Nom de Vision sur le réseau (par défaut : {DEFAULT_NAME}).",
    )
    parser.add_argument(
        "--address",
        default=None,
        help=f"Adresse IPv4 d'INFRA-01 (par défaut : {DEFAULT_ADDRESS}).",
    )
    parser.set_defaults(command_handler=run)


def run(args: argparse.Namespace) -> int:
    """Définir le mot de passe, puis activer HTTPS s'il ne l'est pas encore."""
    administrator = check_administrator()
    if not administrator.success:
        print(f"✗ {administrator.message}")
        return VISION_ACCESS_ERROR
    try:
        _apply(args.name, args.address)
    except (VisionAccessError, AdministrationPreparationError, OSError) as error:
        print(f"✗ {error}")
        return VISION_ACCESS_ERROR
    return 0


def _apply(name: str | None, address: str | None) -> None:
    certificates = VisionCertificates()
    already_active = security_section(VISION_CONFIGURATION_PATH) is not None
    current = certificates.subject() if already_active else None
    if already_active and (name or address):
        raise VisionAccessError(
            "Le nom et l'adresse ne se changent plus après l'activation : "
            "voir « Accès à Vision » dans docs/Installation.md."
        )
    chosen_name, chosen_address = current or (name or DEFAULT_NAME, address or DEFAULT_ADDRESS)
    _validate(chosen_name, chosen_address)
    _require_supported_vision()

    # D'abord le mot de passe : l'abandonner ne change rien à Vision.
    _define_password()

    authority_created = False
    if not already_active or certificates.needs_renewal():
        authority_created = certificates.issue(name=chosen_name, address=chosen_address)
        print("✓ Certificat de Vision créé.")
        _restart(certificates, name=chosen_name, activate=not already_active)
    print()
    print(f"✓ Vision s'ouvre sur https://{chosen_name}:{HTTPS_PORT}")
    print(f"  ou, sans DNS, sur https://{chosen_address}:{HTTPS_PORT}")
    if authority_created or not already_active:
        _display_next_steps(certificates, name=chosen_name, address=chosen_address)


def _validate(name: str, address: str) -> None:
    if not NAME_PATTERN.fullmatch(name):
        raise VisionAccessError(f"Nom invalide : {name}.")
    try:
        ipaddress.IPv4Address(address)
    except ValueError as error:
        raise VisionAccessError(f"Adresse IPv4 invalide : {address}.") from error


def _require_supported_vision() -> None:
    if not VISION_EXECUTABLE.is_file():
        raise VisionAccessError("Vision n'est pas installée.")
    completed = subprocess.run(
        [str(VISION_EXECUTABLE), "--help"], check=False, capture_output=True, text=True
    )
    if "--set-password" not in completed.stdout:
        raise VisionAccessError(
            "Cette version de Vision ne gère pas la connexion : lancez « sudo ohana update »."
        )


def _define_password() -> None:
    completed = subprocess.run(
        [
            *("runuser", "-u", "ohana-vision", "--"),
            *(str(VISION_EXECUTABLE), "--config", str(VISION_CONFIGURATION_PATH)),
            "--set-password",
        ],
        check=False,
    )
    if completed.returncode != 0:
        raise VisionAccessError("Mot de passe inchangé ; rien d'autre n'a été modifié.")


def _restart(certificates: VisionCertificates, *, name: str, activate: bool) -> None:
    """Redémarrer Vision ; revenir à l'ancienne configuration si elle ne répond pas."""
    previous = VISION_CONFIGURATION_PATH.read_bytes()
    if activate:
        add_security_section(VISION_CONFIGURATION_PATH, name=name, certificates=certificates)
    print("Redémarrage de Vision...")
    reason = _restart_failure()
    if reason is None:
        return
    if activate:
        VISION_CONFIGURATION_PATH.write_bytes(previous)
        restored = _restart_failure()
        state = (
            "Vision est revenue à son accès précédent"
            if restored is None
            else f"et Vision ne répond toujours pas ({restored})"
        )
        raise VisionAccessError(f"HTTPS non activé : {reason}. {state}.")
    raise VisionAccessError(f"Vision ne répond pas : {reason}.")


def _restart_failure() -> str | None:
    try:
        stop_systemd_service(VISION_SERVICE)
        start_systemd_service(VISION_SERVICE)
    except SystemdCommandError as error:
        return str(error).rstrip(".")
    return wait_until_healthy(("vision",), timeout=START_TIMEOUT_SECONDS).get("vision")


def _display_next_steps(certificates: VisionCertificates, *, name: str, address: str) -> None:
    print()
    print("À faire une fois :")
    print(f"  1. Dans AdGuard, ajouter la réécriture DNS {name} → {address}.")
    print("  2. Sur chaque appareil, installer l'autorité de Vision :")
    print(f"     http://{address}:8000/ohana-vision-ca.crt")
    print("     Son empreinte SHA-256 doit être :")
    print(f"     {certificates.fingerprint()}")
    print(f"  3. Sur l'iPhone, associer Shizune de nouveau : https://{name}:{HTTPS_PORT}/shizune/")
