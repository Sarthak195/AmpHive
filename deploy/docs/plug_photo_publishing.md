# Plug-photo storage: driver-submitted charger photos on the server's disk

*Runbook for the "photos & reviews for public plugs" feature. Code:
[`backend/services/photo_publish.py`](../../backend/services/photo_publish.py)
(upload, download, delete) and `backend/routers/plugs.py`
(`POST /api/plugs/{id}/photos`, `GET /api/plugs/{id}/photos/{photo_id}/image`).*

Photos are files in the `plug_photos` volume, mounted in the backend at
`/app/data/plug-photos` (`PLUG_PHOTO_DIR`). The folder is **private**: no web
server may serve it, and it must never be put under the firmware folder, which
is public. A pending photo must not be reachable before a CPO approves it, so
the only way out is the backend's image route. Files are mode 0600. Every photo
URL in the API (`url`, `thumbnail_url`) is the relative
`/api/plugs/{id}/photos/{photo_id}/image` route.

Photos are **held for approval**: an upload lands `pending` until a CPO/admin
approves it (CPO console, **Plug photos**, or
`POST /api/cpo/plug-photos/{id}/approve`). The image route enforces it:

| Status | Who gets the bytes | Cache-Control |
| --- | --- | --- |
| `approved` | anyone | `public, max-age=86400` |
| `pending`, `rejected` | a CPO of the plug's tenant, or an admin | `private, no-store` |

Everyone else gets a 404. Rejecting a photo (allowed for pending and approved
photos, and repeatable to retry a failed delete) deletes the stored file.

## Set up (once, after the volume's first start)

A new named volume starts out owned by root and the backend runs as uid 10001.
On the server:

```bash
sudo chown 10001:10001 "$(sudo docker volume inspect -f '{{.Mountpoint}}' amphive-relay_plug_photos)"
cd ~/amphive-relay
sudo docker compose -f docker-compose.relay.yml exec backend \
    sh -c 'touch /app/data/plug-photos/.probe && rm /app/data/plug-photos/.probe && echo writable'
```

Until then an upload answers **500 "Could not save the photo"**, with the reason
in the backend log.

If the backend logs `Plug photo folder ... is not a mounted volume`, the compose
file does not mount `plug_photos`. Photos saved like that are lost at the next
deploy, so fix the mount first.

No photos existed when the site moved to Oracle Cloud, so there is nothing to
carry over. The nightly backup packs the folder when it has photos
([db_backup_restore.md](db_backup_restore.md)).

## Notes

- **No multipart, no new dependency.** The upload endpoint reads the raw
  request body (same convention as the admin firmware upload); the frontend
  sends the file via `api.upload` as `application/octet-stream`. The backend
  sniffs the leading magic bytes and accepts only JPEG/PNG/WebP (up to 8 MiB),
  rejecting anything else with a 400 before anything is written.
- **Upload size.** nginx allows 9m on `/api/plugs/<id>/photos` (a location
  nested in the `/api/` block of `frontend/nginx.conf`) and
  `backend/main.py` allows 8 MiB on that POST path; every other route keeps the
  1 MiB cap. The deploy must ship the new `nginx.conf`, not only the built
  frontend assets.
- **File layout:** `plug-<plug_id>/<uuid>.<ext>` inside the folder. That name is
  stored on the `plug_photos` row (`object_name`) so a reject can delete the
  file; the row's `url` holds `local:<object_name>`, which is not a web address
  and is never sent to clients. The image route derives the content type from the
  extension, which was chosen from the sniffed type at upload.
- **Privacy:** only publicly-visible plugs (ungrouped or public-group) list
  photos to anonymous callers, mirroring the public map's plug filter. The image
  route itself serves any APPROVED photo by id (an `<img>` cannot send the
  Bearer token), so an approved photo of a private-group plug is fetchable by
  anyone who has its URL.
- **Takedown lag:** an approved image may stay in a browser cache for up to a
  day after a CPO rejects it (`max-age=86400`); the file itself is deleted at
  once.
