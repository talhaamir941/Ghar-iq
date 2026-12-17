"""Settings loaded from environment variables (.env file)."""
import os
from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

# Hosts like PythonAnywhere (free plan) only allow web access through a proxy. The Cloudinary library
# ignores the usual proxy variables and opens its connections when first imported, so hand it the proxy now.
_proxy = os.getenv("HTTPS_PROXY") or os.getenv("https_proxy")
if _proxy:
    os.environ.setdefault("CLOUDINARY_API_PROXY", _proxy)


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me")
    # Database: SQLite file on this PC by default. For Azure Database for PostgreSQL (or any other server)
    # set DATABASE_URL in .env, e.g.  postgresql+psycopg2://user:password@host:5432/ghariq?sslmode=require
    _db_url = os.getenv("DATABASE_URL", "").strip()
    if _db_url.startswith("postgres://"):                      # older spelling some tools print
        _db_url = "postgresql://" + _db_url[len("postgres://"):]
    SQLALCHEMY_DATABASE_URI = _db_url or "sqlite:///" + os.path.join(BASE_DIR, "instance", "ghariq.db")
    if _db_url:                                                # servers drop idle connections: reconnect quietly
        SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "pool_recycle": 280}
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # Property ads and photo uploads
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
    MAX_IMAGES_PER_AD = 8
    MAX_IMAGE_MB = 5
    MAX_CONTENT_LENGTH = 45 * 1024 * 1024   # whole request limit
    MARLA_SQFT = 272.25                     # 1 marla in sq ft (set 225 if you prefer); 1 kanal = 20 marla
    # Photo storage: "local" (this PC) or "cloudinary" (free online storage)
    STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "local").strip().lower()
    CLOUDINARY_CLOUD_NAME = os.getenv("CLOUDINARY_CLOUD_NAME", "").strip()
    CLOUDINARY_API_KEY = os.getenv("CLOUDINARY_API_KEY", "").strip()
    CLOUDINARY_API_SECRET = os.getenv("CLOUDINARY_API_SECRET", "").strip()
    CLOUDINARY_FOLDER = os.getenv("CLOUDINARY_FOLDER", "ghariq").strip() or "ghariq"
    # Azure Blob Storage (STORAGE_BACKEND=azure). The container must allow public read access for blobs.
    AZURE_STORAGE_CONNECTION_STRING = os.getenv("AZURE_STORAGE_CONNECTION_STRING", "").strip()
    AZURE_STORAGE_CONTAINER = os.getenv("AZURE_STORAGE_CONTAINER", "ghariq-images").strip() or "ghariq-images"
    AZURE_STORAGE_PUBLIC_URL = os.getenv("AZURE_STORAGE_PUBLIC_URL", "").strip().rstrip("/")   # optional: CDN / custom domain
    # AI price estimator (model file comes from the Home-price-predictor project)
    PRICE_MODEL_PATH = os.getenv("PRICE_MODEL_PATH", os.path.join(BASE_DIR, "ml", "home_price_model.pkl"))
    LAHORE_MODEL_PATH = os.getenv("LAHORE_MODEL_PATH", os.path.join(BASE_DIR, "ml", "lahore_price_model.pkl"))
    # Bulk import limits
    IMPORT_MAX_FILE_MB = 8
    IMPORT_MAX_ZIP_MB = 35
    MAX_IMPORT_ROWS = 300
    MAX_IMPORT_IMAGES = 600
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SECURE = os.getenv("COOKIE_SECURE", "").strip() == "1"     # set COOKIE_SECURE=1 on an https host
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE
    # "None" lets sign-in work when the site is shown inside another page (Hugging Face Spaces); needs COOKIE_SECURE=1
    SESSION_COOKIE_SAMESITE = os.getenv("COOKIE_SAMESITE", "Lax").strip() or "Lax"
    REMEMBER_COOKIE_SAMESITE = SESSION_COOKIE_SAMESITE
    REMEMBER_COOKIE_HTTPONLY = True
