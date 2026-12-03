"""Exercise operator controls and capture real screenshots for the README."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from workflow_agent.models import request_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--mode", choices=("fixture", "local"), default="fixture")
    parser.add_argument("--crash-state", type=Path, help="State directory of an isolated demo server")
    parser.add_argument("--frames", type=Path, help="Save viewport frames for an edited demo clip")
    args = parser.parse_args()
    out = Path("docs/images")
    out.mkdir(parents=True, exist_ok=True)
    errors = []
    if args.frames:
        args.frames.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        page = browser.new_page(viewport={"width": 1600, "height": 1100}, device_scale_factor=1)
        page.set_default_timeout(180000)
        page.on("pageerror", lambda error: errors.append(str(error)))
        with page.expect_response("**/api/health") as health_response:
            page.goto(args.url)
        default_mode = health_response.value.json()["default_mode"]
        page.wait_for_function("(mode) => document.querySelector('#mode').value === mode",
                               arg=default_mode, timeout=10000)
        page.locator("#mode").select_option(args.mode)
        if args.frames:
            page.screenshot(path=str(args.frames / "01-task.png"))
        page.get_by_role("button", name="Create plan", exact=True).click()
        page.get_by_role("button", name="Approve plan", exact=True).wait_for()
        page.screenshot(path=str(out / "plan.png"), full_page=True)
        if args.frames:
            page.screenshot(path=str(args.frames / "02-plan.png"))
        page.get_by_role("button", name="Approve plan", exact=True).click()
        page.get_by_role("button", name="Approve 4 changes", exact=True).wait_for()
        page.get_by_role("tab", name="Proposed changes").click()
        page.screenshot(path=str(out / "changes.png"), full_page=True)
        if args.frames:
            page.screenshot(path=str(args.frames / "03-proposals.png"))
        if args.crash_state:
            runs = request_json(args.url + "/api/runs")
            run = next(row for row in runs if row["stage"] == "awaiting_changes")
            command = [sys.executable, "-m", "workflow_agent", "--state", str(args.crash_state),
                       "--site", args.url, "advance", run["id"]]
            failed = subprocess.run([*command, "--approve", run["proposal_hash"], "--fault", "after_write"],
                                    capture_output=True, text=True, timeout=180)
            assert failed.returncode == 86, failed.stderr
            page.get_by_role("button", name="Refresh runs", exact=True).click()
            page.get_by_text("Applying changes", exact=True).first.wait_for()
            page.get_by_role("tab", name="Activity & models", exact=True).click()
            event = page.get_by_text("injected crash", exact=True)
            event.wait_for()
            if args.frames:
                event.scroll_into_view_if_needed()
                page.screenshot(path=str(args.frames / "04-crash.png"))
            subprocess.run(command, check=True, stdout=subprocess.DEVNULL, timeout=180)
            page.get_by_role("button", name="Refresh runs", exact=True).click()
        else:
            page.get_by_role("button", name="Approve 4 changes", exact=True).click()
        page.get_by_text("Done, with evidence.", exact=True).wait_for()
        page.get_by_role("tab", name="Execution plan", exact=True).click()
        page.screenshot(path=str(out / "console.png"), full_page=True)
        page.get_by_role("tab", name="Verified results", exact=True).click()
        assert page.get_by_text("INDEPENDENT STATE CHECK PASSED", exact=False).count() == 4
        page.screenshot(path=str(out / "verified.png"), full_page=True)
        if args.frames:
            page.locator(".run-heading").scroll_into_view_if_needed()
            page.screenshot(path=str(args.frames / "05-verified.png"))
            with page.expect_popup() as popup:
                page.get_by_role("link", name="Inspect record on website").first.click()
            site = popup.value
            site.wait_for_load_state()
            site.get_by_text("REQ-1041 · VERSION 2", exact=False).wait_for()
            site.screenshot(path=str(args.frames / "06-site.png"))
            site.close()
        page.get_by_role("tab", name="Activity & models", exact=True).click()
        assert page.locator(".event-role").count() == 5
        page.set_viewport_size({"width":390,"height":844})
        page.screenshot(path=str(out / "mobile.png"), full_page=True)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Mobile overflow"
        assert not errors, errors
        browser.close()
    (out / "qa.json").write_text(json.dumps({"page_errors": errors, "mode": args.mode, "desktop": [1600,1100], "mobile": [390,844],
        "checks": ["plan approval from console", "change approval via CLI for crash injection" if args.crash_state else "change approval from console",
                   "4 independently verified records", "5 traced inference steps", "no mobile document overflow"]},indent=2))
    print("Operator flow and screenshots verified")


if __name__ == "__main__":
    main()
