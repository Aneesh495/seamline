"""Verify real native evidence interaction, direction reversal and exports."""
import json
import sys
from urllib.request import urlopen
from playwright.sync_api import sync_playwright


def main(base):
    raw = {}
    reports = {}
    for name in ("forward", "reverse"):
        with urlopen(base + "data/" + name + ".json", timeout=30) as response:
            raw[name] = response.read()
        reports[name] = json.loads(raw[name])
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width":1280,"height":900}, accept_downloads=True)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base, wait_until="networkidle")
        page.locator("#output").wait_for()
        for name, report in reports.items():
            page.select_option("#direction", name)
            assert page.locator("#rows button").count() == report["counts"]["total"]
            for state in ("retained", "breaking", "introduced", "outside"):
                page.select_option("#state", state)
                assert page.locator("#rows button").count() == report["counts"][state]
            page.select_option("#state", "")
            axis = next(iter(report["coverage"]["axes"]))
            page.select_option("#axis", axis)
            page.select_option("#value", "0")
            assert 0 < page.locator("#rows button").count() < report["counts"]["total"]
            page.select_option("#axis", "")
            row = report["rows"][0]
            page.locator(f'button[data-id="{row["id"]}"]').click()
            assert json.loads(page.locator("#witness").inner_text()) == row["witness"]
            assert page.locator("#old").inner_text() == "Accepted" if row["oldOK"] else json.loads(page.locator("#old").inner_text()) == row["oldRejections"]
            for m in report["minimalCounterexamples"][:1]:
                page.locator("#minima button").first.click()
                assert m["id"] in page.locator("#identity").inner_text()
            with page.expect_download() as info:
                page.locator("#download").click()
            assert open(info.value.path(),"rb").read() == raw[name]
        assert reports["forward"]["counts"]["breaking"] == reports["reverse"]["counts"]["introduced"]
        page.set_viewport_size({"width":375,"height":800})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        assert not errors, errors
        browser.close()
    print("Both native directions, all four classes, declared axes, original diagnostics, minima and exact receipts verified on browser and mobile.")


if __name__ == "__main__":
    main(sys.argv[1])
