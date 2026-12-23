"""
Firmware-image store: write an uploaded OTA ``.bin`` into a folder on the
server's disk and return the address gateways download it from.

The folder (``FIRMWARE_IMAGE_DIR``) is the ``firmware_images`` volume. The
``fw-nginx`` container serves it at ``FIRMWARE_PUBLIC_BASE_URL``, by default
``https://fw.amphive.app:8443``. The port matters: the gateway's TLS code fails
on large TLS records and only that server keeps them small (docs/FIRMWARE.md
section 7). The images are public on purpose: the device checks the image's
ECDSA signature itself.

Synchronous on purpose: the admin router offloads ``upload_firmware_image``
with ``asyncio.to_thread``.
"""
import contextlib
import os
import re
import tempfile

DEFAULT_IMAGE_DIR = "data/firmware-images"
DEFAULT_PUBLIC_BASE_URL = "https://fw.amphive.app:8443"

# The one file-name shape that is ever written here or served by
# routers/firmware_images.py (amphive-gateway-<version>.bin). No slashes, so a
# matching name cannot leave the folder.
FIRMWARE_FILENAME_RE = re.compile(r"amphive-gateway-[0-9A-Za-z._-]+\.bin")


class FirmwarePublishError(RuntimeError):
    """Storing a firmware image failed (refused name or disk error). The upload
    endpoint maps this to a 500."""


def firmware_image_dir() -> str:
    return os.getenv("FIRMWARE_IMAGE_DIR") or DEFAULT_IMAGE_DIR


def firmware_public_url(filename: str) -> str:
    """The address a gateway downloads ``filename`` from."""
    base = os.getenv("FIRMWARE_PUBLIC_BASE_URL") or DEFAULT_PUBLIC_BASE_URL
    return f"{base.rstrip('/')}/{filename}"


def write_atomically(path: str, data: bytes, mode: int) -> None:
    """Write ``data`` to a temporary file beside ``path`` and rename it into
    place, so a reader never sees half a file. ``mode`` is set before the rename
    because temporary files start as 0600. Raises ``OSError``."""
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def upload_firmware_image(filename: str, data: bytes) -> str:
    """Store ``data`` as ``filename`` in the image folder, replacing any file of
    that name, and return its public URL.

    Synchronous and blocking: call it OFF the event loop (``asyncio.to_thread``).
    Raises ``FirmwarePublishError`` for a name that is not a firmware image name
    or for any disk error.
    """
    if not FIRMWARE_FILENAME_RE.fullmatch(filename):
        raise FirmwarePublishError(f"Refusing firmware file name {filename!r}.")
    folder = firmware_image_dir()
    try:
        # 0644: nginx in another container has to read it.
        write_atomically(os.path.join(folder, filename), data, 0o644)
    except OSError as exc:
        raise FirmwarePublishError(f"Could not write {filename} to {folder}: {exc}") from exc
    return firmware_public_url(filename)
