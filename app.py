"""GharIQ - application factory, error pages and admin command."""
import os

import click
from flask import Flask, render_template, url_for
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

import uploads
from config import Config
from formatting import format_pkr
from extensions import csrf, db, login_manager
from flask_login import current_user

from models import Inquiry, Property, Report, User


def _bootstrap_admin():
    """Optional: create the first admin from ADMIN_EMAIL / ADMIN_PASSWORD (for hosts without a command line).
    Does nothing when they are not set or that email already exists. Remove the variables once you can sign in."""
    email = os.getenv("ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("ADMIN_PASSWORD", "")
    if "@" not in email or len(password) < 8 or "paste" in (email + password).lower():   # skip unfilled templates
        return
    try:
        if User.query.filter_by(email=email).first() is None:
            user = User(name=(os.getenv("ADMIN_NAME", "Admin").strip() or "Admin"), email=email, role="admin")
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
    except Exception:
        db.session.rollback()


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    backend = app.config["STORAGE_BACKEND"]
    if backend == "cloudinary":
        missing = [k for k in ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET")
                   if not app.config.get(k)]
        if missing:
            raise RuntimeError("STORAGE_BACKEND is 'cloudinary' but these are missing in your .env file: "
                               + ", ".join(missing))
    elif backend == "azure":
        missing = [k for k in ("AZURE_STORAGE_CONNECTION_STRING", "AZURE_STORAGE_CONTAINER") if not app.config.get(k)]
        if missing:
            raise RuntimeError("STORAGE_BACKEND is 'azure' but these are missing in your .env file: " + ", ".join(missing))
    elif backend != "local":
        raise RuntimeError("STORAGE_BACKEND in .env must be 'local', 'cloudinary' or 'azure'")
    app.jinja_env.globals["image_url"] = uploads.image_url
    os.makedirs(app.instance_path, exist_ok=True)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    app.config.setdefault("IMPORT_FOLDER", os.path.join(app.instance_path, "imports"))
    os.makedirs(app.config["IMPORT_FOLDER"], exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Please sign in to continue."
    login_manager.login_message_category = "info"

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    from blueprints import (admin, ads, agent, auth, bulk, clients, estimator, match, favourites, inquiries, inventory,
                            listings, main, reports)
    for module in (main, auth, admin, ads, listings, favourites, inquiries, reports, agent, inventory, clients, bulk, match, estimator):
        app.register_blueprint(module.bp)

    if os.getenv("BEHIND_PROXY", "").strip() == "1":          # hosts like Render put a proxy in front of the app
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    with app.app_context():
        db.create_all()
        _bootstrap_admin()

    @app.context_processor
    def nav_counts():
        """Small red numbers in the sidebar (real counts from the database)."""
        counts = {}
        if current_user.is_authenticated:
            if current_user.is_seller:
                counts["unread"] = (Inquiry.query.join(Property).filter(
                    Property.owner_id == current_user.id, Inquiry.is_read.is_(False)).count())
            elif current_user.is_admin:
                counts["pending_ads"] = Property.query.filter_by(status="pending").count()
                counts["open_reports"] = Report.query.filter_by(status="open").count()
        return {"nav": counts}

    @app.template_global("static_v")
    def static_v(filename):
        """Static file URL with ?v=<last change time>, so browsers fetch the new file after an update."""
        try:
            version = int(os.path.getmtime(os.path.join(app.static_folder, filename)))
        except OSError:
            version = 0
        return url_for("static", filename=filename, v=version)

    app.add_template_filter(format_pkr, "pkr")

    @app.template_filter("size_label")
    def size_label(prop):
        value = f"{prop.size_value:g}"
        return f"{value} {prop.size_unit}"

    messages = {400: "That request could not be verified. Please refresh the page and try again.",
                403: "You don't have permission to open this page.",
                404: "We couldn't find the page you were looking for.",
                405: "That action isn't allowed here.",
                413: "The upload is too large. Use fewer or smaller photos."}

    @app.errorhandler(HTTPException)
    def http_error(error):
        return render_template("error.html", code=error.code,
                               message=messages.get(error.code, "Something went wrong.")), error.code

    @app.errorhandler(Exception)
    def unexpected(error):
        app.logger.exception("Unhandled error")
        return render_template("error.html", code=500,
                               message="Something went wrong on our side. Please try again."), 500

    @app.cli.command("create-admin")
    @click.option("--name", prompt=True)
    @click.option("--email", prompt=True)
    @click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
    def create_admin(name, email, password):
        """Create an admin account:  flask --app app create-admin"""
        email = email.strip().lower()
        if len(password) < 8:
            raise click.ClickException("Password must be at least 8 characters.")
        if User.query.filter_by(email=email).first():
            raise click.ClickException("A user with that email already exists.")
        user = User(name=name.strip(), email=email, role="admin")
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        click.echo(f"Admin created: {email}")

    @app.cli.command("reset-password")
    @click.option("--email", prompt=True)
    @click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
    def reset_password(email, password):
        """Set a new password for any account:  flask --app app reset-password"""
        email = email.strip().lower()
        if len(password) < 8:
            raise click.ClickException("Password must be at least 8 characters.")
        user = User.query.filter_by(email=email).first()
        if user is None:
            raise click.ClickException("No user with that email.")
        user.set_password(password)
        db.session.commit()
        click.echo(f"Password changed for {email} ({user.role}).")

    @app.cli.command("migrate-images")
    @click.option("--delete-local/--keep-local", default=False, help="Delete each local file after it is safely uploaded.")
    def migrate_images(delete_local):
        """Upload photos stored on this PC to Cloudinary or Azure and update the database."""
        from models import InventoryImage, PropertyImage
        if app.config["STORAGE_BACKEND"] not in ("cloudinary", "azure"):
            raise click.ClickException("Set STORAGE_BACKEND=cloudinary (or azure) and its keys in .env first.")
        if app.config["STORAGE_BACKEND"] == "azure":
            def send(data):
                return uploads._store_all([data])[0]
        else:
            cloud = uploads._cloud()

            def send(data):
                return uploads._upload_cloud(cloud, data)
        moved = failed = missing = 0
        for model in (PropertyImage, InventoryImage):
            for image in model.query.filter(~model.filename.startswith(uploads.CLOUD_PREFIX),
                                            ~model.filename.startswith(uploads.AZURE_PREFIX)).all():
                path = os.path.join(app.config["UPLOAD_FOLDER"], image.filename)
                if not os.path.exists(path):
                    missing += 1
                    continue
                try:
                    with open(path, "rb") as fh:
                        key = send(fh.read())
                except uploads.UploadError:
                    failed += 1
                    continue
                image.filename = key
                db.session.commit()
                if delete_local:
                    os.remove(path)
                moved += 1
        click.echo(f"Moved to cloud: {moved}. Failed (still local): {failed}. File missing on disk: {missing}.")

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG") == "1")
