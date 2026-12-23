"""
Plug-photo storage: driver-submitted charger photos as files in a PRIVATE folder
on the server's disk (``PLUG_PHOTO_DIR``, the ``plug_photos`` volume).

No web server serves this folder: a pending photo must not be reachable before a
CPO approves it, so the only way out is the backend's image route (GET
/api/plugs/{id}/photos/{pid}/image in routers/plugs.py), which checks the
moderation status on every read. Files are 0600 and are never kept under the
firmware folder, which is public.

Synchronous on purpose: routers offload these functions with
``asyncio.to_thread``.
"""
import logging
import os
from typing import Optional

from backend.services.firmware_publish import firmware_image_dir, write_atomically

logger = logging.getLogger("amphive.photo_publish")

DEFAULT_PHOTO_DIR = "data/plug-photos"

_warned_not_a_volume = False


class PhotoPublishError(RuntimeError):
    """Reading, writing or deleting a stored plug photo failed (refused name or
    disk error). The router maps this to a 500."""


def _root() -> str:
    return os.path.realpath(os.getenv("PLUG_PHOTO_DIR") or DEFAULT_PHOTO_DIR)


def _path(filename: str) -> str:
    """Full path of ``filename`` inside the photo folder. Raises for a name that
    resolves outside it, and for a photo folder inside the public firmware one."""
    root = _root()
    public = os.path.realpath(firmware_image_dir())
    if root == public or root.startswith(public + os.sep):
        raise PhotoPublishError(
            f"PLUG_PHOTO_DIR ({root}) is inside the public firmware folder ({public})."
        )
    path = os.path.realpath(os.path.join(root, filename))
    if not path.startswith(root + os.sep):
        raise PhotoPublishError(f"Refusing photo name {filename!r}.")
    return path


def _warn_if_not_on_a_volume() -> None:
    """Say once per process that nothing is mounted at or above the photo
    folder, so its files would not outlive the container."""
    global _warned_not_a_volume
    if _warned_not_a_volume:
        return
    path = root = _root()
    while path != os.path.dirname(path):  # stop before "/", always a mount
        if os.path.ismount(path):
            return
        path = os.path.dirname(path)
    _warned_not_a_volume = True
    logger.warning(
        "Plug photo folder %s is not a mounted volume: photos in it are lost at "
        "the next deploy.",
        root,
    )


def upload_object(filename: str, data: bytes, content_type: str) -> str:
    """Store ``data`` as ``filename`` ("plug-12/<hex>.jpg") and return
    ``local:<filename>`` for the row's ``url`` column: deliberately not a web
    address, and never sent to clients. ``content_type`` is not stored, the
    image route derives it from the extension. Raises ``PhotoPublishError``."""
    path = _path(filename)
    _warn_if_not_on_a_volume()
    try:
        write_atomically(path, data, private=True)
    except OSError as exc:
        raise PhotoPublishError(f"Could not write photo {filename}: {exc}") from exc
    return f"local:{filename}"


def download_object(filename: str) -> Optional[bytes]:
    """The stored bytes of ``filename``, or None if there is no such file.
    Raises ``PhotoPublishError`` on any other failure."""
    try:
        with open(_path(filename), "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise PhotoPublishError(f"Could not read photo {filename}: {exc}") from exc


def delete_object(filename: str) -> None:
    """Delete ``filename``. A missing file is success (already gone). Raises
    ``PhotoPublishError`` on any other failure."""
    try:
        os.remove(_path(filename))
    except FileNotFoundError:
        return
    except OSError as exc:
        raise PhotoPublishError(f"Could not delete photo {filename}: {exc}") from exc
