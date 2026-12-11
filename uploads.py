"""Photo storage. Every photo is checked and shrunk with Pillow first (safe, and saves space), then stored
either on this PC (static/uploads) or on Cloudinary (free online storage), depending on STORAGE_BACKEND.

The database keeps a short "key" for each photo:  'abc123.jpg' (local file)  or  'cld:ghariq/abc123' (Cloudinary).
Both kinds can exist together, so you can switch to the cloud without losing old photos."""
import base64
import io
import logging
import os
import shutil
import uuid
from concurrent.futures import ThreadPoolExecutor

from flask import current_app, url_for
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 40_000_000          # refuse "decompression bomb" images
ALLOWED_EXT = {"jpg", "jpeg", "png", "webp"}
CLOUD_PREFIX = "cld:"
AZURE_PREFIX = "az:"
VARIANTS = {                                 # Cloudinary resizes on the fly: small pictures load fast
    "thumb": "c_fill,w_160,h_120,q_auto,f_auto",
    "card": "c_fill,w_640,h_480,q_auto,f_auto",
    "full": "c_limit,w_1400,q_auto,f_auto",
    "original": None,
}
log = logging.getLogger("ghariq.uploads")


class UploadError(Exception):
    """Message is safe to show to the user."""


# --------------------------------------------------------------------- where is a photo?
def is_cloud(key):
    return bool(key) and key.startswith(CLOUD_PREFIX)


def backend_is_cloud():
    return current_app.config.get("STORAGE_BACKEND") == "cloudinary"


def is_azure(key):
    return bool(key) and key.startswith(AZURE_PREFIX)


def backend_is_azure():
    return current_app.config.get("STORAGE_BACKEND") == "azure"


def image_url(key, variant="full"):
    """Address of a photo for templates, whichever storage it lives in."""
    if is_azure(key):                                 # photos are already shrunk to 1600 px, so every size is the same file
        return f"{_azure_base()}/{key[len(AZURE_PREFIX):]}"
    if is_cloud(key):
        name = current_app.config.get("CLOUDINARY_CLOUD_NAME", "")
        transform = VARIANTS.get(variant)
        prefix = f"{transform}/" if transform else ""
        return f"https://res.cloudinary.com/{name}/image/upload/{prefix}{key[len(CLOUD_PREFIX):]}"
    return url_for("static", filename="uploads/" + key)


def _cloud():
    """The configured Cloudinary library (credentials come from .env, never from templates)."""
    import cloudinary
    import cloudinary.uploader  # noqa: F401
    cfg = current_app.config
    extra = {}
    proxy = os.getenv("HTTPS_PROXY") or os.getenv("https_proxy")   # hosts like PythonAnywhere (free) only allow web access through a proxy
    if proxy:
        extra["api_proxy"] = proxy
    cloudinary.config(cloud_name=cfg["CLOUDINARY_CLOUD_NAME"], api_key=cfg["CLOUDINARY_API_KEY"],
                      api_secret=cfg["CLOUDINARY_API_SECRET"], secure=True, **extra)
    if proxy and not getattr(cloudinary.uploader, "_ghariq_proxy", False):
        # the uploader builds its connection when first imported, before the proxy was set: rebuild it once
        from cloudinary import utils
        cloudinary.uploader._http = utils.get_http_connector(cloudinary.config(), cloudinary.CERT_KWARGS)
        cloudinary.uploader._ghariq_proxy = True
    return cloudinary


def _azure_parts():
    """Pieces of the Azure connection string (AccountName=...;EndpointSuffix=...)."""
    parts = {}
    for chunk in current_app.config.get("AZURE_STORAGE_CONNECTION_STRING", "").split(";"):
        if "=" in chunk:
            k, v = chunk.split("=", 1)
            parts[k.strip()] = v.strip()
    return parts


def _azure_base():
    """Public web address of the photo container, e.g. https://myaccount.blob.core.windows.net/ghariq-images"""
    cfg = current_app.config
    custom = cfg.get("AZURE_STORAGE_PUBLIC_URL", "")
    if custom:
        return custom
    parts = _azure_parts()
    account = parts.get("AccountName", "")
    suffix = parts.get("EndpointSuffix", "core.windows.net")
    scheme = parts.get("DefaultEndpointsProtocol", "https")
    return f"{scheme}://{account}.blob.{suffix}/{cfg['AZURE_STORAGE_CONTAINER']}"


def _azure():
    """The photo container (credentials come from .env, never from templates)."""
    from azure.storage.blob import BlobServiceClient
    cfg = current_app.config
    service = BlobServiceClient.from_connection_string(cfg["AZURE_STORAGE_CONNECTION_STRING"])
    return service.get_container_client(cfg["AZURE_STORAGE_CONTAINER"])


def _upload_azure(container, jpeg, name=None):
    """Send one JPEG to Azure Blob Storage. Returns its key ('az:<name>')."""
    from azure.storage.blob import ContentSettings
    name = name or uuid.uuid4().hex + ".jpg"
    try:
        container.upload_blob(name, jpeg, overwrite=False, timeout=60,
                              content_settings=ContentSettings(content_type="image/jpeg",
                                                               cache_control="public, max-age=31536000"))
        return AZURE_PREFIX + name
    except Exception as exc:                      # network down, wrong key, container missing... details go to the log only
        log.error("Azure upload failed: %s", exc)
        raise UploadError("The photos could not be uploaded to online storage. Please try again in a moment.")


# --------------------------------------------------------------------- checking a photo
def _prepare(data, name):
    """Validate an image and return clean JPEG bytes (max 1600 px). Raises UploadError."""
    name = (name or "photo")[:40]
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ALLOWED_EXT:
        raise UploadError(f"'{name}' is not a JPG, PNG or WebP image.")
    if len(data) > current_app.config["MAX_IMAGE_MB"] * 1024 * 1024:
        raise UploadError(f"'{name}' is larger than {current_app.config['MAX_IMAGE_MB']} MB.")
    try:
        img = Image.open(io.BytesIO(data))
        img.load()                                # fully decode: proves it is a real image
        img = ImageOps.exif_transpose(img).convert("RGB")
    except Exception:
        raise UploadError(f"'{name}' is not a valid image.")
    img.thumbnail((1600, 1600))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85, optimize=True)
    return out.getvalue()


# --------------------------------------------------------------------- storing a photo
def _write_local(jpeg):
    filename = uuid.uuid4().hex + ".jpg"
    with open(os.path.join(current_app.config["UPLOAD_FOLDER"], filename), "wb") as fh:
        fh.write(jpeg)
    return filename


def _upload_cloud(cloud, source, public_id=None):
    """Send one image (JPEG bytes, or the address of an existing image) to Cloudinary. Returns its key."""
    folder = current_app.config.get("CLOUDINARY_FOLDER", "ghariq") if public_id is None else None
    public_id = public_id or f"{folder}/{uuid.uuid4().hex}"
    file = source if isinstance(source, str) else "data:image/jpeg;base64," + base64.b64encode(source).decode()
    try:
        result = cloud.uploader.upload(file, public_id=public_id, resource_type="image", overwrite=False,
                                       unique_filename=False, use_filename=False, timeout=60)
        return CLOUD_PREFIX + result["public_id"]
    except Exception as exc:                      # network down, wrong keys, quota... details go to the log only
        log.error("Cloud upload failed: %s", exc)
        raise UploadError("The photos could not be uploaded to online storage. Please try again in a moment.")


def _store_all(jpegs):
    """Store many images, all or nothing. Cloud uploads run in parallel so big imports stay quick."""
    if backend_is_azure():
        container = _azure()
        keys, failed = [], False
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [pool.submit(_upload_azure, container, j) for j in jpegs]
        for future in futures:
            try:
                keys.append(future.result())
            except Exception:
                failed = True
        if failed:
            delete_images(keys)                   # remove the ones that did arrive
            raise UploadError("The photos could not be uploaded to online storage. Please try again in a moment.")
        return keys
    if not backend_is_cloud():
        saved = []
        try:
            for jpeg in jpegs:
                saved.append(_write_local(jpeg))
        except OSError:
            delete_images(saved)
            raise UploadError("The photos could not be saved on the server. Please try again.")
        return saved
    cloud, app = _cloud(), current_app._get_current_object()
    folder = app.config.get("CLOUDINARY_FOLDER", "ghariq")

    def work(jpeg):
        with app.app_context():
            return _upload_cloud(cloud, jpeg, f"{folder}/{uuid.uuid4().hex}")

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(work, j) for j in jpegs]
    keys, failed = [], False
    for future in futures:
        try:
            keys.append(future.result())
        except Exception:
            failed = True
    if failed:
        delete_images(keys)                       # remove the ones that did arrive
        raise UploadError("The photos could not be uploaded to online storage. Please try again in a moment.")
    return keys


# --------------------------------------------------------------------- what the app calls
def save_images(files):
    """Form uploads (FileStorage objects) -> list of keys. All or nothing."""
    jpegs = []
    for f in files:
        f.stream.seek(0)
        jpegs.append(_prepare(f.stream.read(), f.filename))     # bad files fail before anything is stored
    return _store_all(jpegs)


def save_many(items):
    """Bulk import: [(bytes, filename)] -> [(key or None, error message or None)]. Bad images are reported
    one by one; a storage failure raises UploadError and nothing stays stored."""
    prepared, results = [], [None] * len(items)
    for pos, (data, name) in enumerate(items):
        try:
            prepared.append((pos, _prepare(data, name)))
        except UploadError as exc:
            results[pos] = (None, str(exc))
    keys = _store_all([jpeg for _pos, jpeg in prepared])
    for (pos, _jpeg), key in zip(prepared, keys):
        results[pos] = (key, None)
    return results


def save_image_bytes(data, filename):
    return _store_all([_prepare(data, filename)])[0]


def copy_images(keys):
    """Give a published ad its own copies, so deleting one never breaks the other."""
    copies = []
    try:
        for key in keys:
            if is_azure(key):
                container = _azure()
                try:
                    data = container.download_blob(key[len(AZURE_PREFIX):]).readall()
                except Exception as exc:
                    log.error("Azure photo copy failed: %s", exc)
                    raise UploadError("Could not read a photo from online storage.")
                copies.append(_upload_azure(container, data))
            elif is_cloud(key):
                folder = current_app.config.get("CLOUDINARY_FOLDER", "ghariq")
                copies.append(_upload_cloud(_cloud(), image_url(key, "original"), f"{folder}/{uuid.uuid4().hex}"))
            else:
                folder = current_app.config["UPLOAD_FOLDER"]
                new_name = uuid.uuid4().hex + ".jpg"
                shutil.copyfile(os.path.join(folder, key), os.path.join(folder, new_name))
                copies.append(new_name)
    except (OSError, UploadError):
        delete_images(copies)
        raise UploadError("Could not copy a photo. Please upload the photos again.")
    return copies


def delete_images(keys):
    """Remove photos from wherever they are stored. Never raises: a failed delete must not break a page."""
    cloud = container = None
    for key in keys:
        if is_azure(key):
            try:
                container = container or _azure()
                container.delete_blob(key[len(AZURE_PREFIX):])
            except Exception as exc:
                log.error("Could not delete Azure photo %s: %s", key, exc)
        elif is_cloud(key):
            try:
                cloud = cloud or _cloud()
                cloud.uploader.destroy(key[len(CLOUD_PREFIX):], invalidate=True)
            except Exception as exc:
                log.error("Could not delete cloud photo %s: %s", key, exc)
        else:
            try:
                os.remove(os.path.join(current_app.config["UPLOAD_FOLDER"], key))
            except FileNotFoundError:
                pass
