"""Run this first:  python check_setup.py
Tells you exactly which part of GharIQ is not working on this PC and how to fix it."""
import importlib, os, sys

OK, BAD = "[ OK ]", "[FAIL]"
problems = 0


def report(ok, text, fix=""):
    global problems
    print(f"{OK if ok else BAD} {text}")
    if not ok:
        problems += 1
        if fix:
            print(f"       -> {fix}")


report(sys.version_info >= (3, 10), f"Python {sys.version.split()[0]}", "Install Python 3.10 or newer.")

packages = {"flask": "Flask", "flask_sqlalchemy": "Flask-SQLAlchemy", "flask_login": "Flask-Login",
            "flask_wtf": "Flask-WTF", "email_validator": "email-validator", "dotenv": "python-dotenv",
            "PIL": "Pillow", "openpyxl": "openpyxl", "cloudinary": "cloudinary",
            "sklearn": "scikit-learn", "pandas": "pandas", "joblib": "joblib"}
missing = []
for module, pip_name in packages.items():
    try:
        importlib.import_module(module)
    except Exception:
        missing.append(pip_name)
report(not missing, "All Python packages installed" if not missing else "Missing packages: " + ", ".join(missing),
       "Activate your venv, then run:  python -m pip install -r requirements.txt")
if missing:
    sys.exit("\nInstall the missing packages first, then run this check again.")

here = os.path.dirname(os.path.abspath(__file__))
report(os.path.exists(os.path.join(here, ".env")), ".env file present",
       "Copy .env.example to .env and set a long random SECRET_KEY.")

try:
    from app import create_app
    test_config = {"TESTING": True, "WTF_CSRF_ENABLED": False}
    if not os.getenv("DATABASE_URL", "").strip():          # no Azure/server database configured: use the local file
        test_config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(here, "instance", "ghariq.db")
    app = create_app(test_config)
    report(True, "App starts and the database opens")
except Exception as exc:
    report(False, f"App could not start: {type(exc).__name__}: {exc}",
           "Send me this exact message and I will fix it.")
    sys.exit(1)

client = app.test_client()
for url in ("/", "/auth/login", "/auth/register", "/listings/"):
    try:
        code = client.get(url).status_code
        report(code in (200, 302), f"GET {url} -> {code}", "Send me this line and the terminal text.")
    except Exception as exc:
        report(False, f"GET {url} crashed: {type(exc).__name__}: {exc}", "Send me this line.")

with app.app_context():
    from extensions import db
    from sqlalchemy import text
    kind = db.engine.dialect.name
    try:
        db.session.execute(text("select 1"))
        report(True, f"Database connection works ({kind})")
    except Exception as exc:
        report(False, f"Database ({kind}) not reachable: {type(exc).__name__}",
               "Check DATABASE_URL in .env, the Azure firewall (add your IP) and that psycopg2-binary is installed. See AZURE.md")
    if app.config["STORAGE_BACKEND"] == "azure":
        try:
            import uploads
            uploads._azure().get_container_properties()
            report(True, "Azure Blob container reachable")
        except Exception as exc:
            report(False, f"Azure photo storage: {type(exc).__name__}",
                   "Check AZURE_STORAGE_CONNECTION_STRING and AZURE_STORAGE_CONTAINER in .env. See AZURE.md")
    import predictor
    ready, why = predictor.status()
    report(ready, "Price model opens" if ready else f"Price model: {why}",
           "Run:  python train_model.py   (about a minute) to rebuild it for your scikit-learn version.")

print("\nEverything looks good. Start the site with:  python app.py" if not problems
      else f"\n{problems} problem(s) found - fix the [FAIL] lines above.")
