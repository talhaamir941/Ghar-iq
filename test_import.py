"""Integration tests for bulk import (Excel/CSV + photos). Run: python -W ignore -m unittest -v"""
import tempfile
import io
import os
import unittest
import zipfile

from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image as XlImage
from PIL import Image

from extensions import db
from models import Client, ImportBatch, InventoryItem, Requirement
from test_base import BaseTests

HEAD = ["Title", "Purpose", "Property Type", "City", "Area / Society", "Size", "Unit", "Bedrooms", "Bathrooms",
        "Demand", "Owner Name", "Owner Phone", "Photos"]


def png_bytes(color="red", size=(60, 40)):
    buf = io.BytesIO(); Image.new("RGB", size, color).save(buf, "PNG"); return buf.getvalue()


def make_xlsx(header, rows, sheet="Properties", embedded=None):
    wb = Workbook(); ws = wb.active; ws.title = sheet
    ws.append(header)
    for r in rows:
        ws.append(r)
    for row_number, data in (embedded or {}).items():
        path = os.path.join(tempfile.gettempdir(), f"_emb_{row_number}.png")
        with open(path, "wb") as fh:
            fh.write(data)
        img = XlImage(path); ws.add_image(img, f"N{row_number}")
    buf = io.BytesIO(); wb.save(buf); buf.seek(0); return buf


def make_zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    buf.seek(0); return buf


class ImportTests(BaseTests):
    def setUp(self):
        super().setUp()
        self.make_user(email="a1@example.com", role="agent", name="Ali Dealer")
        self.make_user(email="a2@example.com", role="agent", name="Other Dealer")
        self.make_user(email="b@example.com", role="buyer")
        self.login("a1@example.com")

    def switch(self, email):
        self.client.post("/auth/logout"); self.login(email)

    def good_rows(self):
        return [["10 Marla house in DHA", "sale", "house", "Lahore", "DHA Phase 5", "10", "marla", 4, 3, "4.5 crore", "Mr Owner", 3001234567, "h1.png, h2.png"],
                ["", "rent", "flat", "Karachi", "Clifton", 1200, "sq ft", 2, 2, "85,000", "Mrs Owner", "0345-7654321", ""],
                ["Plot in Bahria", "sale", "plot", "Rawalpindi", "Bahria Town", "1 kanal", "", 0, 0, "9 crore", "Plot Owner", "0333 1112223", "missing.png"]]

    def upload(self, kind="inventory", xlsx=None, zip_file=None, name="data.xlsx", **form):
        data = {"file": (xlsx, name)}
        if zip_file is not None:
            data["photos"] = (zip_file, "photos.zip")
        data.update(form)
        return self.client.post(f"/agent/import/{kind}/preview", data=data, content_type="multipart/form-data")

    def batch_id(self, response):
        self.assertEqual(response.status_code, 302, response.data[:300])
        return int(response.headers["Location"].rstrip("/").split("/")[-1])

    def n(self, model):
        with self.app.app_context():
            return model.query.count()

    # ---------------------------------------------------------------- basics
    def test_access_and_templates(self):
        for kind in ("inventory", "clients"):
            r = self.client.get(f"/agent/import/template/{kind}.xlsx")
            self.assertEqual(r.status_code, 200)
            wb = load_workbook(io.BytesIO(r.data))
            self.assertIn("Instructions", wb.sheetnames)
            self.assertGreaterEqual(wb.worksheets[0].max_column, 10)
        self.assertEqual(self.client.get("/agent/import/template/other.xlsx").status_code, 404)
        self.assertEqual(self.client.get("/agent/import/").status_code, 200)
        self.client.post("/auth/logout")
        self.assertEqual(self.client.get("/agent/import/").status_code, 302)
        self.login("b@example.com")
        self.assertEqual(self.client.get("/agent/import/").status_code, 403)

    def test_template_roundtrip_imports_cleanly(self):
        """The downloaded template (example rows are skipped) plus one real row imports without problems."""
        tpl = self.client.get("/agent/import/template/inventory.xlsx").data
        wb = load_workbook(io.BytesIO(tpl)); ws = wb.worksheets[0]
        ws.append(["Real house", "sale", "house", "Lahore", "Gulberg", "", 5, "marla", 3, 2, "2 crore", "", "Owner", "0300 1112223"])
        buf = io.BytesIO(); wb.save(buf); buf.seek(0)
        bid = self.batch_id(self.upload(xlsx=buf))
        page = self.client.get(f"/agent/import/batch/{bid}").data.decode()
        self.assertIn("Import 1 properties", page)

    # ---------------------------------------------------------------- inventory preview + confirm
    def test_preview_then_confirm_with_zip_photos(self):
        zf = make_zip({"h1.png": png_bytes("red"), "photos/H2.PNG": png_bytes("blue"), "__MACOSX/._h1.png": b"junk"})
        bid = self.batch_id(self.upload(xlsx=make_xlsx(HEAD, self.good_rows()), zip_file=zf))
        page = self.client.get(f"/agent/import/batch/{bid}").data.decode()
        self.assertIn("Import 3 properties", page)
        self.assertIn("Photo &#39;missing.png&#39; was not found in the ZIP", page)
        self.assertIn("No title given, one was created", page)
        self.assertEqual(self.n(InventoryItem), 0)                                   # nothing saved by preview
        r = self.client.post(f"/agent/import/batch/{bid}/confirm")
        self.assertEqual(r.status_code, 302)
        with self.app.app_context():
            items = {i.area: i for i in InventoryItem.query.all()}
            dha, cliff, bahria = items["DHA Phase 5"], items["Clifton"], items["Bahria Town"]
            self.assertEqual((dha.asking_price, dha.size_sqft, dha.owner_phone, len(dha.images)), (45_000_000, 2722.5, "03001234567", 2))
            self.assertEqual((cliff.purpose, cliff.asking_price, cliff.size_unit, cliff.title), ("rent", 85_000, "sq ft", "1200 sq ft Flat in Clifton for Rent"))
            self.assertEqual((bahria.size_value, bahria.size_unit, bahria.bedrooms, len(bahria.images)), (1.0, "kanal", 0, 0))
            self.assertTrue(all(img.filename.endswith(".jpg") for img in dha.images))
            self.assertEqual(ImportBatch.query.one().status, "imported")
        self.assertEqual(len(os.listdir(self.uploads)), 2)                           # 2 photos stored as files
        self.assertFalse(os.path.exists(os.path.join(self.imports, str(bid))))        # temp files removed
        self.assertIn("3 properties imported", self.client.get(f"/agent/import/batch/{bid}").data.decode())
        self.assertEqual(self.client.post(f"/agent/import/batch/{bid}/confirm").status_code, 302)
        self.assertEqual(self.n(InventoryItem), 3)                                   # second confirm does nothing

    def test_embedded_excel_pictures(self):
        rows = [["House with pasted photo", "sale", "house", "Lahore", "DHA", 10, "marla", 3, 2, "3 crore", "Owner", "0300 1112223", ""]]
        bid = self.batch_id(self.upload(xlsx=make_xlsx(HEAD, rows, embedded={2: png_bytes("green")})))
        self.assertIn("1 photo(s)", self.client.get(f"/agent/import/batch/{bid}").data.decode())
        self.client.post(f"/agent/import/batch/{bid}/confirm")
        with self.app.app_context():
            self.assertEqual(len(InventoryItem.query.one().images), 1)
        self.assertEqual(len(os.listdir(self.uploads)), 1)

    def test_problem_rows_are_skipped_and_reported(self):
        rows = self.good_rows()[:1] + [
            ["No phone", "sale", "house", "Lahore", "DHA", 5, "marla", 3, 2, "2 crore", "Owner", "", ""],
            ["Bad price", "sale", "house", "Lahore", "DHA", 5, "marla", 3, 2, "call me", "Owner", "0300 1112223", ""],
            ["Bad type", "sale", "spaceship", "Lahore", "DHA", 5, "marla", 3, 2, "2 crore", "Owner", "0300 1112223", ""],
            ["Tiny price", "sale", "house", "Lahore", "DHA", 5, "marla", 3, 2, "tiny 5", "Owner", "0300 1112223", ""]]
        bid = self.batch_id(self.upload(xlsx=make_xlsx(HEAD, rows)))
        page = self.client.get(f"/agent/import/batch/{bid}").data.decode()
        self.assertIn("Import 1 properties", page)
        for message in ("Owner Phone is missing", "Asking Price:", "is not one of house, flat, plot, shop, farmhouse"):
            self.assertIn(message, page)
        csv_text = self.client.get(f"/agent/import/batch/{bid}/errors.csv").data.decode()
        self.assertIn("Owner Phone is missing", csv_text)
        self.client.post(f"/agent/import/batch/{bid}/confirm")
        self.assertEqual(self.n(InventoryItem), 1)
        with self.app.app_context():
            self.assertEqual(ImportBatch.query.one().skipped_rows, 4)
        self.assertIn("Download skipped rows", self.client.get(f"/agent/import/batch/{bid}").data.decode())

    def test_csv_formula_text_is_neutralised_in_error_report(self):
        text = "Title,Type,City,Society,Size,Unit,Price,Owner,Phone\n=HYPERLINK(\"http://evil\"),house,Lahore,DHA,10,marla,4 crore,Owner,\n"
        bid = self.batch_id(self.upload(xlsx=io.BytesIO(text.encode()), name="data.csv"))
        report = self.client.get(f"/agent/import/batch/{bid}/errors.csv").data.decode()
        self.assertIn("'=HYPERLINK", report); self.assertNotIn(",=HYPERLINK", report)

    def test_duplicates_in_file_and_against_existing(self):
        rows = self.good_rows()[:1] * 2
        bid = self.batch_id(self.upload(xlsx=make_xlsx(HEAD, rows)))
        self.assertIn("Import 1 properties", self.client.get(f"/agent/import/batch/{bid}").data.decode())
        self.client.post(f"/agent/import/batch/{bid}/confirm")
        bid2 = self.batch_id(self.upload(xlsx=make_xlsx(HEAD, rows)))
        page = self.client.get(f"/agent/import/batch/{bid2}").data.decode()
        self.assertIn("Already in your list", page)
        self.assertNotIn("Import 1 properties", page)
        self.client.post(f"/agent/import/batch/{bid2}/confirm")
        self.assertEqual(self.n(InventoryItem), 1)

    def test_friendly_headings_defaults_and_area_as_size(self):
        header = ["Society", "Type", "Area", "Demand", "Contact", "Owner"]                # 'Area' holds the SIZE here
        rows = [["Bahria Town", "Kothi", "10 Marla", "3.5 Crore", "0300 5550000", "Mr Khan"],
                ["Gulberg", "Apartment", "5 Marla", "2 crore", "0300 5550001", "Mr Ali"]]
        bid = self.batch_id(self.upload(xlsx=make_xlsx(header, rows), default_city="Lahore", default_purpose="rent"))
        self.client.post(f"/agent/import/batch/{bid}/confirm")
        with self.app.app_context():
            a, b = InventoryItem.query.order_by(InventoryItem.id).all()
            self.assertEqual((a.city, a.purpose, a.property_type, a.size_value, a.size_unit, a.area), ("Lahore", "rent", "house", 10.0, "marla", "Bahria Town"))
            self.assertEqual((b.property_type, b.asking_price), ("flat", 20_000_000))

    def test_missing_columns_and_bad_files_are_refused(self):
        r = self.upload(xlsx=make_xlsx(["Title", "Demand"], [["x", "1 crore"]]))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/agent/import/"))
        self.assertIn("Missing column", self.client.get("/agent/import/").data.decode())
        self.assertEqual(self.n(ImportBatch), 0)
        for name, data in (("fake.xlsx", b"this is not excel"), ("macro.xlsm", b"PK"), ("notes.txt", b"hello")):
            r = self.upload(xlsx=io.BytesIO(data), name=name)
            self.assertTrue(r.headers["Location"].endswith("/agent/import/"), name)
        self.assertEqual(self.n(ImportBatch), 0)
        self.assertEqual(os.listdir(self.imports), [])
        bad_zip = self.upload(xlsx=make_xlsx(HEAD, self.good_rows()), zip_file=io.BytesIO(b"not a zip"))
        self.assertTrue(bad_zip.headers["Location"].endswith("/agent/import/"))
        self.assertEqual(self.n(ImportBatch), 0)

    def test_row_limit(self):
        self.app.config["MAX_IMPORT_ROWS"] = 3
        rows = [[f"House {i}", "sale", "house", "Lahore", "DHA", 5, "marla", 3, 2, "2 crore", "Owner", f"0300 111222{i}", ""] for i in range(4)]
        r = self.upload(xlsx=make_xlsx(HEAD, rows))
        self.assertTrue(r.headers["Location"].endswith("/agent/import/"))
        self.assertIn("more than 3 properties", self.client.get("/agent/import/").data.decode())

    def test_bad_image_in_zip_does_not_block_row(self):
        rows = [["House", "sale", "house", "Lahore", "DHA", 5, "marla", 3, 2, "2 crore", "Owner", "0300 1112223", "bad.png, ok.png"]]
        bid = self.batch_id(self.upload(xlsx=make_xlsx(HEAD, rows), zip_file=make_zip({"bad.png": b"not an image", "ok.png": png_bytes()})))
        self.client.post(f"/agent/import/batch/{bid}/confirm")
        with self.app.app_context():
            self.assertEqual(len(InventoryItem.query.one().images), 1)
        self.assertEqual(len(os.listdir(self.uploads)), 1)

    def test_csv_import(self):
        text = "Title,Type,City,Society,Size,Unit,Price,Owner,Phone\nCSV house,house,Lahore,DHA,10,marla,4 crore,Owner,0300 1112223\n"
        bid = self.batch_id(self.upload(xlsx=io.BytesIO(text.encode("utf-8-sig")), name="data.csv"))
        self.client.post(f"/agent/import/batch/{bid}/confirm")
        self.assertEqual(self.n(InventoryItem), 1)

    # ---------------------------------------------------------------- discard, privacy, escaping
    def test_discard_and_privacy_between_dealers(self):
        bid = self.batch_id(self.upload(xlsx=make_xlsx(HEAD, self.good_rows()[:1])))
        self.switch("a2@example.com")
        for method, url in (("get", f"/agent/import/batch/{bid}"), ("post", f"/agent/import/batch/{bid}/confirm"),
                            ("post", f"/agent/import/batch/{bid}/discard"), ("get", f"/agent/import/batch/{bid}/errors.csv")):
            self.assertEqual(getattr(self.client, method)(url).status_code, 404, url)
        self.assertEqual(self.n(InventoryItem), 0)
        self.switch("a1@example.com")
        self.client.post(f"/agent/import/batch/{bid}/discard")
        self.assertFalse(os.path.exists(os.path.join(self.imports, str(bid))))
        self.client.post(f"/agent/import/batch/{bid}/confirm")
        self.assertEqual(self.n(InventoryItem), 0)                                   # discarded batches cannot be confirmed

    def test_preview_escapes_cell_text(self):
        rows = [["<script>alert(1)</script> house", "sale", "house", "Lahore", "DHA", 5, "marla", 3, 2, "2 crore", "Owner", "0300 1112223", ""]]
        bid = self.batch_id(self.upload(xlsx=make_xlsx(HEAD, rows)))
        self.assertNotIn("<script>alert(1)</script>", self.client.get(f"/agent/import/batch/{bid}").data.decode())

    # ---------------------------------------------------------------- clients
    def test_client_import_with_requirements(self):
        header = ["Name", "Phone", "Client Type", "Status", "Next Follow-up", "Looking To", "Property Type", "City", "Areas", "Budget Max", "Size From", "Unit", "Bedrooms"]
        rows = [["Kamran", 3215556667, "buyer", "following up", "15/12/2026", "buy", "house", "Lahore", "DHA, Bahria", "5 crore", 8, "marla", 3],
                ["Just A Name", "0300 1110000", "", "", "", "", "", "", "", "", "", "", ""],
                ["Bad Phone", "abc", "", "", "", "", "", "", "", "", "", "", ""],
                ["Bad Date", "0300 2220000", "", "", "someday", "", "", "", "", "", "", "", ""],
                ["Kamran Again", "0321-5556667", "", "", "", "", "", "", "", "", "", "", ""]]
        bid = self.batch_id(self.upload("clients", make_xlsx(header, rows, sheet="Clients")))
        page = self.client.get(f"/agent/import/batch/{bid}").data.decode()
        self.assertIn("Import 2 clients", page)
        self.assertIn("Phone is missing or not a valid number", page); self.assertIn("is not a date", page)
        self.assertIn("Already in your list", page)                                  # same number written differently
        self.client.post(f"/agent/import/batch/{bid}/confirm")
        with self.app.app_context():
            k = Client.query.filter_by(name="Kamran").one()
            self.assertEqual((k.phone, k.status, k.next_followup.isoformat()), ("03215556667", "following_up", "2026-12-15"))
            self.assertEqual(k.requirements[0].summary, "Buy · House · Lahore (DHA, Bahria) · up to PKR 5 Crore · 8+ marla · 3+ bed")
            self.assertEqual(Client.query.filter_by(name="Just A Name").one().requirements, [])
            self.assertEqual(Requirement.query.count(), 1)
        bid2 = self.batch_id(self.upload("clients", make_xlsx(header, rows[:1], sheet="Clients")))
        self.assertIn("Already in your list", self.client.get(f"/agent/import/batch/{bid2}").data.decode())

    def test_old_previews_expire(self):
        from datetime import datetime, timedelta, timezone
        bid = self.batch_id(self.upload(xlsx=make_xlsx(HEAD, self.good_rows()[:1])))
        with self.app.app_context():
            b = db.session.get(ImportBatch, bid)
            b.created_at = datetime.now(timezone.utc) - timedelta(hours=30); db.session.commit()
        self.client.get("/agent/import/")
        with self.app.app_context():
            self.assertEqual(db.session.get(ImportBatch, bid).status, "discarded")
        self.assertFalse(os.path.exists(os.path.join(self.imports, str(bid))))


if __name__ == "__main__":
    unittest.main()
