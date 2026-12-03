"""Registered website adapters. Only the browser adapter performs the live demo."""

import json
import os
from typing import Any, Self

from .contracts import digest
from .models import local_endpoint, request_json
from .site import ticket


class HttpTools:
    transport = "http-fixture"

    def __init__(self, base: str, key: bytes):
        self.base, self.key = local_endpoint(base), key

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: Any) -> None:
        pass

    def inventory(self) -> dict[str, list[dict[str, Any]]]:
        return request_json(self.base + "/api/site/records")

    def observe(self, kind: str, rid: str) -> dict[str, Any]:
        return request_json(self.base + f"/api/site/records/{kind}/{rid}")

    def receipt(self, op: str) -> dict[str, Any] | None:
        return request_json(self.base + f"/api/site/receipts/{op}")["receipt"]

    def write(self, payload: dict[str, Any]) -> dict[str, Any]:
        return request_json(self.base + "/api/site/write", {"payload": payload, "signature": ticket(self.key, payload)})

    def verify(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        # Read the authoritative app state independently of model output/browser success.
        record = request_json(self.base + f"/api/site/records/{kind}/{payload['record_id']}")
        receipt = self.receipt(payload["operation_id"])
        passed = bool(receipt and receipt["payload_hash"] == digest(payload)
            and record["version"] == payload["expected_version"] + 1
            and all(record.get(k) == v for k, v in payload["changes"].items()))
        if not passed:
            raise ValueError("Independent final-state verification failed")
        return {"record_id": record["id"], "version": record["version"], "passed": True,
                "state": record, "receipt": receipt}


class BrowserTools(HttpTools):
    transport = "playwright"

    def __enter__(self) -> Self:
        from playwright.sync_api import sync_playwright

        self.pw = sync_playwright().start()
        executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
        self.browser = self.pw.chromium.launch(headless=True, executable_path=executable)
        self.context = self.browser.new_context(viewport={"width": 1440, "height": 1000})
        self.page = self.context.new_page()
        self.page.set_default_timeout(15000)
        self.page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(self.base + "/") else route.abort())
        return self

    def __exit__(self, *args: Any) -> None:
        self.context.close()
        self.browser.close()
        self.pw.stop()

    def inventory(self) -> dict[str, list[dict[str, Any]]]:
        self.page.goto(self.base + "/site")
        return json.loads(self.page.locator("#inventory-data").text_content() or "{}")

    def observe(self, kind: str, rid: str) -> dict[str, Any]:
        self.page.goto(self.base + f"/site/{kind}/{rid}")
        return json.loads(self.page.locator("#record-data").text_content() or "{}")

    def write(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.page.goto(self.base + f"/site/{payload['kind']}/{payload['record_id']}")
        for field, value in payload["changes"].items():
            self.page.locator(f'[data-field="{field}"]').fill(value)
        self.page.locator("#write-metadata").evaluate("(el, value) => el.value = JSON.stringify(value)",
            {"payload": payload, "signature": ticket(self.key, payload)})
        self.page.get_by_role("button", name="Save reviewed changes", exact=True).click()
        self.page.locator("#write-result[data-state='done']").wait_for()
        result = json.loads(self.page.locator("#write-result").text_content() or "{}")
        if "error" in result:
            raise ValueError(result["error"])
        return result
