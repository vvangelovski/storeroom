"""Loopback-only Django fixture for browser qualification."""

import os
from pathlib import Path

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings


def target(request, name):
    return ("agreement", 0) if name == "proof.txt" else ("photo", 0)


@override_settings(
    ROOT_URLCONF="storeroom.ui",
    ALLOWED_HOSTS=["localhost", "127.0.0.1"],
    MIDDLEWARE=["tests.test_downloads.Session"],
    STOREROOM_TENANT="tests.test_downloads.tenant",
    STOREROOM_CAN_DOWNLOAD="tests.test_downloads.allowed",
    STOREROOM_CAN_RESTORE=lambda *_: True,
    STOREROOM_FILE_TARGET=target,
    TEMPLATES=[
        dict(BACKEND="django.template.backends.django.DjangoTemplates", APP_DIRS=True)
    ],
    STATIC_URL="/assets/",
)
class Desk(StaticLiveServerTestCase):
    def test_resume_restore(self):
        from playwright.sync_api import expect, sync_playwright

        from storeroom.documents import read_bytes
        from storeroom.models import Document
        from tests.test_downloads import Session

        Session.actor, Session.tenant = 1, "shop"
        doc = Document.objects.create(tenant="shop", key="agreement")

        def audit(page):
            page.add_script_tag(
                path=str(Path("node_modules/axe-core/axe.min.js").resolve())
            )
            issues = page.evaluate(
                "async () => (await axe.run()).violations.map(v=>[v.id,v.nodes.map(n=>n.target)])"
            )
            self.assertEqual(issues, [])

        with sync_playwright() as pw:
            browser = getattr(pw, os.environ["BROWSER"]).launch()
            page = browser.new_page()
            page.set_default_timeout(15000)
            page.goto(self.live_server_url + "/files/")
            audit(page)
            files = [
                dict(name=name, mimeType="text/plain", buffer=b"proof")
                for name in ("proof.txt", "photo.txt")
            ]
            count = 0

            def interrupt(route):
                nonlocal count
                if route.request.method == "POST":
                    count += 1
                    if count == 3:
                        route.fulfill(status=503, body="")
                        return
                route.continue_()

            page.route("**/files/", interrupt)
            picker = page.get_by_label("Choose files")
            picker.set_input_files(files)
            button = page.get_by_role("button", name="Upload or resume")
            button.focus()
            page.keyboard.press("Enter")
            results = page.locator("#results")
            expect(results).to_contain_text("Upload paused (503)")
            expect(results).to_contain_text("photo.txt Revision 1")
            picker.set_input_files(files[:1])
            button.click()
            expect(results.locator("li").last).to_contain_text("Revision 1")
            self.assertEqual(count, 8)
            page.goto(f"{self.live_server_url}/history/{doc.pk}/")
            audit(page)
            with page.expect_navigation():
                page.get_by_role(
                    "button", name="Restore revision 1 as new revision"
                ).press("Enter")
            page.get_by_label("Second revision").select_option(label="1")
            page.get_by_role("button", name="Compare digests").click()
            expect(page.get_by_role("status")).to_have_text("Same recorded content")
            browser.close()
        self.assertEqual(read_bytes("shop", "agreement", 2), b"proof")
