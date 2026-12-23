"""
Tests for driver-submitted plug photos held for approval
(backend/routers/plugs.py: upload_plug_photo / list_plug_photos and the
_sniff_image helper; CPO moderation in routers/cpo/_plug_photos.py).

DB-free: db.execute is mocked and the verified-charger gate is patched. Covers
the image sniff (accept/reject), the size guard, the verified-charger gate, the
pending-on-upload result, the anonymous visibility rule, and the photo folder
(services/photo_publish) on real temporary folders.
"""
import logging
import os
import stat
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from backend.database.models import PlugStatus
from backend.services import photo_publish
from backend.services.photo_publish import (
    PhotoPublishError,
    delete_object,
    download_object,
    upload_object,
)

_JPEG = b"\xff\xd8\xff\xe0somejpegbytes"


@pytest.fixture(autouse=True)
def photo_dir(monkeypatch, tmp_path):
    folder = tmp_path / "plug-photos"  # not created yet, the upload does it
    monkeypatch.setenv("PLUG_PHOTO_DIR", str(folder))
    monkeypatch.setenv("FIRMWARE_IMAGE_DIR", str(tmp_path / "firmware-images"))
    return folder


def _plug(id=1, group_id=None, gateway_id="gw-1"):
    p = MagicMock(id=id, group_id=group_id, gateway_id=gateway_id,
                  status=PlugStatus.AVAILABLE)
    p.name = "Test Plug"
    return p


def _user(id=7):
    return MagicMock(id=id, full_name="Ada", email="ada@example.com")


class _Req:
    """Minimal stand-in for fastapi Request.body()."""
    def __init__(self, body):
        self._body = body

    async def body(self):
        return self._body


# --- _sniff_image ---

def test_sniff_accepts_jpeg_png_webp():
    from backend.routers.plugs import _sniff_image
    assert _sniff_image(b"\xff\xd8\xff\xe0rest")[0] == "image/jpeg"
    assert _sniff_image(b"\x89PNG\r\n\x1a\nrest")[0] == "image/png"
    assert _sniff_image(b"RIFF\x00\x00\x00\x00WEBPVP8 ")[0] == "image/webp"


def test_sniff_rejects_non_image():
    from backend.routers.plugs import _sniff_image
    assert _sniff_image(b"not an image at all") is None
    assert _sniff_image(b"%PDF-1.7") is None


# --- upload gate + validation ---

@pytest.mark.asyncio
async def test_upload_rejected_without_completed_charge():
    from backend.routers.plugs import upload_plug_photo

    db = AsyncMock()
    db.execute = AsyncMock(return_value=MagicMock(
        scalar_one_or_none=MagicMock(return_value=_plug())))

    with patch("backend.routers.plugs.ensure_plug_group_access",
               AsyncMock(return_value=("Grp", False))), \
         patch("backend.routers.plugs._has_completed_charge",
               AsyncMock(return_value=False)):
        with pytest.raises(HTTPException) as exc:
            await upload_plug_photo(
                plug_id=1, request=_Req(b"\xff\xd8\xffdata"), user=_user(), db=db)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_upload_rejects_non_image():
    from backend.routers.plugs import upload_plug_photo

    plug = _plug()
    gateway = MagicMock(id="gw-1", tenant_id=42)
    db = AsyncMock()
    db.execute = AsyncMock(side_effect=[
        MagicMock(scalar_one_or_none=MagicMock(return_value=plug)),
        MagicMock(scalar_one_or_none=MagicMock(return_value=gateway)),
    ])

    with patch("backend.routers.plugs.ensure_plug_group_access",
               AsyncMock(return_value=("Grp", False))), \
         patch("backend.routers.plugs._has_completed_charge",
               AsyncMock(return_value=True)):
        with pytest.raises(HTTPException) as exc:
            await upload_plug_photo(
                plug_id=1, request=_Req(b"this is not an image"), user=_user(), db=db)
    assert exc.value.status_code == 400


def _upload_db():
    gateway = MagicMock(id="gw-1", tenant_id=42)
    db = AsyncMock()
    db.execute = AsyncMock(side_effect=[
        MagicMock(scalar_one_or_none=MagicMock(return_value=_plug())),
        MagicMock(scalar_one_or_none=MagicMock(return_value=gateway)),
    ])
    db.add = MagicMock()
    db.commit = AsyncMock()

    async def _refresh(obj):
        obj.id = 55
    db.refresh = AsyncMock(side_effect=_refresh)
    return db


async def _upload(db):
    from backend.routers.plugs import upload_plug_photo

    with patch("backend.routers.plugs.ensure_plug_group_access",
               AsyncMock(return_value=("Grp", False))), \
         patch("backend.routers.plugs._has_completed_charge",
               AsyncMock(return_value=True)):
        return await upload_plug_photo(
            plug_id=1, request=_Req(_JPEG), user=_user(), db=db)


@pytest.mark.asyncio
async def test_upload_stores_pending_and_returns_is_mine(photo_dir):
    db = _upload_db()

    out = await _upload(db)

    assert out.status == "pending"
    assert out.is_mine is True
    # Clients only ever get the backend image route, never the stored url.
    assert out.url == "/api/plugs/1/photos/55/image"
    row = db.add.call_args.args[0]
    assert row.object_name.startswith("plug-1/") and row.object_name.endswith(".jpg")
    assert row.url == f"local:{row.object_name}"
    assert (photo_dir / row.object_name).read_bytes() == _JPEG


@pytest.mark.asyncio
async def test_upload_unwritable_folder_is_500_without_paths(monkeypatch, tmp_path, caplog):
    not_a_folder = tmp_path / "taken"
    not_a_folder.write_bytes(b"")
    monkeypatch.setenv("PLUG_PHOTO_DIR", str(not_a_folder))
    db = _upload_db()

    with pytest.raises(HTTPException) as exc:
        await _upload(db)

    assert exc.value.status_code == 500
    assert exc.value.detail == "Could not save the photo. Please try again later."
    assert "Could not write photo" in caplog.text  # the reason goes to the log
    db.add.assert_not_called()


# --- image route: private folder, status-gated bytes (C17) ---

def _photo(status, tenant_id=42):
    from backend.database.models import PlugPhotoStatus
    return MagicMock(id=5, plug_id=1, tenant_id=tenant_id,
                     status=PlugPhotoStatus(status), object_name="plug-1/abc.jpg")


def _photo_db(photo):
    db = AsyncMock()
    db.execute = AsyncMock(return_value=MagicMock(
        scalar_one_or_none=MagicMock(return_value=photo)))
    return db


def _role_user(role, tenant_id=42):
    from backend.database.models import UserRole
    return MagicMock(id=3, role=UserRole(role), tenant_id=tenant_id)


@pytest.mark.asyncio
async def test_approved_photo_image_is_public_and_cacheable():
    from backend.routers.plugs import get_plug_photo_image

    with patch("backend.routers.plugs.download_object", return_value=b"\xff\xd8\xffjpg"):
        resp = await get_plug_photo_image(
            plug_id=1, photo_id=5, db=_photo_db(_photo("approved")), user=None)
    assert resp.status_code == 200
    assert resp.body == b"\xff\xd8\xffjpg"
    assert resp.media_type == "image/jpeg"
    assert resp.headers["cache-control"] == "public, max-age=86400"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["pending", "rejected"])
@pytest.mark.parametrize("who", [None, ("driver", 42), ("cpo", 99)])
async def test_unapproved_photo_image_404s_for_non_moderators(status, who):
    from backend.routers.plugs import get_plug_photo_image

    user = _role_user(*who) if who else None
    with patch("backend.routers.plugs.download_object", return_value=b"x") as dl:
        with pytest.raises(HTTPException) as exc:
            await get_plug_photo_image(
                plug_id=1, photo_id=5, db=_photo_db(_photo(status)), user=user)
    assert exc.value.status_code == 404
    dl.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("who", [("cpo", 42), ("admin", None)])
async def test_pending_photo_image_served_privately_to_moderators(who):
    from backend.routers.plugs import get_plug_photo_image

    with patch("backend.routers.plugs.download_object", return_value=b"\x89PNG"):
        resp = await get_plug_photo_image(
            plug_id=1, photo_id=5, db=_photo_db(_photo("pending")), user=_role_user(*who))
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "private, no-store"


@pytest.mark.asyncio
async def test_photo_image_missing_object_is_404():
    from backend.routers.plugs import get_plug_photo_image

    with patch("backend.routers.plugs.download_object", return_value=None):
        with pytest.raises(HTTPException) as exc:
            await get_plug_photo_image(
                plug_id=1, photo_id=5, db=_photo_db(_photo("approved")), user=None)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_stored_pending_photo_stays_hidden_from_drivers():
    from backend.routers.plugs import get_plug_photo_image

    upload_object("plug-1/abc.jpg", _JPEG, "image/jpeg")
    db = _photo_db(_photo("pending"))

    for user in (None, _role_user("driver")):
        with pytest.raises(HTTPException) as exc:
            await get_plug_photo_image(plug_id=1, photo_id=5, db=db, user=user)
        assert exc.value.status_code == 404
    resp = await get_plug_photo_image(
        plug_id=1, photo_id=5, db=db, user=_role_user("cpo"))
    assert resp.body == _JPEG


@pytest.mark.asyncio
async def test_photo_image_unreadable_file_is_500(photo_dir):
    from backend.routers.plugs import get_plug_photo_image

    (photo_dir / "plug-1" / "abc.jpg").mkdir(parents=True)  # a folder, not a file

    with pytest.raises(HTTPException) as exc:
        await get_plug_photo_image(
            plug_id=1, photo_id=5, db=_photo_db(_photo("approved")), user=None)
    assert exc.value.status_code == 500
    assert str(photo_dir) not in exc.value.detail


def test_image_route_cache_header_survives_the_no_store_middleware():
    """Through the real app: the global security_headers_middleware only sets
    Cache-Control when absent, so the approved image keeps its public cache."""
    from fastapi.testclient import TestClient

    import backend.main as main
    from backend.database.db import get_db

    async def _db():
        yield _photo_db(_photo("approved"))

    api = main.app.other_asgi_app  # main.app is the socket.io wrapper
    api.dependency_overrides[get_db] = _db
    try:
        with patch("backend.routers.plugs.download_object", return_value=b"\xff\xd8\xff"):
            resp = TestClient(main.app).get("/api/plugs/1/photos/5/image")
    finally:
        api.dependency_overrides.pop(get_db, None)
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "public, max-age=86400"
    assert resp.headers["content-type"] == "image/jpeg"


# --- anonymous visibility on list ---


@pytest.mark.asyncio
async def test_anon_cannot_list_photos_of_private_plug():
    from backend.routers.plugs import list_plug_photos

    db = AsyncMock()
    db.execute = AsyncMock(return_value=MagicMock(
        scalar_one_or_none=MagicMock(return_value=_plug(group_id=99))))

    with patch("backend.routers.plugs._plug_is_public",
               AsyncMock(return_value=False)):
        with pytest.raises(HTTPException) as exc:
            await list_plug_photos(plug_id=1, db=db, user=None)
    assert exc.value.status_code == 404


# --- CPO moderation: takedown + delete retry (C18) ---

def _cpo_db(photo):
    db = _photo_db(photo)
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    return db


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["pending", "approved", "rejected"])
async def test_reject_works_from_any_status_and_deletes_the_object(status):
    from backend.database.models import PlugPhotoStatus
    from backend.routers.cpo._plug_photos import cpo_reject_plug_photo

    photo = _photo(status)
    photo.created_at = None
    with patch("backend.routers.cpo._plug_photos.delete_object") as rm:
        out = await cpo_reject_plug_photo(
            photo_id=5, user=_role_user("cpo"), db=_cpo_db(photo))
    assert photo.status == PlugPhotoStatus.REJECTED
    assert out.status == "rejected"
    assert out.url == "/api/plugs/1/photos/5/image"
    rm.assert_called_once_with("plug-1/abc.jpg")


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["approved", "rejected"])
async def test_approve_stays_pending_only(status):
    from backend.routers.cpo._plug_photos import cpo_approve_plug_photo

    with pytest.raises(HTTPException) as exc:
        await cpo_approve_plug_photo(
            photo_id=5, user=_role_user("cpo"), db=_cpo_db(_photo(status)))
    assert exc.value.status_code == 409


# --- cpo_viewer sees only approved photos in the moderation list ---

async def _listed_sql(role, status_filter):
    from backend.routers.cpo._plug_photos import cpo_list_plug_photos

    db = AsyncMock()
    db.execute = AsyncMock(return_value=MagicMock(
        scalars=MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))))
    await cpo_list_plug_photos(
        user=_role_user(role), db=db, status_filter=status_filter, limit=10)
    return str(db.execute.call_args.args[0].compile(
        compile_kwargs={"literal_binds": True}))


@pytest.mark.asyncio
async def test_viewer_photo_list_is_forced_to_approved():
    sql = await _listed_sql("cpo_viewer", "")
    assert "plug_photos.status = 'approved'" in sql


@pytest.mark.asyncio
async def test_viewer_pending_filter_cannot_widen_the_list():
    sql = await _listed_sql("cpo_viewer", "pending")
    assert "plug_photos.status = 'approved'" in sql and "'pending'" in sql


@pytest.mark.asyncio
async def test_cpo_photo_list_is_not_forced_to_approved():
    sql = await _listed_sql("cpo", "")
    assert "'approved'" not in sql


# --- the photo folder (services/photo_publish) ---


def test_stored_photo_can_be_read_overwritten_and_deleted(photo_dir):
    assert upload_object("plug-12/ab.jpg", b"one", "image/jpeg") == "local:plug-12/ab.jpg"
    assert download_object("plug-12/ab.jpg") == b"one"
    upload_object("plug-12/ab.jpg", b"two", "image/jpeg")
    assert download_object("plug-12/ab.jpg") == b"two"
    assert os.listdir(photo_dir / "plug-12") == ["ab.jpg"]

    delete_object("plug-12/ab.jpg")

    assert download_object("plug-12/ab.jpg") is None


def test_missing_photo_reads_as_none_and_delete_is_quiet():
    assert download_object("plug-1/nothing.jpg") is None
    delete_object("plug-1/nothing.jpg")


@pytest.mark.skipif(os.name == "nt", reason="Windows has no POSIX file modes")
def test_stored_photo_is_private(photo_dir):
    upload_object("plug-1/ab.jpg", b"x", "image/jpeg")

    assert stat.S_IMODE((photo_dir / "plug-1" / "ab.jpg").stat().st_mode) == 0o600


@pytest.mark.parametrize("name", [
    "", ".", "../outside.jpg", "plug-1/../../outside.jpg", "/outside.jpg",
])
def test_names_outside_the_photo_folder_are_refused(photo_dir, name):
    outside = photo_dir.parent / "outside.jpg"
    outside.write_bytes(b"keep")

    for call in (
        lambda: upload_object(name, b"x", "image/jpeg"),
        lambda: download_object(name),
        lambda: delete_object(name),
    ):
        with pytest.raises(PhotoPublishError, match="Refusing"):
            call()
    assert outside.read_bytes() == b"keep"


@pytest.mark.parametrize("below", ["", "photos"])
def test_photo_folder_under_the_public_firmware_folder_is_refused(monkeypatch, tmp_path, below):
    monkeypatch.setenv("PLUG_PHOTO_DIR", str(tmp_path / "firmware-images" / below))

    with pytest.raises(PhotoPublishError, match="public firmware folder"):
        upload_object("plug-1/ab.jpg", b"x", "image/jpeg")
    assert not (tmp_path / "firmware-images").exists()


def test_warns_once_when_the_folder_is_not_a_volume(monkeypatch, caplog):
    monkeypatch.setattr(photo_publish, "_warned_not_a_volume", False)
    monkeypatch.setattr(photo_publish.os.path, "ismount", lambda path: False)

    with caplog.at_level(logging.WARNING, logger="amphive.photo_publish"):
        upload_object("plug-1/a.jpg", b"x", "image/jpeg")
        upload_object("plug-1/b.jpg", b"x", "image/jpeg")

    assert caplog.text.count("not a mounted volume") == 1


def test_no_warning_when_the_folder_is_a_volume(monkeypatch, photo_dir, caplog):
    monkeypatch.setattr(photo_publish, "_warned_not_a_volume", False)
    mount = os.path.realpath(photo_dir)
    monkeypatch.setattr(photo_publish.os.path, "ismount", lambda path: path == mount)

    with caplog.at_level(logging.WARNING, logger="amphive.photo_publish"):
        upload_object("plug-1/a.jpg", b"x", "image/jpeg")

    assert "not a mounted volume" not in caplog.text
