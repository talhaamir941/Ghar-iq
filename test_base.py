"""Automated checks for the portal base. Run:  python -m unittest -v"""
import os
import shutil
import tempfile
import unittest

from app import create_app
from extensions import db
from models import User


class BaseTests(unittest.TestCase):
    csrf = False

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()                     # Windows cannot delete a file that is still open
        self.uploads = tempfile.mkdtemp()
        self.imports = tempfile.mkdtemp()
        self.app = create_app({"TESTING": True, "WTF_CSRF_ENABLED": self.csrf, "UPLOAD_FOLDER": self.uploads, "IMPORT_FOLDER": self.imports,
                               "SQLALCHEMY_DATABASE_URI": "sqlite:///" + self.tmp.name})
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove(); db.engine.dispose()
        try:
            os.unlink(self.tmp.name)
        except OSError:                      # Windows may still hold the file for a moment: harmless, it is a temp file
            pass
        shutil.rmtree(self.uploads, ignore_errors=True)
        shutil.rmtree(self.imports, ignore_errors=True)

    def make_user(self, email="a@example.com", role="buyer", password="password123", **kw):
        with self.app.app_context():
            u = User(name=kw.pop("name", "Test User"), email=email, role=role, **kw)
            u.set_password(password)
            db.session.add(u); db.session.commit()
            return u.id

    def login(self, email="a@example.com", password="password123", **kw):
        return self.client.post("/auth/login", data={"email": email, "password": password}, **kw)

    def register(self, **over):
        data = {"name": "Ali Khan", "email": "ali@example.com", "role": "seller",
                "password": "secret123", "confirm": "secret123", **over}
        return self.client.post("/auth/register", data=data)


class PortalTests(BaseTests):
    def test_public_pages(self):
        for url in ["/", "/auth/login", "/auth/register"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertEqual(self.client.get("/nope").status_code, 404)

    def test_dashboard_requires_login(self):
        r = self.client.get("/dashboard")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/auth/login", r.headers["Location"])

    def test_register_logs_in_and_hashes_password(self):
        r = self.register()
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get("/dashboard").status_code, 200)
        with self.app.app_context():
            u = User.query.one()
            self.assertEqual((u.role, u.email), ("seller", "ali@example.com"))
            self.assertNotIn("secret123", u.password_hash)

    def test_cannot_register_as_admin(self):
        r = self.register(role="admin")
        self.assertEqual(r.status_code, 400)
        with self.app.app_context():
            self.assertEqual(User.query.count(), 0)

    def test_register_validation(self):
        self.make_user(email="ali@example.com")
        self.assertEqual(self.register().status_code, 400)                       # duplicate email
        self.assertEqual(self.register(email="new@example.com", password="short", confirm="short").status_code, 400)
        self.assertEqual(self.register(email="n2@example.com", confirm="different1").status_code, 400)
        self.assertEqual(self.register(email="not-an-email").status_code, 400)

    def test_login_logout(self):
        self.make_user()
        self.assertEqual(self.login(password="wrongpass").status_code, 401)
        self.assertEqual(self.login().status_code, 302)
        self.assertEqual(self.client.get("/dashboard").status_code, 200)
        self.assertEqual(self.client.get("/auth/logout").status_code, 405)       # logout is POST only
        self.client.post("/auth/logout")
        self.assertEqual(self.client.get("/dashboard").status_code, 302)

    def test_login_next_is_safe(self):
        self.make_user()
        r = self.login(query_string={"next": "https://evil.example/steal"})
        self.assertTrue(r.headers["Location"].endswith("/dashboard"))

    def test_blocked_user_cannot_login(self):
        self.make_user(is_blocked=True)
        self.assertEqual(self.login().status_code, 401)

    def test_profile_update_and_password_change(self):
        self.make_user()
        self.login()
        self.client.post("/profile", data={"name": "New Name", "phone": "0300 1234567"})
        with self.app.app_context():
            self.assertEqual(User.query.one().name, "New Name")
        bad = self.client.post("/profile/password", data={"current": "wrong", "new": "newpass123", "confirm": "newpass123"})
        self.assertEqual(bad.status_code, 400)
        self.client.post("/profile/password", data={"current": "password123", "new": "newpass123", "confirm": "newpass123"})
        self.client.post("/auth/logout")
        self.assertEqual(self.login(password="newpass123").status_code, 302)

    def test_admin_access_and_block(self):
        self.make_user(email="admin@example.com", role="admin")
        buyer = self.make_user(email="b@example.com")
        self.assertEqual(self.client.get("/admin/users").status_code, 302)       # anonymous
        self.login("b@example.com")
        self.assertEqual(self.client.get("/admin/users").status_code, 403)       # buyer
        self.client.post("/auth/logout")
        self.login("admin@example.com")
        self.assertEqual(self.client.get("/admin/users").status_code, 200)
        self.client.post(f"/admin/users/{buyer}/toggle-block")
        with self.app.app_context():
            self.assertTrue(db.session.get(User, buyer).is_blocked)

    def test_admin_dashboard_stats_are_real(self):
        self.make_user(email="admin@example.com", role="admin")
        self.make_user(email="s@example.com", role="seller")
        self.login("admin@example.com")
        page = self.client.get("/dashboard").data.decode()
        self.assertIn('>2</div><div class="stat-label">Total users', page)
        self.assertIn('>1</div><div class="stat-label">Sellers', page)

    def test_create_admin_command(self):
        runner = self.app.test_cli_runner()
        res = runner.invoke(args=["create-admin", "--name", "Boss", "--email", "Boss@Example.com",
                                  "--password", "longpassword1"], input="longpassword1\n")
        self.assertIn("Admin created", res.output)
        with self.app.app_context():
            self.assertEqual(User.query.filter_by(email="boss@example.com").one().role, "admin")

    def test_xss_escaped(self):
        self.register(name="<script>alert(1)</script>")
        self.assertNotIn(b"<script>alert(1)</script>", self.client.get("/dashboard").data)


class CsrfTests(BaseTests):
    csrf = True

    def test_post_without_token_rejected(self):
        r = self.client.post("/auth/register", data={"name": "X Y", "email": "x@example.com"})
        self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main()
