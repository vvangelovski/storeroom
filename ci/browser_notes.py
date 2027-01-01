"""Optional local Chromium exercise. No listener or network transport."""

import os
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time

from playwright.sync_api import expect, sync_playwright

from storeroom.core import Conflict
from storeroom.core.repository import LocalRepository
from storeroom.core.transfers import Grant, QuotaExceeded, Transfers, Upload

PAGE = """<!doctype html><html lang="en"><title>Rain journal</title>
<main><h1>Rain journal</h1>
<form aria-label="Save observation">
<label>Observation <textarea name="note"></textarea></label>
<label>Revision you edited <input type="number" min="0" name="base" required value="0"></label>
<button value="queue">Queue and send</button>
<button value="retry" formnovalidate>Retry queue</button>
<button value="discard" formnovalidate>Discard oldest draft</button>
<progress aria-label="Uploaded bytes" max="1" value="0"></progress>
<p role="status" aria-atomic="true"></p>
<h2>Draft or comparison</h2><pre></pre></form></main>
<script src="notes.js"></script>
<script>
window.events = [];
document.addEventListener('storeroom-progress', e => events.push(e.detail));
window.showText = storeroomNotes(document.querySelector('form'), localStorage,
  'demo:orchard:rain', window.exchange, 4);
</script></html>"""


def exercise(root: Path) -> None:
    repo = LocalRepository.create(root / "notes")
    path = root / "sessions.db"
    tenant, key = "orchard", "rain"
    writer = Grant(tenant, key, "upload", int(time()) + 120)
    reader = Grant(tenant, key, "read", writer.expires)
    offline = False
    interrupt = True

    def exchange(message):
        nonlocal interrupt
        if offline:
            raise ConnectionError
        intent = Upload(tenant, key, **message["intent"])
        try:
            result = Transfers(repo, path, quota=8192).exchange(
                writer,
                intent,
                message["operation"],
                offset=message.get("offset", 0),
                block=bytes(message.get("block", [])),
            )
        except LookupError:
            if message["operation"] == "discard":
                return {}
            raise
        except Conflict:
            return {"error": "conflict"}
        except (QuotaExceeded, PermissionError, ValueError):
            return {"error": "refused"}
        if interrupt and message["operation"] == "append":
            interrupt = False
            raise ConnectionError
        return result

    page_file = root / "journal.html"
    page_file.write_text(PAGE)
    (root / "notes.js").write_bytes(
        files("storeroom").joinpath("static/storeroom/notes.js").read_bytes()
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        page = browser.new_page(offline=True)
        page.set_default_timeout(3000)
        page.expose_function("exchange", exchange)
        page.goto(page_file.as_uri())
        status = page.get_by_role("status")
        note = page.get_by_label("Observation", exact=True)
        base = page.get_by_label("Revision you edited")
        queue = page.get_by_role("button", name="Queue and send")
        retry = page.get_by_role("button", name="Retry queue")
        expect(status).to_contain_text("Ready")
        page.keyboard.press("Tab")
        expect(note).to_be_focused()
        note.fill("Rain 7 mm")
        page.keyboard.press("Tab")
        expect(base).to_be_focused()
        page.keyboard.press("Tab")
        expect(queue).to_be_focused()
        discard = page.get_by_role("button", name="Discard oldest draft")
        for control in (retry, discard):
            page.keyboard.press("Tab")
            expect(control).to_be_focused()
        for control in (retry, queue):
            page.keyboard.press("Shift+Tab")
            expect(control).to_be_focused()
        expect(status).to_have_attribute("aria-atomic", "true")
        page.keyboard.press("Enter")
        expect(status).to_contain_text("Paused")
        expect(queue).to_be_focused()
        expect(page.locator("form")).to_have_attribute("aria-busy", "false")
        page.reload()
        expect(status).to_contain_text("queued 1")
        retry.press("Enter")
        expect(status).to_contain_text("Published revision 1")
        assert page.evaluate("events.filter(e=>e.state==='Resumed')[0].offset") == 4
        expect(
            page.get_by_role("progressbar", name="Uploaded bytes")
        ).to_have_js_property("value", 9)
        print("Resumed at byte 4 and published revision 1")
        offline = True
        payload = "<img src=x onerror=alert(1)>"
        for number, text in [(1, payload), (1, "Stale draft")]:
            base.fill(str(number))
            note.fill(text)
            queue.click()
            expect(page.locator("form")).to_have_attribute("aria-busy", "false")
        page.reload()
        expect(status).to_contain_text("queued 2")
        offline = False
        retry.click()
        expect(status).to_contain_text("Conflict")
        expect(page.locator("pre")).to_have_text("Stale draft")
        assert repo.load(tenant, key).head == 2
        diff = Transfers(repo, path, quota=8192).compare(reader, tenant, key, 1, 2)
        page.evaluate("text => showText(text)", diff)
        expect(page.locator("pre")).to_contain_text(payload)
        expect(page.locator("img")).to_have_count(0)
        page.get_by_role("button", name="Discard oldest draft").press("Enter")
        expect(status).to_contain_text("Discarded")
        expect(status).to_contain_text("queued 0")
        print("Revision 2 preserved, markup shown as text, stale draft discarded")
        browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        exercise(Path(directory))
