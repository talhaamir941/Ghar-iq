# Deploy GharIQ on Render

**Quickest way: Blueprint.** In Render choose *New > Blueprint*, pick this GitHub repo, and Render reads
`render.yaml`: it creates the web app and a free Postgres database, and asks you for the Cloudinary
keys and the first admin's email/password. Everything below is the manual way to do the same.

**Web Service settings**

| Setting | Value |
|---|---|
| Language | Python 3 |
| Build Command | `pip install -r requirements-render.txt && python train_model.py` |
| Start Command | `gunicorn app:app --workers 1 --threads 4 --timeout 120` |
| Instance type | Free (sleeps after 15 min idle) or a paid one |

**Environment variables** (Render > your service > Environment)

| Key | Value |
|---|---|
| `PYTHON_VERSION` | `3.12.8` (full version with 3 numbers) |
| `SECRET_KEY` | long random text: `python -c "import secrets;print(secrets.token_hex(32))"` |
| `DATABASE_URL` | the *Internal Database URL* of your Render Postgres |
| `STORAGE_BACKEND` | `cloudinary` |
| `CLOUDINARY_CLOUD_NAME` / `CLOUDINARY_API_KEY` / `CLOUDINARY_API_SECRET` | from your Cloudinary dashboard |
| `COOKIE_SECURE` | `1` |
| `BEHIND_PROXY` | `1` |
| `MODEL_TREES` | `30` (smaller, lighter price model for small servers) |
| `MODEL_MIN_LEAF` | `3` |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_NAME` | creates your first admin on start (remove them after you can sign in) |

Keep it to ONE gunicorn worker (`--workers 1`). Never put these values in GitHub.
