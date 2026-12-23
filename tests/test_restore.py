"""Tests du contrat et des garde-fous de restauration INFRA-01."""

from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import subprocess
import tarfile
from contextlib import nullcontext
from dataclasses import replace
from datetime import timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from ohana_installer.commands import restore as restore_command
from ohana_installer.commands.restore import (
    _choose_remote_manifest,
    _icloud_config,
    _select_icloud_manifest,
)
from ohana_installer.icloud import TemporaryICloudSession
from ohana_installer.restore import (
    REQUIRED_PAYLOAD_ROOTS,
    RestoreError,
    _safe_member_path,
    _verify_and_remove_descriptor,
    apply_staged_configuration,
    decrypt_and_extract,
    install_platform,
    latest_local_backup,
    list_remote_backup_ids,
    list_remote_manifests,
    select_remote_manifest,
)
from ohana_installer.restore_manifest import (
    RestoreManifestError,
    parse_restore_manifest,
)


class NonClosingBytesIO(io.BytesIO):
    def close(self) -> None:
        pass


class PassthroughAgeProcess:
    def __init__(self, command) -> None:
        self.command = tuple(command)
        self.stdin = NonClosingBytesIO()
        self.input = self.stdin
        self.returncode = 0

    def communicate(self):
        destination = Path(self.command[self.command.index("--output") + 1])
        destination.write_bytes(self.input.getvalue())
        return b"", b""

    def kill(self) -> None:
        self.returncode = -9


def _manifest() -> bytes:
    return json.dumps(
        {
            "schema_version": 1,
            "backup_id": "20260813T120000Z",
            "created_at": "2026-08-13T12:00:00Z",
            "profile": "infra-01",
            "platform_version": "1.0.50",
            "agent_version": "1.12.7",
            "vision_version": "1.11.8",
            "archive": {
                "filename": "20260813T120000Z.tar.age",
                "size_bytes": 42,
                "sha256": "a" * 64,
                "encryption": "age",
            },
        }
    ).encode()


@pytest.mark.parametrize("break_on_close", (False, True))
@pytest.mark.parametrize("stderr", (b"age: no identity matched any of the recipients", b""))
def test_decrypt_reports_age_error_after_broken_pipe(
    tmp_path: Path, break_on_close: bool, stderr: bytes
) -> None:
    class BrokenInput:
        def write(self, _chunk):
            if not break_on_close:
                raise BrokenPipeError("pipe closed")

        def close(self):
            raise BrokenPipeError("pipe closed")

    class FailedAgeProcess:
        stdin = BrokenInput()
        returncode = 1
        collected = False

        def communicate(self):
            assert self.stdin is None
            self.collected = True
            return b"", stderr

    process = FailedAgeProcess()
    identity = tmp_path / "identity.agekey"
    identity.write_text("test", encoding="utf-8")
    expected = "no identity matched" if stderr else "interrompu"
    with pytest.raises(RestoreError, match=expected) as failure:
        decrypt_and_extract(
            io.BytesIO(b"encrypted"),
            manifest=parse_restore_manifest(_manifest()),
            identity_path=identity,
            staging_directory=tmp_path / "staging",
            popen_factory=lambda *_args, **_kwargs: process,
        )
    assert isinstance(failure.value.__cause__, BrokenPipeError)
    assert process.collected


def test_parse_restore_manifest_accepts_supported_contract() -> None:
    manifest = parse_restore_manifest(_manifest())

    assert manifest.backup_id == "20260813T120000Z"
    assert manifest.profile == "infra-01"
    assert manifest.archive.encryption == "age"


def test_parse_restore_manifest_rejects_unencrypted_archive() -> None:
    payload = json.loads(_manifest())
    payload["archive"]["encryption"] = "none"

    with pytest.raises(RestoreManifestError, match="age"):
        parse_restore_manifest(json.dumps(payload))


def test_decrypt_and_extract_accepts_gzip_compressed_tar(tmp_path: Path) -> None:
    descriptor = {
        "schema_version": 1,
        "backup_id": "20260813T120000Z",
        "created_at": "2026-08-13T12:00:00Z",
        "profile": "infra-01",
        "platform_version": "1.0.50",
        "agent_version": "1.12.7",
        "vision_version": "1.11.8",
    }
    encrypted = io.BytesIO()
    with tarfile.open(fileobj=encrypted, mode="w:gz") as archive:
        config = b"enabled: true\n"
        config_member = tarfile.TarInfo("etc/ohana-agent/shikamaru.yaml")
        config_member.size = len(config)
        archive.addfile(config_member, io.BytesIO(config))
        descriptor_body = (json.dumps(descriptor) + "\n").encode()
        descriptor_member = tarfile.TarInfo("ohana-backup/descriptor.json")
        descriptor_member.size = len(descriptor_body)
        archive.addfile(descriptor_member, io.BytesIO(descriptor_body))
    encrypted_body = encrypted.getvalue()
    payload = json.loads(_manifest())
    payload["archive"]["size_bytes"] = len(encrypted_body)
    payload["archive"]["sha256"] = hashlib.sha256(encrypted_body).hexdigest()
    manifest = parse_restore_manifest(json.dumps(payload))
    identity = tmp_path / "identity.agekey"
    identity.write_text("AGE-SECRET-KEY-1TEST\n", encoding="utf-8")

    members = decrypt_and_extract(
        io.BytesIO(encrypted_body),
        manifest=manifest,
        identity_path=identity,
        staging_directory=tmp_path / "restore",
        popen_factory=lambda command, **_kwargs: PassthroughAgeProcess(command),
    )

    restored = tmp_path / "restore/payload/etc/ohana-agent/shikamaru.yaml"
    assert restored.read_bytes() == b"enabled: true\n"
    assert restored in members


@pytest.mark.parametrize(
    "name",
    (
        "../../etc/shadow",
        "/etc/ohana-agent/shikamaru.yaml",
        "etc/ssh/sshd_config",
        "etc/ohana-agent/token-link",
    ),
)
def test_restore_rejects_unsafe_archive_members(name: str) -> None:
    member = tarfile.TarInfo(name)
    member.type = tarfile.SYMTYPE if name.endswith("token-link") else tarfile.REGTYPE

    with pytest.raises(RestoreError):
        _safe_member_path(member)


def test_restore_accepts_only_managed_configuration_member() -> None:
    member = tarfile.TarInfo("etc/ohana-agent/plugins/backup.yaml")
    member.type = tarfile.REGTYPE

    assert str(_safe_member_path(member)) == "etc/ohana-agent/plugins/backup.yaml"


@pytest.mark.parametrize("with_contents", (False, True))
@pytest.mark.parametrize(
    "mismatch", (None, "backup_id", "created_at", "agent_version", "unexpected")
)
def test_encrypted_descriptor_must_match_public_manifest(
    tmp_path: Path, with_contents: bool, mismatch: str | None
) -> None:
    manifest = parse_restore_manifest(_manifest())
    descriptor = tmp_path / "ohana-backup/descriptor.json"
    descriptor.parent.mkdir(parents=True)
    descriptor.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "backup_id": manifest.backup_id,
                "created_at": manifest.created_at,
                "profile": manifest.profile,
                "platform_version": manifest.platform_version,
                "agent_version": manifest.agent_version,
                "vision_version": manifest.vision_version,
            }
        ),
        encoding="utf-8",
    )

    if with_contents:
        payload = json.loads(descriptor.read_text(encoding="utf-8"))
        payload["contents"] = [str(root) for root in REQUIRED_PAYLOAD_ROOTS]
        descriptor.write_text(json.dumps(payload), encoding="utf-8")
        for root in REQUIRED_PAYLOAD_ROOTS:
            path = tmp_path.joinpath(*root.parts)
            if str(root) in {"etc/chrony/chrony.conf", "var/lib/ohana-vision/vision.db"}:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"payload")
            else:
                path.mkdir(parents=True, exist_ok=True)

    if mismatch is not None:
        payload = json.loads(descriptor.read_text(encoding="utf-8"))
        payload[mismatch] = "mismatch"
        descriptor.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(RestoreError, match="ne correspond pas"):
            _verify_and_remove_descriptor(tmp_path, manifest)
        assert descriptor.exists()
        return

    _verify_and_remove_descriptor(tmp_path, manifest)

    assert not descriptor.exists()


@pytest.mark.parametrize(
    "contents",
    (None, "etc/ohana-agent", [], ["../../etc/shadow"], [1]),
)
def test_descriptor_rejects_invalid_contents(tmp_path: Path, contents: object) -> None:
    manifest = parse_restore_manifest(_manifest())
    descriptor = tmp_path / "ohana-backup/descriptor.json"
    descriptor.parent.mkdir(parents=True)
    descriptor.write_text(json.dumps({"contents": contents}), encoding="utf-8")

    with pytest.raises(RestoreError, match="inventaire"):
        _verify_and_remove_descriptor(tmp_path, manifest)
    assert descriptor.exists()


def test_descriptor_rejects_missing_declared_payload(tmp_path: Path) -> None:
    manifest = parse_restore_manifest(_manifest())
    descriptor = tmp_path / "ohana-backup/descriptor.json"
    descriptor.parent.mkdir(parents=True)
    descriptor.write_text(
        json.dumps({"contents": [str(root) for root in REQUIRED_PAYLOAD_ROOTS]}),
        encoding="utf-8",
    )

    with pytest.raises(RestoreError, match="absent de l'archive"):
        _verify_and_remove_descriptor(tmp_path, manifest)
    assert descriptor.exists()


def test_encrypted_descriptor_rejects_manifest_archive_mismatch(tmp_path: Path) -> None:
    manifest = parse_restore_manifest(_manifest())
    descriptor = tmp_path / "ohana-backup/descriptor.json"
    descriptor.parent.mkdir(parents=True)
    descriptor.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "backup_id": "20260812T120000Z",
                "created_at": manifest.created_at,
                "profile": manifest.profile,
                "platform_version": manifest.platform_version,
                "agent_version": manifest.agent_version,
                "vision_version": manifest.vision_version,
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(RestoreError, match="ne correspond pas"):
        _verify_and_remove_descriptor(tmp_path, manifest)


def test_latest_local_backup_selects_latest_valid_directory(tmp_path: Path) -> None:
    for backup_id in ("20260812T120000Z", "20260813T120000Z"):
        directory = tmp_path / backup_id
        directory.mkdir()
        manifest = json.loads(_manifest())
        manifest["backup_id"] = backup_id
        manifest["archive"]["filename"] = f"{backup_id}.tar.age"
        (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (directory / f"{backup_id}.tar.age").write_bytes(b"archive")

    assert latest_local_backup(tmp_path).name == "20260813T120000Z"


def test_remote_selection_skips_newer_incomplete_backup() -> None:
    older_id = "20260812T120000Z"
    newer_id = "20260813T120000Z"
    payload = json.loads(_manifest())
    payload["backup_id"] = older_id
    payload["archive"]["filename"] = f"{older_id}.tar.age"

    def reader(backup_id: str) -> bytes:
        if backup_id == newer_id:
            raise RestoreError("manifest absent")
        return json.dumps(payload).encode()

    manifest, _content = select_remote_manifest(
        (older_id, newer_id),
        manifest_reader=reader,
    )

    assert manifest.backup_id == older_id


@pytest.mark.parametrize("choose_backup", (False, True))
def test_icloud_selection_reports_when_no_backup_exists(choose_backup: bool) -> None:
    with pytest.raises(
        RestoreError,
        match="Aucune sauvegarde INFRA-01 n'est disponible dans iCloud",
    ):
        _select_icloud_manifest(
            (),
            choose_backup=choose_backup,
            requested_id=None,
            manifest_reader=lambda _backup_id: pytest.fail("Aucun manifeste à lire."),
        )


def test_restore_reuses_persistent_icloud_connection_without_credentials(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    persistent = tmp_path / "agent-rclone.conf"
    persistent.write_text("[icloud]\n", encoding="utf-8")

    selected = _icloud_config(
        SimpleNamespace(rclone_config=None, apple_id=None),
        tmp_path,
        persistent_config=persistent,
        input_function=lambda _prompt: pytest.fail("Apple ID ne doit pas être demandé."),
        password_function=lambda _prompt: pytest.fail(
            "Le mot de passe Apple ne doit pas être demandé."
        ),
    )

    assert selected == persistent
    assert "Connexion iCloud existante réutilisée" in capsys.readouterr().out


def test_restore_honors_explicit_rclone_configuration(tmp_path: Path) -> None:
    explicit = tmp_path / "explicit.conf"
    explicit.write_text("[icloud]\n", encoding="utf-8")
    persistent = tmp_path / "persistent.conf"
    persistent.write_text("[icloud]\n", encoding="utf-8")

    selected = _icloud_config(
        SimpleNamespace(rclone_config=explicit, apple_id=None),
        tmp_path,
        persistent_config=persistent,
        input_function=lambda _prompt: pytest.fail("Apple ID ne doit pas être demandé."),
        password_function=lambda _prompt: pytest.fail(
            "Le mot de passe Apple ne doit pas être demandé."
        ),
    )

    assert selected == explicit


def test_icloud_choice_lists_valid_backups_and_selects_by_number(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Windows n'a pas de base de fuseaux horaires : l'heure d'été est donnée ici.
    paris_summer = timezone(timedelta(hours=2))
    monkeypatch.setattr(restore_command, "local_zone", lambda: paris_summer)
    newer = json.loads(_manifest())
    newer["backup_id"] = "20260814T120000Z"
    newer["created_at"] = "2026-08-14T12:00:00Z"
    newer["platform_version"] = "1.0.53"
    newer["archive"]["filename"] = "20260814T120000Z.tar.age"
    older = json.loads(_manifest())
    older["backup_id"] = "20260813T120000Z"

    manifests = {
        "20260813T120000Z": json.dumps(older).encode(),
        "20260814T120000Z": json.dumps(newer).encode(),
    }
    selected = _choose_remote_manifest(
        tuple(manifests),
        manifest_reader=manifests.__getitem__,
        input_function=lambda _prompt: "2",
    )

    assert selected is not None
    assert selected[0].backup_id == "20260813T120000Z"
    output = capsys.readouterr().out
    assert "14/08/2026 14:00" in output  # 12:00 UTC, heure de Paris
    assert "UTC" not in output
    assert "Platform 1.0.53" in output
    assert "Agent 1.12.7 / Vision 1.11.8" in output


def test_remote_manifest_listing_ignores_invalid_entries() -> None:
    available = list_remote_manifests(
        ("20260812T120000Z", "20260813T120000Z"),
        manifest_reader=lambda backup_id: (
            _manifest() if backup_id == "20260813T120000Z" else b"invalid"
        ),
    )

    assert [manifest.backup_id for manifest, _content in available] == ["20260813T120000Z"]


def test_missing_remote_backup_directory_means_no_backup(tmp_path: Path) -> None:
    result = list_remote_backup_ids(
        rclone_binary=Path("/usr/bin/rclone"),
        rclone_config=tmp_path / "rclone.conf",
        remote="icloud:Ohana/Backups/infra-01",
        command_runner=lambda command, **kwargs: subprocess.CompletedProcess(
            command,
            3,
            "",
            "ERROR : error listing: directory not found",
        ),
    )

    assert result == ()


def test_temporary_icloud_session_completes_two_factor(tmp_path: Path) -> None:
    config = tmp_path / "rclone.conf"
    responses = iter(
        (
            {"State": "challenge", "Option": {"Name": "config_2fa"}},
            {"State": ""},
        )
    )

    def runner(command, **_kwargs):
        config.write_text("[icloud]\n", encoding="utf-8")
        return subprocess.CompletedProcess(
            command,
            0,
            json.dumps(next(responses)),
            "",
        )

    session = TemporaryICloudSession(
        binary=Path("/usr/bin/rclone"),
        config_path=config,
        runner=runner,
    )
    continuation = session.begin("cedric@example.test", "secret")

    assert continuation is not None
    session.complete(continuation, "123456")
    assert config.is_file()


def test_install_platform_uses_saved_component_pair_for_fresh_machine(
    tmp_path: Path,
) -> None:
    manifest = parse_restore_manifest(_manifest())
    manifest = replace(manifest, platform_version=None)
    commands: list[tuple[str, ...]] = []

    def runner(command, **_kwargs):
        commands.append(tuple(command))
        return subprocess.CompletedProcess(command, 0)

    install_platform(
        manifest,
        command=("ohana",),
        command_runner=runner,
        agent_environment=tmp_path / "agent",
        vision_environment=tmp_path / "vision",
    )

    assert commands == [
        (
            "ohana",
            "install",
            "--yes",
            "--agent-version",
            "1.12.7",
            "--vision-version",
            "1.11.8",
            "--defer-age-identity",
        )
    ]


@pytest.mark.parametrize(("returncode", "accepted"), [(0, True), (4, True), (3, False)])
def test_restore_continues_when_a_service_was_already_failing(
    tmp_path: Path, returncode: int, accepted: bool
) -> None:
    """Les données restaurées ensuite sont peut-être ce qui répare le service."""
    expected = nullcontext() if accepted else pytest.raises(RestoreError)

    with expected:
        install_platform(
            parse_restore_manifest(_manifest()),
            command_runner=lambda command, **_options: subprocess.CompletedProcess(
                command, returncode
            ),
            agent_environment=tmp_path,
            vision_environment=tmp_path,
        )


def test_configuration_restore_rolls_back_on_validation_failure(tmp_path: Path) -> None:
    payload = tmp_path / "payload"
    source = payload / "etc/ohana-agent/shikamaru.yaml"
    source.parent.mkdir(parents=True)
    source.write_text("new\n", encoding="utf-8")
    destination_root = tmp_path / "machine"
    destination = destination_root / "etc/ohana-agent/shikamaru.yaml"
    destination.parent.mkdir(parents=True)
    destination.write_text("old\n", encoding="utf-8")
    commands: list[tuple[str, ...]] = []

    def runner(command, **_kwargs):
        normalized = tuple(command)
        commands.append(normalized)
        if normalized[1:3] == ("is-active", "ohana-agent.service"):
            return subprocess.CompletedProcess(normalized, 0, "active\n", "")
        if normalized[:2] == ("/usr/sbin/dnsmasq", "--test"):
            return subprocess.CompletedProcess(normalized, 1, "", "invalid")
        return subprocess.CompletedProcess(normalized, 0, "", "")

    with pytest.raises(RestoreError, match="dnsmasq"):
        apply_staged_configuration(
            payload,
            command_runner=runner,
            destination_root=destination_root,
            owner_restorer=lambda _path: None,
        )

    assert destination.read_text(encoding="utf-8") == "old\n"
    assert (
        "/usr/bin/systemctl",
        "start",
        "ohana-agent.service",
    ) in commands


@pytest.mark.parametrize("validation_fails", (False, True))
def test_database_restore_removes_stale_sidecars_and_rolls_back(tmp_path, validation_fails):
    payload = tmp_path / "payload"
    source = payload / "var/lib/ohana-vision/vision.db"
    source.parent.mkdir(parents=True)
    with sqlite3.connect(source) as connection:
        connection.execute("CREATE TABLE proof(value TEXT)")
        connection.execute("INSERT INTO proof VALUES ('restored')")
    machine = tmp_path / "machine"
    target = machine / "var/lib/ohana-vision/vision.db"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"old database")
    for suffix in ("-wal", "-shm"):
        target.with_name(target.name + suffix).write_bytes(b"old sidecar")

    def runner(command, **_kwargs):
        if command[1] == "is-active":
            return subprocess.CompletedProcess(command, 3, "inactive", "")
        if command[:2] == ("/usr/sbin/dnsmasq", "--test") and validation_fails:
            return subprocess.CompletedProcess(command, 1, "", "invalid")
        if command[1:3] == ("enable", "--now"):
            assert not target.with_name(target.name + "-wal").exists()
            assert not target.with_name(target.name + "-shm").exists()
        return subprocess.CompletedProcess(command, 0, "", "")

    if validation_fails:
        with pytest.raises(RestoreError):
            apply_staged_configuration(
                payload,
                command_runner=runner,
                destination_root=machine,
                owner_restorer=lambda _p: None,
            )
        assert target.read_bytes() == b"old database"
        for suffix in ("-wal", "-shm"):
            assert target.with_name(target.name + suffix).read_bytes() == b"old sidecar"
    else:
        apply_staged_configuration(
            payload, command_runner=runner, destination_root=machine, owner_restorer=lambda _p: None
        )
        with sqlite3.connect(target) as connection:
            assert connection.execute("SELECT value FROM proof").fetchall() == [("restored",)]


def test_restore_owner_reconciles_dhcp_permissions(monkeypatch):
    from ohana_installer.restore import _restore_owner

    ownership = []
    modes = []
    monkeypatch.setattr(
        "ohana_installer.restore.shutil.chown",
        lambda path, **kwargs: ownership.append((path, kwargs)),
    )
    monkeypatch.setattr(Path, "chmod", lambda path, mode: modes.append((path, mode)))
    path = Path("/etc/dnsmasq.d/00-ohana.conf")
    _restore_owner(path)
    assert ownership == [(path, {"user": "root", "group": "ohana-agent"})]
    assert modes == [(path, 0o660)]


def test_restore_owner_keeps_rclone_private_and_agent_writable(monkeypatch):
    from ohana_installer.restore import _restore_owner

    ownership = []
    modes = []
    monkeypatch.setattr(
        "ohana_installer.restore.shutil.chown",
        lambda path, **kwargs: ownership.append((path, kwargs)),
    )
    monkeypatch.setattr(Path, "chmod", lambda path, mode: modes.append((path, mode)))
    path = Path("/etc/ohana-agent/rclone.conf")
    _restore_owner(path)
    assert ownership == [(path, {"user": "ohana-agent", "group": "ohana-agent"})]
    assert modes == [(path, 0o600)]
