"""Finding the address to send an application to."""

import unittest
from unittest import mock

import app.services.contact_finder as finder


class ContactFinderTests(unittest.TestCase):
    def setUp(self):
        finder._cache.clear()

    def _website(self, pages, domain="acme.in"):
        return (
            mock.patch.object(finder, "_company_domain", return_value=domain),
            mock.patch.object(finder, "_fetch", side_effect=lambda url, _d: pages.get(url.split(domain)[1], "")),
        )

    def test_listing_email_wins_and_no_lookup_is_made(self):
        with mock.patch.object(finder, "_company_domain") as lookup:
            found = finder.find_contact("Acme", "Send your CV to HR@Acme.in or call us. Privacy: privacy@acme.in")
        self.assertEqual((found.email, found.source, found.suggestions), ("hr@acme.in", "listing", []))
        lookup.assert_not_called()

    def test_website_email_prefers_hiring_addresses_on_its_own_domain(self):
        pages = {"/contact": "info@acme.in dev@webagency.com", "/careers": '<a href="mailto:careers%40acme.in">x</a>'}
        a, b = self._website(pages)
        with a, b:
            found = finder.find_contact("Acme Pvt Ltd", "A job.")
        self.assertEqual((found.email, found.source, found.website), ("careers@acme.in", "website", "acme.in"))
        self.assertEqual(found.suggestions, ["info@acme.in"])

    def test_website_staff_and_department_addresses_are_not_used(self):
        a, b = self._website({"/contact": "jo@acme.in groupcommunications@acme.in"})
        with a, b:
            self.assertIsNone(finder.find_contact("Acme", "A job.").email)

    def test_follows_the_contact_link_on_the_home_page(self):
        a, b = self._website({"/": '<a href="/about/contact.html">Contact</a>', "/about/contact.html": "hr@acme.in"})
        with a, b:
            self.assertEqual(finder.find_contact("Acme", "A job.").email, "hr@acme.in")

    def test_unconfirmed_addresses_are_only_suggestions(self):
        a, b = self._website({})
        with a, b:
            found = finder.find_contact("Acme", "A job.")
        self.assertIsNone(found.email)
        self.assertEqual(found.source, "guess")
        self.assertIn("careers@acme.in", found.suggestions)

    def test_unknown_company(self):
        with mock.patch.object(finder, "_company_domain", return_value=None):
            found = finder.find_contact("Nobody Knows", "A job.")
        self.assertEqual((found.email, found.source, found.suggestions), (None, "none", []))

    def test_unsuitable_addresses_are_ignored(self):
        text = "noreply@acme.in accommodations@acme.in logo@2x.png"
        self.assertEqual(finder.pick_emails(text), [])

    def test_same_name_companies_are_not_mixed_up(self):
        def directory(entries):
            return mock.patch.object(
                finder.requests, "get", return_value=mock.Mock(status_code=200, json=lambda: entries)
            )

        with directory([{"name": "Acme", "domain": "acmefoods.com"}, {"name": "Acme", "domain": "acmeinc.net"}]):
            self.assertIsNone(finder._company_domain("Acme"))
        with directory([{"name": "Acme Foods", "domain": "acmefoods.com"}]):
            with mock.patch.object(finder, "_fetch", return_value=""):
                self.assertIsNone(finder._company_domain("Acme"))
        with directory([{"name": "Acme", "domain": "acme.in"}]):
            self.assertEqual(finder._company_domain("Acme Private Limited"), "acme.in")

    def test_finds_the_website_by_name_when_the_directory_is_down(self):
        pages = {
            "https://acmefoods.com/": "<title>Domain acmefoods.com is for sale</title>",
            "https://acmefoods.in/": "<title>Acme Foods | Fresh snacks</title>",
        }
        with mock.patch.object(finder.requests, "get", side_effect=finder.requests.ConnectionError()):
            with mock.patch.object(finder, "_fetch", side_effect=lambda url, _d: pages.get(url, "")):
                self.assertEqual(finder._company_domain("Acme Foods Pvt Ltd"), "acmefoods.in")
                self.assertIsNone(finder._company_domain("Unknown Traders"))

    def test_never_fetches_private_or_other_hosts(self):
        with mock.patch.object(finder.requests, "get") as get:
            with mock.patch.object(finder.socket, "getaddrinfo", return_value=[(0, 0, 0, "", ("10.0.0.5", 443))]):
                self.assertEqual(finder._fetch("https://acme.in/", "acme.in"), "")
            self.assertEqual(finder._fetch("https://evil.example/", "acme.in"), "")
            self.assertEqual(finder._fetch("http://acme.in/", "acme.in"), "")
        get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
