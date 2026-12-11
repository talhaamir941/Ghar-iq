"""Tests for the public listings page (Stage 3)."""
import unittest

from extensions import db
from models import Property, to_sqft
from test_base import BaseTests


class ListingTests(BaseTests):
    def setUp(self):
        super().setUp()
        self.owner = self.make_user(email="s@example.com", role="seller", phone="0300 5550000")

    def add(self, title="Nice house in DHA", **kw):
        data = dict(owner_id=self.owner, title=title, purpose="sale", property_type="house", city="Lahore",
                    area="DHA Phase 5", price=20_000_000, size_value=10, size_unit="marla", bedrooms=3,
                    bathrooms=2, description="A fine property with all facilities.",
                    contact_phone="0300 5550000", status="approved")
        data.update(kw)
        with self.app.app_context():
            if "size_sqft" not in data:
                data["size_sqft"] = to_sqft(data["size_value"], data["size_unit"])
            p = Property(**data); db.session.add(p); db.session.commit()
            return p.id

    def page(self, url):
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200, url)
        return r.data.decode()

    def test_public_page_and_empty_state(self):
        html = self.page("/listings/")
        self.assertIn("No properties match", html)
        self.assertIn("0</strong> properties found", html)

    def test_only_approved_are_public(self):
        self.add("Live ad one"); self.add("Pending ad", status="pending")
        self.add("Rejected ad", status="rejected"); self.add("Sold ad", status="sold")
        html = self.page("/listings/")
        self.assertIn("Live ad one", html)
        for hidden in ("Pending ad", "Rejected ad", "Sold ad"):
            self.assertNotIn(hidden, html)
        self.assertIn("1</strong> property found", html)

    def test_phone_never_on_cards(self):
        self.add()
        self.assertNotIn("0300 5550000", self.page("/listings/"))

    def test_filters(self):
        self.add("Lahore house", city="Lahore", price=30_000_000, bedrooms=4)
        self.add("Karachi flat", city="Karachi", property_type="flat", price=9_000_000, bedrooms=2, size_value=1200, size_unit="sq ft")
        self.add("Rent flat", city="Karachi", property_type="flat", purpose="rent", price=60_000, bedrooms=2, size_value=900, size_unit="sq ft")
        self.add("Big plot", property_type="plot", city="Multan", price=50_000_000, bedrooms=0, size_value=2, size_unit="kanal", area="Bahria Orchard")
        p = self.page
        self.assertNotIn("Karachi flat", p("/listings/?city=Lahore"))
        self.assertIn("Karachi flat", p("/listings/?city=Karachi&purpose=sale"))
        self.assertNotIn("Rent flat", p("/listings/?city=Karachi&purpose=sale"))
        self.assertIn("Rent flat", p("/listings/?purpose=rent"))
        self.assertIn("Big plot", p("/listings/?property_type=plot"))
        self.assertNotIn("Lahore house", p("/listings/?max_price=10000000&purpose=sale"))
        self.assertIn("Lahore house", p("/listings/?min_price=25000000&max_price=35000000"))
        self.assertIn("Lahore house", p("/listings/?bedrooms=4"))
        self.assertNotIn("Karachi flat", p("/listings/?bedrooms=3"))
        self.assertIn("Big plot", p("/listings/?q=orchard"))                       # area keyword, case-insensitive
        self.assertIn("Big plot", p("/listings/?min_size=1&max_size=3&size_unit=kanal"))
        self.assertNotIn("Lahore house", p("/listings/?min_size=1&size_unit=kanal"))  # 10 marla < 1 kanal
        self.assertIn("Karachi flat", p("/listings/?min_size=1000&size_unit=sq+ft&purpose=sale"))

    def test_bad_parameters_are_ignored(self):
        self.add("Live ad one")
        for url in ["/listings/?min_price=abc", "/listings/?city=Atlantis", "/listings/?page=-5",
                    "/listings/?bedrooms=999", "/listings/?sort=drop+table", "/listings/?max_size=nan",
                    "/listings/?page=999", "/listings/?size_unit=parsec&min_size=2"]:
            self.page(url)
        self.assertIn("Live ad one", self.page("/listings/?city=Atlantis&min_price=abc"))

    def test_sorting(self):
        self.add("Cheap one", price=5_000_000, size_value=5)
        self.add("Pricey one", price=90_000_000, size_value=20)
        low = self.page("/listings/?sort=price_low"); high = self.page("/listings/?sort=price_high")
        self.assertLess(low.index("Cheap one"), low.index("Pricey one"))
        self.assertLess(high.index("Pricey one"), high.index("Cheap one"))
        big = self.page("/listings/?sort=size_high")
        self.assertLess(big.index("Pricey one"), big.index("Cheap one"))

    def test_pagination_keeps_filters(self):
        for i in range(13):
            self.add(f"Lahore ad {i:02d}", city="Lahore")
        self.add("Karachi other", city="Karachi")
        p1 = self.page("/listings/?city=Lahore")
        self.assertEqual(p1.count('class="ad-card"'), 12)
        self.assertIn("city=Lahore", p1[p1.index("pagination"):])
        p2 = self.page("/listings/?city=Lahore&page=2")
        self.assertEqual(p2.count('class="ad-card"'), 1)
        self.assertNotIn("Karachi other", p2)

    def test_search_term_is_escaped(self):
        html = self.page("/listings/?q=%3Cscript%3Ealert(1)%3C/script%3E")
        self.assertNotIn("<script>alert(1)</script>", html)

    def test_home_page_shows_real_data(self):
        self.assertIn("No live properties yet", self.page("/"))
        self.add("Fresh live ad", city="Islamabad"); self.add("Hidden pending", status="pending")
        html = self.page("/")
        self.assertIn("Fresh live ad", html)
        self.assertNotIn("Hidden pending", html)
        self.assertIn("Islamabad", html)
        self.assertIn("View all 1", html)

    def test_signed_in_users_get_app_layout(self):
        self.add()
        self.make_user(email="b@example.com")
        self.login("b@example.com")
        html = self.page("/listings/")
        self.assertIn("Sign out", html)
        self.assertIn("Browse Properties", html)

    def test_card_links_to_detail(self):
        ad_id = self.add()
        self.assertIn(f"/listings/{ad_id}", self.page("/listings/"))
        self.assertEqual(self.client.get(f"/listings/{ad_id}").status_code, 200)


if __name__ == "__main__":
    unittest.main()
