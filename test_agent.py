"""Tests for Agent Desk 5A: dealer role, inventory, clients, requirements, follow-ups."""
import io
import os
import unittest
from datetime import timedelta

from PIL import Image

from extensions import db
from models import Client, ClientActivity, InventoryItem, Property, Requirement
from test_base import BaseTests
from utils import today_pk


def png():
    buf = io.BytesIO(); Image.new("RGB", (60, 40), "green").save(buf, "PNG"); buf.seek(0)
    return buf


class AgentTests(BaseTests):
    def setUp(self):
        super().setUp()
        self.a1 = self.make_user(email="a1@example.com", role="agent", name="Ali Dealer", phone="0300 9990000")
        self.a2 = self.make_user(email="a2@example.com", role="agent", name="Other Dealer")
        self.make_user(email="b@example.com", role="buyer")
        self.make_user(email="s@example.com", role="seller")
        self.make_user(email="admin@example.com", role="admin")

    def switch(self, email):
        self.client.post("/auth/logout"); self.login(email)

    def item_data(self, **over):
        d = {"title": "10 Marla house in DHA Phase 5", "purpose": "sale", "property_type": "house", "city": "Lahore",
             "area": "DHA Phase 5", "address": "", "size_value": "10", "size_unit": "marla", "bedrooms": "4",
             "bathrooms": "3", "asking_price": "45000000", "min_price": "42000000", "owner_name": "Mr Owner",
             "owner_phone": "0345 7778889", "commission_pct": "", "mandate": "open",
             "description": "Beautiful corner house with garden and parking space.", "notes": "Owner is flexible"}
        d.update(over); return d

    def add_item(self, photos=1, **over):
        data = self.item_data(**over)
        if photos:
            data["images"] = [(png(), f"p{i}.png") for i in range(photos)]
        return self.client.post("/agent/inventory/new", data=data, content_type="multipart/form-data")

    def client_data(self, **over):
        d = {"name": "Kamran Client", "phone": "0321 5556667", "email": "", "kind": "buyer", "source": "referral",
             "status": "new", "next_followup": "", "notes": "Wants to buy soon"}
        d.update(over); return d

    def add_client(self, **over):
        return self.client.post("/agent/clients/new", data=self.client_data(**over))

    def req_data(self, **over):
        d = {"purpose": "sale", "property_type": "house", "city": "Lahore", "areas": "DHA, Bahria",
             "budget_min": "", "budget_max": "50000000", "size_min": "8", "size_max": "", "size_unit": "marla",
             "bedrooms_min": "3", "payment": "cash", "urgency": "urgent", "notes": ""}
        d.update(over); return d

    def n(self, model):
        with self.app.app_context():
            return model.query.count()

    # ---------------------------------------------------------------- role + access
    def test_register_as_agent_and_land_on_desk(self):
        r = self.register(email="new@example.com", role="agent")
        self.assertEqual(r.status_code, 302)
        r = self.client.get("/dashboard")
        self.assertTrue(r.headers["Location"].endswith("/agent/"))
        self.assertEqual(self.client.get("/agent/").status_code, 200)
        self.client.post("/auth/logout")
        self.assertEqual(self.register(email="x@example.com", role="admin").status_code, 400)   # still no admin sign-up
        with self.app.app_context():
            from models import User
            self.assertIsNone(User.query.filter_by(email="x@example.com").first())

    def test_access_rules(self):
        for url in ("/agent/", "/agent/inventory/", "/agent/clients/", "/agent/profile"):
            self.assertEqual(self.client.get(url).status_code, 302, url)                          # anonymous
        for email in ("b@example.com", "s@example.com", "admin@example.com"):
            self.switch(email)
            for url in ("/agent/", "/agent/inventory/", "/agent/clients/"):
                self.assertEqual(self.client.get(url).status_code, 403, (email, url))
        self.switch("a1@example.com")
        for url in ("/agent/", "/agent/inventory/", "/agent/clients/", "/agent/profile", "/ads/new", "/inbox"):
            self.assertEqual(self.client.get(url).status_code, 200, url)                          # dealers keep seller powers

    def test_profile_and_default_commission(self):
        self.login("a1@example.com")
        self.assertEqual(self.client.post("/agent/profile", data={"agency_name": "Al-Madina Estate", "city": "Lahore",
                         "whatsapp": "0300 1112223", "default_commission": "1.5"}).status_code, 302)
        self.assertEqual(self.client.post("/agent/profile", data={"default_commission": "99"}).status_code, 400)
        self.assertIn(b"Al-Madina Estate", self.client.get("/agent/").data)
        self.add_item()
        with self.app.app_context():
            self.assertEqual(InventoryItem.query.one().commission_pct, 1.5)                       # default applied

    # ---------------------------------------------------------------- inventory
    def test_inventory_create_and_validation(self):
        self.login("a1@example.com")
        self.assertEqual(self.add_item().status_code, 302)
        with self.app.app_context():
            it = InventoryItem.query.one()
            self.assertEqual((it.status, it.size_sqft, len(it.images), it.public_ad_id), ("available", 2722.5, 1, None))
        self.assertEqual(self.add_item(min_price="46000000").status_code, 400)                    # min above asking
        self.assertEqual(self.add_item(owner_phone="abc").status_code, 400)
        self.assertEqual(self.add_item(asking_price="0").status_code, 400)
        bad = self.client.post("/agent/inventory/new", data={**self.item_data(), "images": (io.BytesIO(b"nope"), "x.jpg")},
                               content_type="multipart/form-data")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.n(InventoryItem), 1)
        self.assertEqual(len(os.listdir(self.uploads)), 1)                                        # no stray files
        self.assertEqual(self.add_item(photos=0).status_code, 302)                                 # photos are optional
        self.add_item(property_type="plot", bedrooms="5")
        with self.app.app_context():
            self.assertEqual(InventoryItem.query.order_by(InventoryItem.id.desc()).first().bedrooms, 0)

    def test_inventory_is_private_between_dealers(self):
        self.login("a1@example.com"); self.add_item()
        page = self.client.get("/agent/inventory/").data.decode()
        self.assertIn("Mr Owner", page); self.assertIn("0345 7778889", page)
        self.switch("a2@example.com")
        self.assertNotIn("Mr Owner", self.client.get("/agent/inventory/?status=all").data.decode())
        for method, url in (("get", "/agent/inventory/1"), ("get", "/agent/inventory/1/edit"),
                            ("post", "/agent/inventory/1/delete"), ("post", "/agent/inventory/1/publish")):
            self.assertEqual(getattr(self.client, method)(url).status_code, 404, url)
        self.assertEqual(self.n(InventoryItem), 1)

    def test_status_search_edit_delete(self):
        self.login("a1@example.com"); self.add_item(); self.add_item(title="Other plot in Gulberg", area="Gulberg")
        self.assertIn("Gulberg", self.client.get("/agent/inventory/?q=gulberg").data.decode())
        self.assertNotIn("Gulberg", self.client.get("/agent/inventory/?q=dha").data.decode())
        self.assertIn("Mr Owner", self.client.get("/agent/inventory/?q=owner").data.decode())
        self.client.post("/agent/inventory/1/status", data={"status": "on_hold"})
        self.assertNotIn("Phase 5", self.client.get("/agent/inventory/").data.decode())           # leaves Available tab
        self.assertIn("Phase 5", self.client.get("/agent/inventory/?status=on_hold").data.decode())
        self.assertEqual(self.client.post("/agent/inventory/1/status", data={"status": "bogus"}).status_code, 400)
        with self.app.app_context():
            img_id = InventoryItem.query.get(1).images[0].id
        r = self.client.post("/agent/inventory/1/edit", data={**self.item_data(title="Renamed house in DHA"),
            "remove_images": str(img_id), "images": (png(), "new.png")}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(len(os.listdir(self.uploads)), 2)                                        # 1 old removed, 1 new, + other item's
        self.client.post("/agent/inventory/1/delete")
        self.assertEqual(self.n(InventoryItem), 1)
        self.assertEqual(len(os.listdir(self.uploads)), 1)

    def test_publish_makes_pending_public_ad_without_owner_details(self):
        self.login("a1@example.com")
        self.add_item(photos=0)
        self.client.post("/agent/inventory/1/publish")
        self.assertEqual(self.n(Property), 0)                                                     # no photo -> refused
        self.add_item(description="short", title="No description house")
        self.client.post("/agent/inventory/2/publish"); self.assertEqual(self.n(Property), 0)
        self.add_item(title="Publishable house in DHA")
        r = self.client.post("/agent/inventory/3/publish")
        self.assertEqual(r.status_code, 302)
        with self.app.app_context():
            ad = Property.query.one(); item = db.session.get(InventoryItem, 3)
            self.assertEqual((ad.status, ad.price, ad.owner_id, ad.contact_phone), ("pending", 45000000, self.a1, "0300 9990000"))
            self.assertEqual(item.public_ad_id, ad.id)
            self.assertNotEqual(ad.images[0].filename, item.images[0].filename)                   # own photo copy
        self.client.post("/agent/inventory/3/publish"); self.assertEqual(self.n(Property), 1)      # only once
        self.switch("admin@example.com"); self.client.post("/admin/ads/1/approve"); self.client.post("/auth/logout")
        public = self.client.get("/listings/1/").data if False else self.client.get("/listings/1").data
        for secret in (b"Mr Owner", b"0345 7778889", b"42000000", b"Owner is flexible"):
            self.assertNotIn(secret, public)
        self.assertNotIn(b"0345 7778889", self.client.get("/listings/").data)

    def test_sold_inventory_marks_public_ad_sold(self):
        self.login("a1@example.com"); self.add_item(); self.client.post("/agent/inventory/1/publish")
        with self.app.app_context():
            db.session.get(Property, 1).status = "approved"; db.session.commit()
        self.client.post("/agent/inventory/1/status", data={"status": "sold"})
        with self.app.app_context():
            self.assertEqual(db.session.get(Property, 1).status, "sold")

    def test_deleting_public_ad_keeps_inventory(self):
        self.login("a1@example.com"); self.add_item(); self.client.post("/agent/inventory/1/publish")
        self.client.post("/ads/1/delete")
        with self.app.app_context():
            self.assertIsNone(InventoryItem.query.one().public_ad_id)
        self.assertEqual(self.client.get("/agent/inventory/1").status_code, 200)

    # ---------------------------------------------------------------- clients
    def test_client_crud_search_and_privacy(self):
        self.login("a1@example.com")
        self.assertEqual(self.add_client().status_code, 302)
        self.assertEqual(self.add_client(name="x").status_code, 400)
        self.assertEqual(self.add_client(phone="abc").status_code, 400)
        self.assertEqual(self.add_client(email="not-an-email").status_code, 400)
        self.assertEqual(self.n(Client), 1)
        self.assertIn("Kamran", self.client.get("/agent/clients/?q=0321").data.decode())
        self.assertNotIn("Kamran", self.client.get("/agent/clients/?q=nobody").data.decode())
        self.client.post("/agent/clients/1/edit", data=self.client_data(name="Kamran Updated"))
        self.assertIn("Kamran Updated", self.client.get("/agent/clients/1").data.decode())
        self.switch("a2@example.com")
        self.assertNotIn("Kamran", self.client.get("/agent/clients/?status=all").data.decode())
        for method, url in (("get", "/agent/clients/1"), ("post", "/agent/clients/1/delete"), ("get", "/agent/clients/1/edit"),
                            ("post", "/agent/clients/1/log"), ("get", "/agent/clients/1/requirements/new")):
            self.assertEqual(getattr(self.client, method)(url).status_code, 404, url)
        self.switch("a1@example.com"); self.client.post("/agent/clients/1/delete")
        self.assertEqual(self.n(Client), 0)

    def test_log_update_status_and_followup(self):
        self.login("a1@example.com"); self.add_client()
        tomorrow = (today_pk() + timedelta(days=1)).isoformat()
        r = self.client.post("/agent/clients/1/log", data={"kind": "call", "text": "Called, wants to see 2 houses",
                             "status": "visit", "next_followup": tomorrow})
        self.assertEqual(r.status_code, 302)
        with self.app.app_context():
            c = db.session.get(Client, 1)
            self.assertEqual((c.status, c.next_followup.isoformat()), ("visit", tomorrow))
            self.assertEqual({a.kind for a in c.activities}, {"call", "status"})
        page = self.client.get("/agent/clients/1").data.decode()
        self.assertIn("Called, wants to see 2 houses", page); self.assertIn("Status changed: New to Visit planned", page)
        self.client.post("/agent/clients/1/log", data={"kind": "note", "text": "", "status": ""})   # nothing to save
        with self.app.app_context():
            self.assertEqual(len(db.session.get(Client, 1).activities), 2)
        self.client.post("/agent/clients/1/log", data={"kind": "note", "status": "closed"})
        with self.app.app_context():
            c = db.session.get(Client, 1)
            self.assertEqual((c.status, c.next_followup), ("closed", None))                       # closing clears follow-up

    def test_desk_followups_and_numbers_are_real(self):
        self.login("a1@example.com")
        today = today_pk()
        self.add_client(name="Overdue Olive", next_followup=(today - timedelta(days=2)).isoformat())
        self.add_client(name="Today Tariq", next_followup=today.isoformat())
        self.add_client(name="Later Laila", next_followup=(today + timedelta(days=3)).isoformat())
        self.add_client(name="Far Farhan", next_followup=(today + timedelta(days=30)).isoformat())
        self.add_client(name="Closed Chaudhry", status="closed", next_followup=today.isoformat())
        self.client.post("/agent/clients/1/requirements/new", data=self.req_data())
        self.add_item()
        page = self.client.get("/agent/").data.decode()
        for name in ("Overdue Olive", "Today Tariq", "Later Laila"):
            self.assertIn(name, page)
        self.assertNotIn("Far Farhan", page); self.assertNotIn("Closed Chaudhry", page)
        self.assertIn('>2</div><div class="stat-label">Follow-ups due', page)
        self.assertIn('>4</div><div class="stat-label">Active clients', page)
        self.assertIn('>1</div><div class="stat-label">Available properties', page)
        self.assertIn('>1</div><div class="stat-label">Active requirements', page)
        self.assertIn("Overdue", page)
        self.switch("a2@example.com")
        self.assertNotIn("Overdue Olive", self.client.get("/agent/").data.decode())

    # ---------------------------------------------------------------- requirements
    def test_requirements(self):
        self.login("a1@example.com"); self.add_client()
        r = self.client.post("/agent/clients/1/requirements/new", data=self.req_data())
        self.assertEqual(r.status_code, 302)
        page = self.client.get("/agent/clients/1").data.decode()
        for part in ("Buy", "House", "Lahore (DHA, Bahria)", "up to PKR 5 Crore", "8+ marla", "3+ bed"):
            self.assertIn(part, page)
        self.assertEqual(self.client.post("/agent/clients/1/requirements/new", data=self.req_data(budget_min="60000000")).status_code, 400)
        self.assertEqual(self.client.post("/agent/clients/1/requirements/new", data=self.req_data(size_min="9", size_max="5")).status_code, 400)
        empty = self.req_data(property_type="", city="", areas="", budget_max="", size_min="", bedrooms_min="")
        self.assertEqual(self.client.post("/agent/clients/1/requirements/new", data=empty).status_code, 400)
        self.assertEqual(self.n(Requirement), 1)
        self.client.post("/agent/clients/1/requirements/1/edit", data=self.req_data(budget_max="30000000", purpose="rent"))
        self.assertIn("up to PKR 3 Crore", self.client.get("/agent/clients/1").data.decode())
        self.client.post("/agent/clients/1/requirements/1/toggle")
        with self.app.app_context():
            self.assertFalse(db.session.get(Requirement, 1).is_active)
        self.assertIn("No requirement yet", self.client.get("/agent/clients/").data.decode())
        self.client.post("/agent/clients/1/requirements/1/delete"); self.assertEqual(self.n(Requirement), 0)

    def test_requirement_of_other_client_is_not_reachable(self):
        self.login("a1@example.com"); self.add_client(); self.add_client(name="Second Client")
        self.client.post("/agent/clients/1/requirements/new", data=self.req_data())
        self.assertEqual(self.client.get("/agent/clients/2/requirements/1/edit").status_code, 404)
        self.assertEqual(self.client.post("/agent/clients/2/requirements/1/delete").status_code, 404)
        self.assertEqual(self.n(Requirement), 1)

    def test_deleting_client_removes_children(self):
        self.login("a1@example.com"); self.add_client()
        self.client.post("/agent/clients/1/requirements/new", data=self.req_data())
        self.client.post("/agent/clients/1/log", data={"kind": "note", "text": "hello there"})
        self.client.post("/agent/clients/1/delete")
        self.assertEqual((self.n(Requirement), self.n(ClientActivity)), (0, 0))

    def test_notes_are_escaped(self):
        self.login("a1@example.com"); self.add_client(name="<b>Bold</b> Client", notes="<script>alert(1)</script>")
        self.client.post("/agent/clients/1/log", data={"kind": "note", "text": "<script>alert(2)</script>"})
        html = self.client.get("/agent/clients/1").data.decode() + self.client.get("/agent/clients/?status=all").data.decode()
        self.assertNotIn("<script>alert", html); self.assertNotIn("<b>Bold</b>", html)


if __name__ == "__main__":
    unittest.main()
