#!/bin/bash
# GharIQ on PythonAnywhere (free plan). Run in a PythonAnywhere Bash console:
#   git clone https://github.com/talhaamir941/Ghar-iq.git ~/ghariq && bash ~/ghariq/deploy/pythonanywhere/setup.sh
# Safe to run again after "git pull" to update.
set -e
APP=~/ghariq
VENV=~/.virtualenvs/ghariq
cd "$APP"

PY=python3.12
command -v $PY >/dev/null || PY=python3.11
echo "== Using $PY"

# Reuse PythonAnywhere's preinstalled big packages (pandas, scikit-learn...) to stay inside the 512 MB disk.
if [ ! -d "$VENV" ]; then
    $PY -m venv --system-site-packages "$VENV"
fi
"$VENV/bin/pip" install --quiet --no-cache-dir -r requirements.txt

echo "== Training the price model (small version)"
MODEL_TREES=30 MODEL_MIN_LEAF=3 "$VENV/bin/python" train_model.py

if [ ! -f .env ]; then
    SECRET=$("$VENV/bin/python" -c "import secrets;print(secrets.token_hex(32))")
    cat > .env <<EOF
SECRET_KEY=$SECRET
STORAGE_BACKEND=cloudinary
CLOUDINARY_FOLDER=ghariq
CLOUDINARY_CLOUD_NAME=PASTE_HERE
CLOUDINARY_API_KEY=PASTE_HERE
CLOUDINARY_API_SECRET=PASTE_HERE
COOKIE_SECURE=1
BEHIND_PROXY=1
ADMIN_NAME=Admin
ADMIN_EMAIL=PASTE_YOUR_EMAIL
ADMIN_PASSWORD=PASTE_HERE
EOF
    chmod 600 .env
    echo "== Created $APP/.env  -> open it in the Files tab and replace every PASTE_HERE"
fi

WSGI=/var/www/${USER}_pythonanywhere_com_wsgi.py
if [ -f "$WSGI" ]; then
    cat > "$WSGI" <<EOF
import sys
path = "$APP"
if path not in sys.path:
    sys.path.insert(0, path)
from app import app as application  # noqa
EOF
    echo "== Wrote $WSGI"
else
    echo "== No web app yet: create it in the Web tab (Manual configuration, $PY), then run this script again."
fi
echo "== Done. Now press Reload in the Web tab."
