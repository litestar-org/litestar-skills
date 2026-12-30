"""Upstream contract verification for litestar-htmx."""

import inspect
import json
from pathlib import Path
from typing import Any, cast, get_args

import litestar.plugins.htmx as litestar_plugins_htmx
import litestar_htmx
import pytest
from litestar import Litestar, Request, get
from litestar.config.app import AppConfig
from litestar.exceptions import ImproperlyConfiguredException
from litestar.plugins.jinja import JinjaTemplateEngine
from litestar.response import Template
from litestar.template.config import TemplateConfig
from litestar.testing import TestClient
from litestar_htmx import (
    ClientRedirect,
    ClientRefresh,
    EventAfterType,
    HTMXConfig,
    HTMXDetails,
    HTMXHeaders,
    HtmxHeaderType,
    HTMXPlugin,
    HTMXRequest,
    HTMXTemplate,
    HXLocation,
    HXStopPolling,
    LocationType,
    PushUrl,
    PushUrlType,
    ReplaceUrl,
    Reswap,
    ReSwapMethod,
    Retarget,
    TriggerEvent,
    TriggerEventType,
)
from litestar_vite import ComponentResponse, PathConfig, ViteConfig, VitePlugin, render_fragment
from litestar_vite.fragments import vite_fragment


def test_exports_and_plugin_config() -> None:
    """Verify public exports, HTMXConfig defaults, and HTMXPlugin request-class handling."""
    expected_exports = {
        "ClientRedirect",
        "ClientRefresh",
        "EventAfterType",
        "HTMXConfig",
        "HTMXDetails",
        "HTMXHeaders",
        "HTMXPlugin",
        "HTMXRequest",
        "HTMXTemplate",
        "HXLocation",
        "HXStopPolling",
        "HtmxHeaderType",
        "LocationType",
        "PushUrl",
        "PushUrlType",
        "ReSwapMethod",
        "ReplaceUrl",
        "Reswap",
        "Retarget",
        "TriggerEvent",
        "TriggerEventType",
    }
    assert set(litestar_htmx.__all__) == expected_exports
    assert expected_exports.issubset(set(litestar_plugins_htmx.__all__))

    plugin = HTMXPlugin()
    assert plugin.config == HTMXConfig(set_request_class_globally=True)
    app_config = plugin.on_app_init(AppConfig())
    assert len(app_config.signature_types) == 11
    assert cast("Any", Litestar(route_handlers=[], plugins=[plugin])).request_class is HTMXRequest

    class CustomRequest(HTMXRequest):
        """Custom HTMXRequest subclass."""

    preserved_app = Litestar(route_handlers=[], request_class=CustomRequest, plugins=[plugin])
    assert cast("Any", preserved_app).request_class is CustomRequest

    disabled_plugin = HTMXPlugin(config=HTMXConfig(set_request_class_globally=False))
    assert cast("Any", Litestar(route_handlers=[], plugins=[disabled_plugin])).request_class is Request


def test_request_details_and_header_parsing() -> None:
    """Verify HTMXDetails properties including same-origin URL, prompt decoding, and bad JSON."""

    @get("/inspect")
    async def inspect_htmx(request: HTMXRequest) -> dict[str, Any]:
        assert isinstance(request.htmx, HTMXDetails)
        return {
            "is_htmx": bool(request.htmx),
            "boosted": request.htmx.boosted,
            "current_url": request.htmx.current_url,
            "current_url_abs_path": request.htmx.current_url_abs_path,
            "history_restore_request": request.htmx.history_restore_request,
            "prompt": request.htmx.prompt,
            "target": request.htmx.target,
            "trigger": request.htmx.trigger,
            "trigger_name": request.htmx.trigger_name,
            "triggering_event": request.htmx.triggering_event,
        }

    app = Litestar(route_handlers=[inspect_htmx], plugins=[HTMXPlugin()])
    with TestClient(app=app) as client:
        assert client.get("/inspect").json()["is_htmx"] is False
        same_origin = client.get(
            "/inspect",
            headers={
                "HX-Request": "true",
                "HX-Boosted": "true",
                "HX-Current-URL": "http://testserver.local/items?page=2#top",
                "HX-History-Restore-Request": "true",
                "HX-Prompt": "hello%20world",
                "HX-Prompt-URI-AutoEncoded": "true",
                "HX-Target": "item-list",
                "HX-Trigger": "load-btn",
                "HX-Trigger-Name": "load",
                "Triggering-Event": '{"type":"click","detail":{"id":7}}',
            },
        ).json()
        assert same_origin == {
            "is_htmx": True,
            "boosted": True,
            "current_url": "http://testserver.local/items?page=2#top",
            "current_url_abs_path": "/items?page=2#top",
            "history_restore_request": True,
            "prompt": "hello world",
            "target": "item-list",
            "trigger": "load-btn",
            "trigger_name": "load",
            "triggering_event": {"type": "click", "detail": {"id": 7}},
        }
        cross_origin = client.get(
            "/inspect",
            headers={
                "HX-Request": "true",
                "HX-Current-URL": "https://other.example/items",
                "Triggering-Event": "{invalid-json",
            },
        ).json()
        assert cross_origin["current_url_abs_path"] is None
        assert cross_origin["triggering_event"] is None


def test_response_helpers_and_types() -> None:
    """Verify helper status codes, headers, bool push/replace serialization, and type aliases."""
    assert issubclass(HTMXTemplate, Template)
    assert "replace_url" not in inspect.signature(HTMXTemplate).parameters
    assert HXStopPolling().status_code == 286
    assert ClientRefresh().headers["HX-Refresh"] == "true"

    redirect = ClientRedirect("/search?q=hello world")
    assert redirect.headers["HX-Redirect"] == "/search?q=hello%20world"
    assert "Location" not in redirect.headers

    assert PushUrl("ok", "/items").headers["HX-Push-Url"] == "/items"
    assert PushUrl("ok", True).headers["HX-Push-Url"] == "false"
    assert ReplaceUrl("ok", "/items").headers["HX-Replace-Url"] == "/items"
    assert ReplaceUrl("ok", True).headers["HX-Replace-Url"] == "false"
    assert Reswap("ok", "outerHTML").headers["HX-Reswap"] == "outerHTML"
    assert Retarget("ok", "#item-list").headers["HX-Retarget"] == "#item-list"

    assert json.loads(TriggerEvent("ok", "evt", after="receive", params={"id": 1}).headers["HX-Trigger"]) == {
        "evt": {"id": 1}
    }
    assert json.loads(TriggerEvent("ok", "evt", after="settle").headers["HX-Trigger-After-Settle"]) == {"evt": {}}
    assert json.loads(TriggerEvent("ok", "evt", after="swap").headers["HX-Trigger-After-Swap"]) == {"evt": {}}
    with pytest.raises(ImproperlyConfiguredException):
        TriggerEvent("ok", "badEvent", after=None)

    location = HXLocation(
        redirect_to="/items",
        source="#create-item",
        event="submit",
        target="#content",
        select="#item-list",
        swap="innerHTML",
        hx_headers={"X-View": "compact"},
        values={"created": "true"},
    )
    assert "Location" not in location.headers
    assert json.loads(location.headers["HX-Location"])["select"] == "#item-list"

    @get("/client-redirect")
    async def client_redirect_route() -> ClientRedirect:
        return ClientRedirect("/login?next=/items")

    @get("/hx-location")
    async def hx_location_route() -> HXLocation:
        return HXLocation("/items", target="#content", select="#item-list")

    with TestClient(
        app=Litestar(route_handlers=[client_redirect_route, hx_location_route], plugins=[HTMXPlugin()])
    ) as client:
        redirect_resp = client.get("/client-redirect", follow_redirects=False)
        assert redirect_resp.status_code == 200
        assert redirect_resp.headers["hx-redirect"] == "/login?next=/items"
        location_resp = client.get("/hx-location", follow_redirects=False)
        assert location_resp.status_code == 200
        assert json.loads(location_resp.headers["hx-location"]) == {
            "path": "/items",
            "target": "#content",
            "select": "#item-list",
        }

    template = HTMXTemplate(
        template_name="partials/item-list.html",
        context={"items": []},
        push_url=False,
        re_swap="outerHTML",
        re_target="#item-list",
        trigger_event="itemsLoaded",
        params={"count": 0},
        after="receive",
    )
    assert template.headers["HX-Push-Url"] == "false"
    assert json.loads(template.headers["HX-Trigger"]) == {"itemsLoaded": {"count": 0}}
    with pytest.raises(ImproperlyConfiguredException):
        HTMXTemplate(template_name="partials/item-list.html", trigger_event="itemsLoaded")

    assert set(get_args(EventAfterType)) == {"receive", "settle", "swap", None}
    assert set(get_args(PushUrlType)) == {str, bool}
    assert "outerHTML" in get_args(ReSwapMethod)
    assert "path" in LocationType.__required_keys__
    assert "name" in TriggerEventType.__required_keys__
    assert "replace_url" in HtmxHeaderType.__optional_keys__
    assert HTMXHeaders.REQUEST.value == "HX-Request"
    assert HTMXHeaders.LOCATION.value == "HX-Location"


def test_vite_template_integration(tmp_path: Path) -> None:
    """Verify litestar-vite template/htmx mode and Jinja globals alongside HTMXPlugin."""
    assert render_fragment is vite_fragment
    assert ViteConfig(mode="htmx").mode == "template"

    template_dir = tmp_path / "templates"
    resource_dir = tmp_path / "resources"
    template_dir.mkdir(parents=True)
    resource_dir.mkdir(parents=True)

    vite = VitePlugin(
        config=ViteConfig(
            mode="template",
            paths=PathConfig(root=tmp_path, resource_dir="resources"),
        )
    )
    templates = TemplateConfig(directory=template_dir, engine=JinjaTemplateEngine)
    app = Litestar(route_handlers=[], plugins=[vite, HTMXPlugin()], template_config=templates)
    assert cast("Any", app).request_class is HTMXRequest
    for callable_name in ("vite_hmr", "vite", "vite_static", "vite_routes", "vite_fragment"):
        assert callable_name in templates.engine_instance.engine.globals
    assert ComponentResponse("components/Card.tsx", props={"id": 1}, mode="static").component == "components/Card.tsx"
