"""Signature des releases, avec de vraies clés OpenSSH jetables."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from ohana_installer import github, release_keys
from ohana_installer.github import (
    DownloadError,
    discover_latest_release,
    download_release_asset,
    find_release_asset,
    get_release_by_tag,
)
from ohana_installer.release_signature import find_ssh_keygen, signature_namespace

REPOSITORY = "cedric-HAOS/Ohana-Agent"
TAG = "v1.64.0"
WHEEL = "ohana_agent-1.64.0-py3-none-any.whl"
GOOD, BAD = b"wheel officiel", b"wheel remplace"


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("keys")
    for name in ("ohana", "autre"):
        subprocess.run(
            [find_ssh_keygen(), "-q", "-t", "ed25519", "-N", "", "-f", str(directory / name)],
            check=True,
        )
    return directory


def public_key(path: Path) -> str:
    return " ".join(path.with_suffix(".pub").read_text(encoding="ascii").split()[:2])


def sign(content: bytes, key: Path, tmp_path: Path, namespace: str) -> bytes:
    target = tmp_path / "SHA256SUMS"
    target.write_bytes(content)
    (tmp_path / "SHA256SUMS.sig").unlink(missing_ok=True)
    subprocess.run(
        [find_ssh_keygen(), "-q", "-Y", "sign", "-f", str(key), "-n", namespace, str(target)],
        check=True,
        capture_output=True,
    )
    return (tmp_path / "SHA256SUMS.sig").read_bytes()


def sums(**files: bytes) -> bytes:
    return "".join(
        f"{hashlib.sha256(content).hexdigest()}  {name}\n" for name, content in files.items()
    ).encode()


@pytest.fixture
def publish(monkeypatch: pytest.MonkeyPatch, keys: Path):
    """Un faux GitHub : comme le vrai, il annonce l'empreinte de ce qu'il héberge."""

    monkeypatch.setattr(github, "RELEASE_KEYS", (public_key(keys / "ohana"),))

    def publish(files: dict[str, bytes], tag: str = TAG) -> None:
        documents = {f"https://example.test/{name}": body for name, body in files.items()}
        payload = {
            "tag_name": tag,
            "assets": [
                {
                    "name": name,
                    "browser_download_url": f"https://example.test/{name}",
                    "digest": f"sha256:{hashlib.sha256(body).hexdigest()}",
                    "size": len(body),
                }
                for name, body in files.items()
            ],
        }
        api = json.dumps(payload).encode()

        def read(url: str, *, accept: str, timeout: float) -> bytes:
            return documents.get(url, api)

        monkeypatch.setattr(github, "_read_response", read)

    return publish


def test_a_signed_release_is_installed(publish, keys: Path, tmp_path: Path) -> None:
    content = sums(**{WHEEL: GOOD})
    signature = sign(content, keys / "ohana", tmp_path, signature_namespace(REPOSITORY, TAG))
    publish({WHEEL: GOOD, "SHA256SUMS": content, "SHA256SUMS.sig": signature})

    for release in (discover_latest_release(REPOSITORY), get_release_by_tag(REPOSITORY, TAG)):
        target = download_release_asset(find_release_asset(release, WHEEL), tmp_path / WHEEL)
        assert target.read_bytes() == GOOD


def test_an_unsigned_release_is_refused(publish) -> None:
    publish({WHEEL: GOOD, "SHA256SUMS": sums(**{WHEEL: GOOD})})

    with pytest.raises(DownloadError, match="n'est pas signée"):
        discover_latest_release(REPOSITORY)


def test_a_replaced_file_is_refused_although_github_digest_matches(
    publish, keys: Path, tmp_path: Path
) -> None:
    content = sums(**{WHEEL: GOOD})
    signature = sign(content, keys / "ohana", tmp_path, signature_namespace(REPOSITORY, TAG))
    publish({WHEEL: BAD, "SHA256SUMS": content, "SHA256SUMS.sig": signature})

    asset = find_release_asset(discover_latest_release(REPOSITORY), WHEEL)
    with pytest.raises(DownloadError, match="Échec de la vérification SHA-256"):
        download_release_asset(asset, tmp_path / "refused.whl")
    assert not (tmp_path / "refused.whl").exists()


def test_replaced_sums_are_refused(publish, keys: Path, tmp_path: Path) -> None:
    signature = sign(
        sums(**{WHEEL: GOOD}), keys / "ohana", tmp_path, signature_namespace(REPOSITORY, TAG)
    )
    publish({WHEEL: BAD, "SHA256SUMS": sums(**{WHEEL: BAD}), "SHA256SUMS.sig": signature})

    with pytest.raises(DownloadError, match="est refusée"):
        discover_latest_release(REPOSITORY)


@pytest.mark.parametrize(
    ("key", "namespace"),
    [
        ("autre", signature_namespace(REPOSITORY, TAG)),
        ("ohana", signature_namespace(REPOSITORY, "v1.63.0")),
        ("ohana", signature_namespace("cedric-HAOS/Ohana-Vision", TAG)),
    ],
    ids=["clé inconnue", "autre version", "autre dépôt"],
)
def test_a_signature_made_for_something_else_is_refused(
    publish, keys: Path, tmp_path: Path, key: str, namespace: str
) -> None:
    content = sums(**{WHEEL: GOOD})
    signature = sign(content, keys / key, tmp_path, namespace)
    publish({WHEEL: GOOD, "SHA256SUMS": content, "SHA256SUMS.sig": signature})

    with pytest.raises(DownloadError, match="est refusée"):
        get_release_by_tag(REPOSITORY, TAG)


def test_a_file_missing_from_the_signed_list_is_ignored(
    publish, keys: Path, tmp_path: Path
) -> None:
    content = sums(**{WHEEL: GOOD})
    signature = sign(content, keys / "ohana", tmp_path, signature_namespace(REPOSITORY, TAG))
    publish({WHEEL: GOOD, "ajout.yaml": BAD, "SHA256SUMS": content, "SHA256SUMS.sig": signature})

    with pytest.raises(DownloadError, match=r"exactement un asset nommé ajout\.yaml"):
        find_release_asset(discover_latest_release(REPOSITORY), "ajout.yaml")


def test_without_a_known_key_everything_is_refused(
    publish, keys: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = sums(**{WHEEL: GOOD})
    signature = sign(content, keys / "ohana", tmp_path, signature_namespace(REPOSITORY, TAG))
    publish({WHEEL: GOOD, "SHA256SUMS": content, "SHA256SUMS.sig": signature})
    monkeypatch.setattr(github, "RELEASE_KEYS", ())

    with pytest.raises(DownloadError, match="Aucune clé"):
        discover_latest_release(REPOSITORY)


def test_embedded_keys_are_public_ed25519_keys() -> None:
    for key in release_keys.RELEASE_KEYS:
        assert key.startswith("ssh-ed25519 AAAA") and len(key.split()) == 2
