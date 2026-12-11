"""Tests for requirement matching (5B): the prompt parser, scoring, pages and WhatsApp draft."""
import unittest
from urllib.parse import unquote

import matching as m
from extensions import db
from models import Client, InventoryItem, Property, Requirement, to_sqft
from test_base import BaseTests


class ParserTests(unittest.TestCase):
    def parse(self, text, areas=()):
        return m.parse_prompt(text, areas)

    def test_english_full_sentence(self):
        f = self.parse("10 marla house DHA Lahore up to 5 crore, 4 bedrooms").fields
        self.assertEqual((f["purpose"], f["property_type"], f["city"], f["areas"]), ("sale", "house", "Lahore", "DHA"))
        self.assertEqual((f["budget_min"], f["budget_max"], f["bedrooms_min"]), (None, 50_000_000, 4))
        self.assertEqual((f["size_min"], f["size_max"], f["size_unit"]), (10.0, 10.0, "marla"))

    def test_roman_urdu(self):
        p = self.parse("Lahore mein DHA ya Bahria Town mein 5 marla ka kothi, 2 crore tak, 3 bedroom wala ghar chahiye")
        f = p.fields
        self.assertEqual((f["property_type"], f["city"], f["budget_max"], f["bedrooms_min"]), ("house", "Lahore", 20_000_000, 3))
        self.assertEqual(set(f["areas"].split(", ")), {"DHA", "Bahria Town"})
        self.assertEqual(p.warnings, [])

    def test_rent_and_approximate_budget(self):
        p = self.parse("2 bed flat for rent in Clifton Karachi around 80k")
        f = p.fields
        self.assertEqual((f["purpose"], f["property_type"], f["city"], f["areas"]), ("rent", "flat", "Karachi", "Clifton"))
        self.assertEqual((f["budget_min"], f["budget_max"], f["bedrooms_min"]), (72_000, 88_000, 2))
        self.assertTrue(any("around" in w for w in p.warnings))
        self.assertEqual(self.parse("makan kiraya lahore 90 hazar tak").fields["budget_max"], 90_000)

    def test_ranges(self):
        f = self.parse("1 kanal plot Bahria Town Islamabad between 3 crore and 4 crore").fields
        self.assertEqual((f["budget_min"], f["budget_max"], f["size_min"], f["size_unit"]), (30_000_000, 40_000_000, 1.0, "kanal"))
        f = self.parse("house 8 to 12 marla budget 1.5 crore to 2.5 crore Lahore").fields
        self.assertEqual((f["size_min"], f["size_max"], f["budget_min"], f["budget_max"]), (8.0, 12.0, 15_000_000, 25_000_000))
        f = self.parse("5 crore se 7 crore tak lahore").fields
        self.assertEqual((f["budget_min"], f["budget_max"]), (50_000_000, 70_000_000))

    def test_minimums_maximums_and_combined_prices(self):
        f = self.parse("at least 10 marla, minimum 3 crore").fields
        self.assertEqual((f["size_min"], f["size_max"], f["budget_min"], f["budget_max"]), (10.0, None, 30_000_000, None))
        self.assertEqual(self.parse("10+ marla lhr").fields["size_min"], 10.0)
        self.assertEqual(self.parse("4.5 crore se zyada house").fields["budget_min"], 45_000_000)
        self.assertEqual(self.parse("plot 1 crore 50 lakh").fields["budget_max"], 15_000_000)
        self.assertEqual(self.parse("2 crore 50 lakh tak 5 marla ghar lahore").fields["budget_max"], 25_000_000)
        self.assertEqual(self.parse("1 kanal 5 marla house").fields["size_min"], 25.0)
        self.assertEqual(self.parse("house up to 8 marla").fields["size_max"], 8.0)
        self.assertEqual(self.parse("45,000,000 house lahore").fields["budget_max"], 45_000_000)

    def test_bare_budget_is_read_as_maximum_with_a_warning(self):
        p = self.parse("5 crore house")
        self.assertEqual(p.fields["budget_max"], 50_000_000)
        self.assertTrue(any("maximum budget" in w for w in p.warnings))

    def test_city_aliases_areas_and_phases(self):
        self.assertEqual(self.parse("house lhr").fields["city"], "Lahore")
        self.assertEqual(self.parse("flat isb f-7").fields["areas"], "F-7")
        self.assertEqual(self.parse("DHA Phase 5 house").fields["areas"], "DHA Phase 5")
        self.assertEqual(self.parse("house in Sector Z-9 lahore", areas=["Sector Z-9"]).fields["areas"], "Sector Z-9")   # from the dealer's own inventory
        p = self.parse("house in Green Acres lahore")
        self.assertEqual(p.fields["areas"], "Green Acres")                                                        # unknown place: guessed and flagged
        self.assertTrue(any("guessed" in w for w in p.warnings))

    def test_bedrooms_are_not_mistaken_for_money_or_size(self):
        f = self.parse("4 crore 4 bed lhr 10+ marla").fields
        self.assertEqual((f["budget_max"], f["bedrooms_min"], f["size_min"]), (40_000_000, 4, 10.0))

    def test_misc_words_and_nonsense(self):
        f = self.parse("urgent cash 5 marla plot lahore").fields
        self.assertEqual((f["urgency"], f["payment"], f["property_type"]), ("urgent", "cash", "plot"))
        p = self.parse("hello there")
        self.assertFalse(p.understood); self.assertTrue(p.warnings)
        self.assertFalse(self.parse("").understood)
        self.assertEqual(self.parse("x" * 2000).fields["property_type"], "")                                      # long junk is harmless


class ScoringTests(BaseTests):
    def setUp(self):
        super().setUp()
        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        self.ctx.pop()
        super().tearDown()

    def item(self, **over):
        d = dict(agent_id=1, title="House", purpose="sale", property_type="house", city="Lahore", area="DHA Phase 5",
                 size_value=10, size_unit="marla", bedrooms=4, bathrooms=3, asking_price=45_000_000, min_price=None,
                 owner_name="Owner", owner_phone="0300 1112223", status="available", mandate="open")
        d.update(over)
        d["size_sqft"] = to_sqft(d["size_value"], d["size_unit"])
        return InventoryItem(**d)

    def req(self, **over):
        d = dict(purpose="sale", property_type="house", city="Lahore", areas="DHA", budget_min=None, budget_max=50_000_000,
                 size_min=10, size_max=10, size_unit="marla", bedrooms_min=4)
        d.update(over)
        return Requirement(**d)

    def score(self, req, item):
        with self.app.app_context():
            return m.score_item(req, item)

    def test_perfect_and_hard_filters(self):
        match = self.score(self.req(), self.item())
        self.assertEqual((match.score, match.label), (100, "Excellent match"))
        for req_over in ({"purpose": "rent"}, {"property_type": "flat"}, {"city": "Karachi"}):
            self.assertIsNone(self.score(self.req(**req_over), self.item()))

    def test_budget_levels(self):
        stretch = self.score(self.req(budget_max=42_000_000), self.item())                         # 7% over
        self.assertIn("stretch", stretch.tags); self.assertLess(stretch.score, 100); self.assertGreaterEqual(stretch.score, 40)
        self.assertIn("7% over budget", " ".join(t for _k, t in stretch.reasons))
        deal = self.score(self.req(budget_max=42_000_000), self.item(min_price=41_000_000))
        self.assertIn("negotiable", deal.tags); self.assertGreater(deal.score, stretch.score)
        self.assertIsNone(self.score(self.req(budget_max=30_000_000), self.item()))                # 50% over: not offered
        self.assertEqual(self.score(self.req(budget_max=None, budget_min=None), self.item()).score, 100)

    def test_area_size_and_bedroom_reasons(self):
        wrong_area = self.score(self.req(areas="Bahria"), self.item())
        self.assertLessEqual(wrong_area.score, 60); self.assertEqual(wrong_area.label, "Possible match")
        self.assertIn("Different area", " ".join(t for _k, t in wrong_area.reasons))
        smaller = self.score(self.req(size_min=11, size_max=11), self.item())                       # 10 marla vs 11 wanted
        self.assertIn("marla smaller", " ".join(t for _k, t in smaller.reasons)); self.assertLess(smaller.score, 100)
        fewer = self.score(self.req(bedrooms_min=5), self.item())
        self.assertIn("1 bedroom fewer", " ".join(t for _k, t in fewer.reasons))
        self.assertIn("Size fits", " ".join(t for _k, t in self.score(self.req(size_min=9.8, size_max=9.8), self.item()).reasons))
        self.assertIsNone(self.score(self.req(areas="Gulberg", size_min=30, size_max=30, bedrooms_min=9), self.item()))   # below 40%

    def test_plots_ignore_bedrooms_and_ranges_work(self):
        plot = self.item(property_type="plot", bedrooms=0)
        self.assertEqual(self.score(self.req(property_type="plot", bedrooms_min=4), plot).score, 100)
        self.assertEqual(self.score(self.req(size_min=8, size_max=12), self.item()).score, 100)
        self.assertEqual(self.score(self.req(size_min=12, size_max=None), self.item()).score < 100, True)

    def test_find_matches_uses_status_only_and_orders(self):
        with self.app.app_context():
            self.make_user(email="a@example.com", role="agent")
            for title, price, status in (("Cheap", 40_000_000, "available"), ("Best", 45_000_000, "available"),
                                         ("Hold", 44_000_000, "on_hold"), ("Sold", 44_000_000, "sold"), ("Out", 44_000_000, "withdrawn")):
                db.session.add(self.item(title=title, asking_price=price, status=status, agent_id=1))
            db.session.add(self.item(title="Other dealer", agent_id=2)); db.session.commit()
            got = [x.item.title for x in m.find_matches(self.req(), 1)]
            self.assertEqual(sorted(got), ["Best", "Cheap"]); self.assertNotIn("Other dealer", got)
            self.assertEqual(got, ["Cheap", "Best"])                                                  # equal scores: cheaper first
            self.assertIn("Hold", [x.item.title for x in m.find_matches(self.req(), 1, include_on_hold=True)])

    def test_whatsapp_helpers(self):
        self.assertEqual(m.wa_number("0321-5556667"), "923215556667")
        self.assertEqual(m.wa_number("+92 321 5556667"), "923215556667")
        self.assertEqual(m.wa_number("0092 321 5556667"), "923215556667")
        self.assertEqual(m.wa_number(""), "")


class PageTests(BaseTests):
    def setUp(self):
        super().setUp()
        self.a1 = self.make_user(email="a1@example.com", role="agent", name="Ali Dealer")
        self.a2 = self.make_user(email="a2@example.com", role="agent", name="Other Dealer")
        self.make_user(email="b@example.com", role="buyer")
        self.login("a1@example.com")
        self.i1 = self.add_item("10 Marla corner house DHA", price=45_000_000, min_price=42_000_000)
        self.i2 = self.add_item("5 Marla flat Gulberg", ptype="flat", area="Gulberg", price=12_000_000, size=5, beds=2)
        self.add_item("Other dealer's DHA house", agent=self.a2, price=44_000_000)

    def add_item(self, title, agent=None, ptype="house", area="DHA Phase 5", price=45_000_000, min_price=None, size=10, beds=4):
        with self.app.app_context():
            item = InventoryItem(agent_id=agent or self.a1, title=title, purpose="sale", property_type=ptype, city="Lahore", area=area,
                                 size_value=size, size_unit="marla", size_sqft=to_sqft(size, "marla"), bedrooms=beds, bathrooms=2,
                                 asking_price=price, min_price=min_price, owner_name="Secret Owner", owner_phone="0345 7778889",
                                 status="available", mandate="open", description="Public text for the ad goes here.")
            db.session.add(item); db.session.commit()
            return item.id

    def add_client(self, name="Kamran", phone="0321 5556667", agent=None, status="following_up", with_req=True, **req):
        with self.app.app_context():
            c = Client(agent_id=agent or self.a1, name=name, phone=phone, status=status, kind="buyer")
            if with_req:
                c.requirements.append(Requirement(**{"purpose": "sale", "property_type": "house", "city": "Lahore", "areas": "DHA",
                                                     "budget_max": 50_000_000, "size_min": 10, "size_max": 10, "size_unit": "marla",
                                                     "bedrooms_min": 4, **req}))
            db.session.add(c); db.session.commit()
            return c.id

    def search(self, q, **extra):
        return self.client.get("/agent/match/", query_string={"q": q, **extra})

    def test_access(self):
        self.client.post("/auth/logout")
        self.assertEqual(self.client.get("/agent/match/").status_code, 302)
        self.login("b@example.com")
        self.assertEqual(self.client.get("/agent/match/").status_code, 403)

    def test_prompt_page_and_results(self):
        self.assertIn("Type what the client wants", self.client.get("/agent/match/").data.decode())
        page = self.search("10 marla house DHA Lahore up to 5 crore, 4 bedrooms").data.decode()
        self.assertIn("Buy · House · Lahore (DHA) · up to PKR 5 Crore · 10 marla · 4+ bed", page)
        self.assertIn("1 matching property", page); self.assertIn("10 Marla corner house DHA", page)
        self.assertIn("Within budget", page); self.assertIn("Area matches", page); self.assertIn("Excellent match", page)
        self.assertNotIn("5 Marla flat Gulberg", page)                                                 # wrong type
        self.assertNotIn("Other dealer", page)                                                         # never another dealer's stock
        self.assertIn("Secret Owner", page)                                                            # the dealer sees their own owner info
        none = self.search("hello there").data.decode()
        self.assertIn("could not find", none)

    def test_xss_in_prompt_is_escaped(self):
        page = self.search("<script>alert(1)</script> house lahore").data.decode()
        self.assertNotIn("<script>alert(1)</script>", page)

    def test_saved_requirement_matching_and_ownership(self):
        cid = self.add_client()
        with self.app.app_context():
            rid = Requirement.query.filter_by(client_id=cid).one().id
        page = self.client.get(f"/agent/match/requirement/{rid}").data.decode()
        self.assertIn("Saved requirement for", page); self.assertIn("10 Marla corner house DHA", page)
        self.assertIn(">1</span>", self.client.get(f"/agent/clients/{cid}").data.decode())               # count on the client page
        self.assertIn("Find matches", self.client.get(f"/agent/clients/{cid}").data.decode())
        self.client.post("/auth/logout"); self.login("a2@example.com")
        self.assertEqual(self.client.get(f"/agent/match/requirement/{rid}").status_code, 404)

    def test_save_prompt_as_requirement(self):
        cid = self.add_client(name="No Req Yet", with_req=False)
        page = self.search("10 marla house DHA Lahore up to 5 crore", client=cid).data.decode()
        self.assertIn("Save requirement", page)
        fields = m.parse_prompt("10 marla house DHA Lahore up to 5 crore").fields
        data = {k: ("" if v is None else v) for k, v in fields.items()}
        r = self.client.post("/agent/match/save", data={**data, "client_id": cid, "q": "x"})
        self.assertEqual(r.status_code, 302)
        with self.app.app_context():
            req = Requirement.query.filter_by(client_id=cid).one()
            self.assertEqual((req.city, req.budget_max, req.property_type), ("Lahore", 50_000_000, "house"))
        other = self.add_client(name="Other's client", agent=self.a2, with_req=False)
        self.client.post("/agent/match/save", data={**data, "client_id": other, "q": "x"})            # someone else's client
        nothing = self.client.post("/agent/match/save", data={**{k: "" for k in data}, "purpose": "sale", "size_unit": "marla", "client_id": cid})
        with self.app.app_context():
            self.assertEqual(Requirement.query.filter_by(client_id=other).count(), 0)
            self.assertEqual(Requirement.query.filter_by(client_id=cid).count(), 1)                   # empty requirement refused

    def test_reverse_matching(self):
        c1 = self.add_client(name="Matches Mo")
        self.add_client(name="Closed Chaudhry", phone="0300 0000001", status="closed")
        self.add_client(name="Wrong City", phone="0300 0000002", city="Karachi")
        c_paused = self.add_client(name="Paused Pervez", phone="0300 0000003")
        with self.app.app_context():
            Requirement.query.filter_by(client_id=c_paused).one().is_active = False; db.session.commit()
        detail = self.client.get(f"/agent/inventory/{self.i1}").data.decode()
        self.assertIn("Clients this suits", detail); self.assertIn("Matches Mo", detail)
        for name in ("Closed Chaudhry", "Wrong City", "Paused Pervez"):
            self.assertNotIn(name, detail)
        full = self.client.get(f"/agent/match/item/{self.i1}").data.decode()
        self.assertIn("Matches Mo", full); self.assertIn("Within budget", full)
        self.assertIn("requirement matches this property", self.client.get(f"/agent/match/item/{self.i2}").data.decode())
        self.client.post("/auth/logout"); self.login("a2@example.com")
        self.assertEqual(self.client.get(f"/agent/match/item/{self.i1}").status_code, 404)

    def test_whatsapp_draft_is_safe_and_addressed(self):
        cid = self.add_client(name="Kamran", phone="0321-5556667")
        page = self.search("10 marla house DHA Lahore up to 5 crore", client=cid).data.decode()
        draft = page.split('id="waText"')[1].split(">", 1)[1].split("</textarea>")[0]
        self.assertIn("Kamran", draft); self.assertIn("10 Marla corner house DHA", draft); self.assertIn("PKR 4.5 Crore", draft)
        for private in ("Secret Owner", "0345 7778889", "42000000", "4.2 Crore", "lowest"):
            self.assertNotIn(private, draft)
        self.assertIn("https://wa.me/923215556667?text=", page)
        self.assertNotIn("http://localhost", draft)                                                  # no link: this ad is not public yet
        no_client = self.search("10 marla house DHA Lahore up to 5 crore").data.decode()
        self.assertIn("https://wa.me/?text=", no_client)
        with self.app.app_context():                                                                 # publish: a link appears
            ad = Property(owner_id=self.a1, title="Pub", purpose="sale", property_type="house", city="Lahore", area="DHA", price=1,
                          size_value=1, size_unit="marla", size_sqft=1, description="x" * 30, contact_phone="0300 1", status="approved")
            db.session.add(ad); db.session.flush(); db.session.get(InventoryItem, self.i1).public_ad_id = ad.id; db.session.commit()
        self.assertIn("/listings/", self.search("10 marla house DHA Lahore up to 5 crore", client=cid).data.decode().split('id="waText"')[1].split("</textarea>")[0])

    def test_on_hold_toggle_desk_and_sidebar(self):
        with self.app.app_context():
            db.session.get(InventoryItem, self.i1).status = "on_hold"; db.session.commit()
        q = "10 marla house DHA Lahore up to 5 crore"
        self.assertIn("No property in your inventory matches", self.search(q).data.decode())
        self.assertIn("On hold", self.search(q, hold="1").data.decode())
        desk = self.client.get("/agent/").data.decode()
        self.assertIn("What does your client want?", desk); self.assertIn("Find Matches", desk)

    def test_empty_inventory_message(self):
        self.client.post("/auth/logout"); self.make_user(email="a3@example.com", role="agent"); self.login("a3@example.com")
        self.assertIn("Your inventory is empty", self.search("house lahore").data.decode())


if __name__ == "__main__":
    unittest.main()
