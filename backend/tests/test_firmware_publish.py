"""
Unit tests for services/firmware_publish: the folder on disk that the admin
firmware-upload endpoint writes and fw-nginx serves. Real temporary folders,
no mocks of the filesystem unless a failure has to be forced.
"""
import os
import stat

import pytest

from backend.services import firmware_publish
from backend.services.firmware_publish import (
    FirmwarePublishError,
    firmware_public_url,
    upload_firmware_image,
)

_NAME = "amphive-gateway-2.4.0-direct.bin"


@pytest.fixture
def store(monkeypatch, tmp_path):
    folder = tmp_path / "firmware-images"  # not created yet, the upload does it
    monkeypatch.setenv("FIRMWARE_IMAGE_DIR", str(folder))
    monkeypatch.delenv("FIRMWARE_PUBLIC_BASE_URL", raising=False)
    return folder


def test_upload_writes_the_file_and_returns_the_port_8443_url(store):
    out = upload_firmware_image(_NAME, b"\xe9payload")

    assert out == f"https://fw.amphive.app:8443/{_NAME}"
    assert (store / _NAME).read_bytes() == b"\xe9payload"
    assert os.listdir(store) == [_NAME]  # no temporary file left behind


@pytest.mark.skipif(os.name == "nt", reason="Windows has no POSIX file modes")
def test_uploaded_file_is_readable_by_the_web_server(store):
    upload_firmware_image(_NAME, b"x")

    assert stat.S_IMODE((store / _NAME).stat().st_mode) == 0o644


@pytest.mark.parametrize("base", ["https://fw.example.test:9000", "https://fw.example.test:9000/"])
def test_public_base_url_override(monkeypatch, base):
    monkeypatch.setenv("FIRMWARE_PUBLIC_BASE_URL", base)

    assert firmware_public_url(_NAME) == f"https://fw.example.test:9000/{_NAME}"


def test_upload_overwrites_an_existing_file(store):
    upload_firmware_image(_NAME, b"first, and longer")
    upload_firmware_image(_NAME, b"second")

    assert (store / _NAME).read_bytes() == b"second"
    assert os.listdir(store) == [_NAME]


@pytest.mark.parametrize("name", [
    "amphive-gateway-" + "1" * 65 + ".bin",  # longer than any version
    "passwd",
    "evil.bin",
    "amphive-gateway-2.4.0.txt",
    "../amphive-gateway-2.4.0.bin",
    "amphive-gateway-/../../x.bin",
])
def test_upload_refuses_other_names(store, tmp_path, name):
    with pytest.raises(FirmwarePublishError, match="Refusing"):
        upload_firmware_image(name, b"x")

    assert list(tmp_path.rglob("*")) == []


def test_upload_into_an_unusable_folder_raises(monkeypatch, tmp_path):
    not_a_folder = tmp_path / "taken"
    not_a_folder.write_bytes(b"")
    monkeypatch.setenv("FIRMWARE_IMAGE_DIR", str(not_a_folder))

    with pytest.raises(FirmwarePublishError, match="Could not write"):
        upload_firmware_image(_NAME, b"x")


def test_failed_write_keeps_the_old_file_and_no_temporary_one(store, monkeypatch):
    upload_firmware_image(_NAME, b"good")

    def _boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(firmware_publish.os, "replace", _boom)
    with pytest.raises(FirmwarePublishError, match="disk full"):
        upload_firmware_image(_NAME, b"half")

    assert (store / _NAME).read_bytes() == b"good"
    assert os.listdir(store) == [_NAME]
