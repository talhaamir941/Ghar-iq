"""Tests for photo storage: local files and Cloudinary (replaced by a fake, no real network)."""
import base64
import io
import os
import threading
import unittest
from unittest.mock import patch

from PIL import Image

import uploads
from app import create_app
from extensions import db
from models import InventoryImage, InventoryItem, Property, PropertyImage
from test_base import BaseTests
from test_import import HEAD, make_xlsx, make_zip, png_bytes

CLOUD = "https://res.cloudinary.com/democloud/image/upload/"


class FakeCloud:
    """Pretends to be the cloudinary library: records uploads and deletes."""
    def __init__(self):
        self.uploader, self.uploaded, self.destroyed, self.calls = self, {}, [], 0
        self.fail_on, self.lock = None, threading.Lock()

    def upload(self, file, **opts):
        with self.lock:
            self.calls += 1
            if self.fail_on and self.calls == self.fail_on:
                raise RuntimeError("network down: secret internal detail")
            self.uploaded[opts["public_id"]] = file
        return {"public_id": opts["public_id"]}

    def destroy(self, public_id, **opts):
        with self.lock:
            self.destroyed.append(public_id)
        return {"result": "ok"}


def png(color="red", size=(60, 40)):
    buf = io.BytesIO(); Image.new("RGB", size, color).save(buf, "PNG"); buf.seek(0); return buf


class CloudBase(BaseTests):
    def setUp(self):
        super().setUp()
        self.fake = FakeCloud()
        self.patch = patch.object(uploads, "_cloud", return_value=self.fake)
        self.patch.start()
        self.app.config.update(STORAGE_BACKEND="cloudinary", CLOUDINARY_CLOUD_NAME="democloud", CLOUDINARY_API_KEY="key123",
                               CLOUDINARY_API_SECRET="TOPSECRET", CLOUDINARY_FOLDER="ghariq")
        self.make_user(email="s@example.com", role="seller", phone="0300 1112223")
        self.make_user(email="a@example.com", role="agent", name="Ali Dealer", phone="0300 9990000")
        self.make_user(email="admin@example.com", role="admin")

    def tearDown(self):
        self.patch.stop()
        super().tearDown()

    def switch(self, email):
        self.client.post("/auth/logout"); self.login(email)

    def ad_data(self, **over):
        d = {"title": "10 Marla house in DHA Phase 5", "purpose": "sale", "property_type": "house", "city": "Lahore",
             "area": "DHA Phase 5", "address": "", "price": "45000000", "size_value": "10", "size_unit": "marla",
             "bedrooms": "4", "bathrooms": "3", "description": "Beautiful house with a garden and parking space.",
             "contact_phone": "0300 1112223"}
        d.update(over); return d

    def post_ad(self, n=2, **over):
        data = self.ad_data(**over)
        data["images"] = [(png(), f"p{i}.png") for i in range(n)]
        return self.client.post("/ads/new", data=data, content_type="multipart/form-data")

    def keys(self, model=PropertyImage):
        with self.app.app_context():
            return [i.filename for i in model.query.order_by(model.id)]


class CloudTests(CloudBase):
    def test_url_helper(self):
        with self.app.test_request_context():
            self.assertEqual(uploads.image_url("cld:ghariq/abc", "card"), CLOUD + "c_fill,w_640,h_480,q_auto,f_auto/ghariq/abc")
            self.assertEqual(uploads.image_url("cld:ghariq/abc", "original"), CLOUD + "ghariq/abc")
            self.assertTrue(uploads.image_url("old.jpg", "card").endswith("/static/uploads/old.jpg"))   # local photos still work

    def test_ad_photos_go_to_cloud_not_disk(self):
        self.login("s@example.com")
        self.assertEqual(self.post_ad().status_code, 302)
        self.assertEqual(os.listdir(self.uploads), [])                                       # nothing stored locally
        keys = self.keys()
        self.assertEqual(len(keys), 2)
        self.assertTrue(all(k.startswith("cld:ghariq/") and len(k) < 60 for k in keys))      # fits the database column
        sent = list(self.fake.uploaded.values())
        self.assertTrue(all(s.startswith("data:image/jpeg;base64,") for s in sent))
        img = Image.open(io.BytesIO(base64.b64decode(sent[0].split(",", 1)[1])))
        self.assertEqual((img.format, img.size), ("JPEG", (60, 40)))                          # cleaned JPEG, not the raw upload

    def test_pages_use_cloud_addresses_and_hide_secrets(self):
        self.login("s@example.com"); self.post_ad()
        self.switch("admin@example.com"); self.client.post("/admin/ads/1/approve"); self.client.post("/auth/logout")
        listing = self.client.get("/listings/").data.decode()
        detail = self.client.get("/listings/1").data.decode()
        self.assertIn(CLOUD + "c_fill,w_640,h_480,q_auto,f_auto/ghariq/", listing)
        self.assertIn(CLOUD + "c_limit,w_1400,q_auto,f_auto/ghariq/", detail)
        self.login("s@example.com")
        mine = self.client.get("/ads/").data.decode() + self.client.get("/ads/1/edit").data.decode()
        self.assertIn(CLOUD + "c_fill,w_160,h_120", mine)
        for page in (listing, detail, mine):
            for secret in ("TOPSECRET", "key123", "/static/uploads/"):
                self.assertNotIn(secret, page)

    def test_invalid_image_never_reaches_the_cloud(self):
        self.login("s@example.com")
        bad = {**self.ad_data(), "images": [(png(), "ok.png"), (io.BytesIO(b"not an image"), "bad.png")]}
        r = self.client.post("/ads/new", data=bad, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.fake.calls, 0)

    def test_cloud_failure_is_all_or_nothing_and_hides_details(self):
        self.login("s@example.com")
        self.fake.fail_on = 2
        r = self.post_ad(n=3)
        self.assertEqual(r.status_code, 400)
        page = r.data.decode()
        self.assertIn("could not be uploaded to online storage", page)
        self.assertNotIn("secret internal detail", page)
        with self.app.app_context():
            self.assertEqual(Property.query.count(), 0)
        self.assertEqual(set(self.fake.uploaded), set(self.fake.destroyed))                  # nothing left behind in the cloud

    def test_deleting_and_editing_remove_cloud_photos(self):
        self.login("s@example.com"); self.post_ad()
        first, second = self.keys()
        with self.app.app_context():
            first_id = PropertyImage.query.first().id
        data = {**self.ad_data(), "remove_images": str(first_id), "images": (png("blue"), "new.png")}
        self.client.post("/ads/1/edit", data=data, content_type="multipart/form-data")
        self.assertEqual(self.fake.destroyed, [first[4:]])
        self.client.post("/ads/1/delete")
        self.assertEqual(set(self.fake.destroyed), set(self.fake.uploaded))                  # every photo is gone from the cloud

    def test_mixed_local_and_cloud_photos(self):
        self.login("s@example.com"); self.post_ad(n=1)
        self.app.config["STORAGE_BACKEND"] = "local"
        self.post_ad(n=1, title="Second house stored locally")
        self.app.config["STORAGE_BACKEND"] = "cloudinary"
        k1, k2 = self.keys()
        self.assertTrue(k1.startswith("cld:")); self.assertFalse(k2.startswith("cld:"))
        self.assertEqual(len(os.listdir(self.uploads)), 1)
        self.switch("admin@example.com"); self.client.post("/admin/ads/1/approve"); self.client.post("/admin/ads/2/approve")
        page = self.client.get("/listings/").data.decode()
        self.assertIn(CLOUD, page); self.assertIn("/static/uploads/" + k2, page)
        self.client.post("/auth/logout"); self.login("s@example.com")
        self.client.post("/ads/2/delete")
        self.assertEqual(os.listdir(self.uploads), []); self.assertEqual(self.fake.destroyed, [])   # each photo removed from its own place

    # ---------------------------------------------------------------- agent: publish + bulk import
    def inventory_item(self):
        data = {"title": "Dealer house", "purpose": "sale", "property_type": "house", "city": "Lahore", "area": "DHA",
                "size_value": "10", "size_unit": "marla", "bedrooms": "3", "bathrooms": "2", "asking_price": "20000000",
                "owner_name": "Owner", "owner_phone": "0345 7778889", "mandate": "open",
                "description": "Nice dealer house with all facilities.", "images": [(png(), "a.png"), (png("blue"), "b.png")]}
        return self.client.post("/agent/inventory/new", data=data, content_type="multipart/form-data")

    def test_publish_copies_cloud_photos(self):
        self.login("a@example.com"); self.inventory_item()
        inv_keys = self.keys(InventoryImage)
        self.assertEqual(len(inv_keys), 2)
        before = set(self.fake.uploaded)
        self.client.post("/agent/inventory/1/publish")
        new_ids = set(self.fake.uploaded) - before
        self.assertEqual(len(new_ids), 2)
        for pid in new_ids:                                                                  # copies were fetched from the originals
            self.assertTrue(self.fake.uploaded[pid].startswith(CLOUD + "ghariq/"))
        ad_keys = self.keys(PropertyImage)
        self.assertEqual(len(ad_keys), 2)
        self.assertFalse(set(ad_keys) & set(inv_keys))
        self.client.post("/ads/1/delete")                                                    # deleting the ad keeps inventory photos
        self.assertTrue(set(self.fake.destroyed).isdisjoint({k[4:] for k in inv_keys}))

    def test_bulk_import_uploads_in_parallel_to_cloud(self):
        self.login("a@example.com")
        rows = [[f"House {i}", "sale", "house", "Lahore", "DHA", 5, "marla", 3, 2, "2 crore", "Owner", f"0300 111222{i}", f"h{i}.png"] for i in range(8)]
        files = {f"h{i}.png": png_bytes(("red", "green", "blue", "gray")[i % 4]) for i in range(8)}
        data = {"file": (make_xlsx(HEAD, rows), "d.xlsx"), "photos": (make_zip(files), "p.zip")}
        r = self.client.post("/agent/import/inventory/preview", data=data, content_type="multipart/form-data")
        bid = int(r.headers["Location"].rstrip("/").split("/")[-1])
        self.client.post(f"/agent/import/batch/{bid}/confirm")
        self.assertEqual(len(self.keys(InventoryImage)), 8)
        self.assertTrue(all(k.startswith("cld:") for k in self.keys(InventoryImage)))
        self.assertEqual(len(self.fake.uploaded), 8); self.assertEqual(os.listdir(self.uploads), [])

    def test_bulk_import_cloud_failure_saves_nothing_and_can_retry(self):
        self.login("a@example.com")
        rows = [[f"House {i}", "sale", "house", "Lahore", "DHA", 5, "marla", 3, 2, "2 crore", "Owner", f"0300 111222{i}", f"h{i}.png"] for i in range(4)]
        files = {f"h{i}.png": png_bytes() for i in range(4)}
        data = {"file": (make_xlsx(HEAD, rows), "d.xlsx"), "photos": (make_zip(files), "p.zip")}
        r = self.client.post("/agent/import/inventory/preview", data=data, content_type="multipart/form-data")
        bid = int(r.headers["Location"].rstrip("/").split("/")[-1])
        self.fake.fail_on = 3
        r = self.client.post(f"/agent/import/batch/{bid}/confirm")
        self.assertEqual(r.status_code, 302)
        with self.app.app_context():
            self.assertEqual(InventoryItem.query.count(), 0)
        self.assertEqual(set(self.fake.uploaded), set(self.fake.destroyed))
        self.fake.fail_on = None
        self.client.post(f"/agent/import/batch/{bid}/confirm")                                # the batch is still waiting: retry works
        with self.app.app_context():
            self.assertEqual(InventoryItem.query.count(), 4)

    # ---------------------------------------------------------------- settings + migration
    def test_startup_checks(self):
        base = {"SQLALCHEMY_DATABASE_URI": "sqlite://", "TESTING": True}
        with self.assertRaises(RuntimeError) as ctx:
            create_app({**base, "STORAGE_BACKEND": "cloudinary", "CLOUDINARY_CLOUD_NAME": "", "CLOUDINARY_API_KEY": "", "CLOUDINARY_API_SECRET": ""})
        self.assertIn("CLOUDINARY_CLOUD_NAME", str(ctx.exception))
        with self.assertRaises(RuntimeError):
            create_app({**base, "STORAGE_BACKEND": "dropbox"})
        create_app({**base, "STORAGE_BACKEND": "cloudinary", "CLOUDINARY_CLOUD_NAME": "x", "CLOUDINARY_API_KEY": "y", "CLOUDINARY_API_SECRET": "z"})

    def test_migrate_images_command(self):
        self.app.config["STORAGE_BACKEND"] = "local"
        self.login("s@example.com"); self.post_ad(n=2)
        self.switch("a@example.com"); self.inventory_item()
        self.assertEqual(len(os.listdir(self.uploads)), 4)
        self.app.config["STORAGE_BACKEND"] = "cloudinary"
        os.remove(os.path.join(self.uploads, self.keys(InventoryImage)[1]))                   # one file is already missing on disk
        runner = self.app.test_cli_runner()
        res = runner.invoke(args=["migrate-images", "--delete-local"])
        self.assertIn("Moved to cloud: 3. Failed (still local): 0. File missing on disk: 1.", res.output)
        self.assertTrue(all(k.startswith("cld:") for k in self.keys()))
        self.assertEqual(len(os.listdir(self.uploads)), 0)
        res = runner.invoke(args=["migrate-images"])                                          # running again is harmless
        self.assertIn("Moved to cloud: 0.", res.output)
        self.app.config["STORAGE_BACKEND"] = "local"
        self.assertIn("STORAGE_BACKEND=cloudinary", runner.invoke(args=["migrate-images"]).output)

    def test_migrate_keeps_local_file_when_upload_fails(self):
        self.app.config["STORAGE_BACKEND"] = "local"
        self.login("s@example.com"); self.post_ad(n=1)
        self.app.config["STORAGE_BACKEND"] = "cloudinary"
        self.fake.fail_on = 1
        res = self.app.test_cli_runner().invoke(args=["migrate-images", "--delete-local"])
        self.assertIn("Moved to cloud: 0. Failed (still local): 1.", res.output)
        self.assertEqual(len(os.listdir(self.uploads)), 1)
        self.assertFalse(self.keys()[0].startswith("cld:"))


if __name__ == "__main__":
    unittest.main()
