"""Loopback-only operator console and synthetic website."""

import html
import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .contracts import Decision
from .engine import Engine
from .site import Site
from .store import Store

WEB = Path(__file__).parent / "web"


class CreateRun(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: str = Field(min_length=1, max_length=2000)
    mode: str = "fixture"
    transport: str = "playwright"
    strategy: str = "routed"


class Write(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payload: dict[str, Any]
    signature: str


def safe_json(value: Any) -> str:
    return json.dumps(value).replace("<", "\\u003c")


def create_app(directory: str, port: int = 8765, default_mode: str = "fixture") -> FastAPI:
    app = FastAPI(title="Local Workflow Agent", docs_url=None, redoc_url=None)
    store = Store(directory)
    site = Site(store.directory, store.key)
    base = f"http://127.0.0.1:{port}"

    @app.middleware("http")
    async def local_boundary(request: Request, call_next: Any) -> Any:
        host = request.headers.get("host", "")
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}", "testserver"):
            return JSONResponse({"error": "Loopback host required"}, status_code=403)
        origin = request.headers.get("origin")
        if request.method != "GET" and origin and origin not in (base, f"http://localhost:{port}"):
            return JSONResponse({"error": "Cross-origin mutation denied"}, status_code=403)
        if request.method != "GET" and request.url.path.startswith("/api/runs") and request.headers.get("x-workflow-client") != "operator-console":
            return JSONResponse({"error": "Operator client header required"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ValueError)
    async def value_error(request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse({"error": str(exc)}, status_code=409)

    app.mount("/assets", StaticFiles(directory=WEB), name="assets")

    @app.get("/")
    def console() -> FileResponse:
        return FileResponse(WEB / "index.html")

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "default_mode": default_mode, "version": "0.1.0", "local_only": True}

    @app.get("/api/runs")
    def runs() -> list[dict[str, Any]]:
        return store.list_runs()

    @app.post("/api/runs")
    def new_run(body: CreateRun) -> dict[str, Any]:
        engine = Engine(directory, base)
        try:
            return engine.create(body.task, body.mode, body.transport, body.strategy)
        finally:
            engine.close()

    @app.get("/api/runs/{rid}")
    def run(rid: str) -> dict[str, Any]:
        result = store.get(rid)
        result["events"] = store.events(rid)
        return result

    @app.post("/api/runs/{rid}/advance")
    def advance(rid: str, body: Decision | None = None) -> dict[str, Any]:
        engine = Engine(directory, base)
        try:
            return engine.advance(rid, body)
        finally:
            engine.close()

    @app.get("/api/site/records")
    def records() -> dict[str, Any]:
        return {kind: site.records(kind) for kind in ("requests", "catalog")}

    @app.get("/api/site/records/{kind}/{rid}")
    def record(kind: str, rid: str) -> dict[str, Any]:
        return site.get(kind, rid)

    @app.get("/api/site/receipts/{op}")
    def receipt(op: str) -> dict[str, Any]:
        return {"receipt": site.receipt(op)}

    @app.post("/api/site/write")
    def write(body: Write) -> dict[str, Any]:
        return site.apply(body.payload, body.signature)

    def shell(title: str, content: str) -> HTMLResponse:
        return HTMLResponse(f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)} · Northstar</title><link rel="stylesheet" href="/assets/style.css"><body class="site-body"><header class="site-header"><a href="/site" class="brand">✳ Northstar <span>Operations</span></a><a href="/">Agent Studio</a></header><main class="site-main">{content}</main></body></html>')

    @app.get("/site")
    def site_index() -> HTMLResponse:
        inventory = records()
        sections = ""
        for kind, items in inventory.items():
            rows = "".join(f'<a class="record-row" href="/site/{kind}/{html.escape(r["id"])}"><code>{r["id"]}</code><strong>{html.escape(r["name"])}</strong><span class="tag">{r["status"]}</span><span>v{r["version"]}</span></a>' for r in items)
            sections += f'<section class="site-section"><h2>{kind.title()}</h2>{rows}</section>'
        return shell("Business workspace", '<span class="eyebrow">SYNTHETIC BUSINESS WORKSPACE</span><h1>Today’s operations.</h1><p class="lede">Service requests and catalog records. Every saved change has a version and a durable receipt.</p>' + sections + f'<script type="application/json" id="inventory-data">{safe_json(inventory)}</script>')

    @app.get("/site/{kind}/{rid}")
    def site_record(kind: str, rid: str) -> HTMLResponse:
        r = site.get(kind, rid)
        fields = ("name", "status", "draft") if kind == "catalog" else ("status", "draft")
        form = "".join(f'<label>{field.title()}<textarea data-field="{field}" rows="{4 if field == "draft" else 1}">{html.escape(r[field])}</textarea></label>' for field in fields)
        content = f'''<a class="back" href="/site">Back to workspace</a><div class="site-title"><div><span class="eyebrow">{html.escape(rid)} · VERSION {r['version']}</span><h1>{html.escape(r['name'])}</h1></div><span class="tag">{r['status']}</span></div><div class="site-record-grid"><section class="site-section"><h2>Source record</h2><p class="source-text">{html.escape(r['text']) or 'No description supplied.'}</p><p class="muted">Fictional data · Northstar service area: postcodes starting with 10. Other areas require operator review.</p></section><section class="site-section"><h2>Review changes</h2><p class="muted">The agent fills these fields only after operator approval.</p><form id="record-form">{form}<input type="hidden" id="write-metadata"><button class="primary" type="submit">Save reviewed changes</button></form><pre id="write-result" aria-live="polite"></pre></section></div><script type="application/json" id="record-data">{safe_json(r)}</script><script src="/assets/site.js"></script>'''
        return shell(rid, content)

    return app


def serve(directory: str, port: int, mode: str) -> None:
    import uvicorn

    os.environ.setdefault("LANGGRAPH_STRICT_MSGPACK", "true")
    uvicorn.run(create_app(directory, port, mode), host="127.0.0.1", port=port, log_level="warning")
