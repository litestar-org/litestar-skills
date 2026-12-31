"""Upstream contract verification for litestar-htmx."""

import inspect
import json
from pathlib import Path
from typing import Any, cast, get_args

import litestar.plugins.htmx as litestar_plugins_htmx
import litestar_htmx
import litestar_htmx.request as htmx_request
import litestar_htmx.response as htmx_response
import litestar_htmx.types as htmx_types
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

EXPECTED_EXPORTS = frozenset(
    {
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
)


def test_exports_and_plugin_reexports() -> None:
    """Verify public exports of litestar_htmx and legacy shim re-export coverage."""
    assert set(litestar_htmx.__all__) == EXPECTED_EXPORTS
    assert EXPECTED_EXPORTS.issubset(set(litestar_plugins_htmx.__all__))
    assert "_utils" in litestar_plugins_htmx.__all__


@pytest.mark.parametrize("symbol", sorted(EXPECTED_EXPORTS))
def test_plugin_reexport_identity(symbol: str) -> None:
    """Verify litestar.plugins.htmx compatibility re-exports point to litestar_htmx symbols."""
    assert getattr(litestar_plugins_htmx, symbol) is getattr(litestar_htmx, symbol)


def test_plugin_and_config_contract() -> None:
    """Verify HTMXConfig defaults and HTMXPlugin request-class handling."""
    default_config = HTMXConfig()
    assert default_config.set_request_class_globally is True

    plugin = HTMXPlugin()
    assert plugin.config == default_config
    app_config = plugin.on_app_init(AppConfig())
    assert set(app_config.signature_types) == {
        HTMXRequest,
        ClientRedirect,
        ClientRefresh,
        HTMXTemplate,
        HXLocation,
        HXStopPolling,
        PushUrl,
        ReplaceUrl,
        Reswap,
        Retarget,
        TriggerEvent,
    }
    assert cast("Any", Litestar(route_handlers=[], plugins=[plugin])).request_class is HTMXRequest

    class CustomRequest(HTMXRequest):
        """Custom HTMXRequest subclass."""

    preserved_app = Litestar(route_handlers=[], request_class=CustomRequest, plugins=[plugin])
    assert cast("Any", preserved_app).request_class is CustomRequest

    disabled_plugin = HTMXPlugin(config=HTMXConfig(set_request_class_globally=False))
    assert cast("Any", Litestar(route_handlers=[], plugins=[disabled_plugin])).request_class is Request


def test_request_details_and_header_parsing() -> None:
    """Verify HTMXDetails defaults, same-origin URL, prompt decoding, and bad JSON."""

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

    with TestClient(app=Litestar(route_handlers=[inspect_htmx], plugins=[HTMXPlugin()])) as client:
        assert client.get("/inspect").json() == {
            "is_htmx": False,
            "boosted": False,
            "current_url": None,
            "current_url_abs_path": None,
            "history_restore_request": False,
            "prompt": None,
            "target": None,
            "trigger": None,
            "trigger_name": None,
            "triggering_event": None,
        }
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
        assert cross_origin["current_url"] == "https://other.example/items"
        assert cross_origin["current_url_abs_path"] is None
        assert cross_origin["triggering_event"] is None


def test_response_helpers_and_signatures() -> None:
    """Verify helper signatures, status codes, headers, and bool push/replace serialization."""
    assert list(inspect.signature(TriggerEvent).parameters)[:4] == ["content", "name", "after", "params"]
    assert list(inspect.signature(HXLocation).parameters)[:8] == [
        "redirect_to",
        "source",
        "event",
        "target",
        "select",
        "swap",
        "hx_headers",
        "values",
    ]
    assert list(inspect.signature(HTMXTemplate).parameters)[:6] == [
        "push_url",
        "re_swap",
        "re_target",
        "trigger_event",
        "params",
        "after",
    ]
    assert issubclass(HTMXTemplate, Template)
    assert "replace_url" not in inspect.signature(HTMXTemplate).parameters
    assert "replace_url" in inspect.signature(ReplaceUrl).parameters
    assert "push_url" in inspect.signature(PushUrl).parameters

    assert HXStopPolling().status_code == 286
    assert ClientRefresh().headers["HX-Refresh"] == "true"

    redirect = ClientRedirect("/search?q=hello world")
    assert redirect.headers["HX-Redirect"] == "/search?q=hello%20world"
    assert "Location" not in redirect.headers

    assert PushUrl("ok", "/items").headers["HX-Push-Url"] == "/items"
    assert PushUrl("ok", False).headers["HX-Push-Url"] == "false"
    assert PushUrl("ok", True).headers["HX-Push-Url"] == "false"
    assert PushUrl("ok", "False").headers["HX-Push-Url"] == "false"
    assert ReplaceUrl("ok", "/items").headers["HX-Replace-Url"] == "/items"
    assert ReplaceUrl("ok", False).headers["HX-Replace-Url"] == "false"
    assert ReplaceUrl("ok", True).headers["HX-Replace-Url"] == "false"
    assert ReplaceUrl("ok", "False").headers["HX-Replace-Url"] == "false"
    assert Reswap("ok", "outerHTML").headers["HX-Reswap"] == "outerHTML"
    assert Retarget("ok", "#item-list").headers["HX-Retarget"] == "#item-list"

    assert json.loads(TriggerEvent("ok", "evt", after="receive", params={"id": 1}).headers["HX-Trigger"]) == {
        "evt": {"id": 1}
    }
    assert json.loads(TriggerEvent("ok", "evt", after="settle").headers["HX-Trigger-After-Settle"]) == {"evt": {}}
    assert json.loads(TriggerEvent("ok", "evt", after="swap").headers["HX-Trigger-After-Swap"]) == {"evt": {}}
    with pytest.raises(ImproperlyConfiguredException, match="invalid value for 'after' param"):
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
    assert json.loads(location.headers["HX-Location"]) == {
        "path": "/items",
        "source": "#create-item",
        "event": "submit",
        "target": "#content",
        "select": "#item-list",
        "swap": "innerHTML",
        "hx_headers": {"X-View": "compact"},
        "values": {"created": "true"},
    }


def test_htmx_template_and_navigation_routes() -> None:
    """Verify HTMXTemplate headers, required after param, and ClientRedirect/HXLocation routes."""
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
    assert template.headers["HX-Reswap"] == "outerHTML"
    assert template.headers["HX-Retarget"] == "#item-list"
    assert json.loads(template.headers["HX-Trigger"]) == {"itemsLoaded": {"count": 0}}
    assert HTMXTemplate(template_name="partials/item-list.html", push_url=True).headers["HX-Push-Url"] == "false"
    with pytest.raises(ImproperlyConfiguredException, match="invalid value for 'after' param"):
        HTMXTemplate(template_name="partials/item-list.html", trigger_event="itemsLoaded")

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


def test_types_headers_enum_and_submodule_exports() -> None:
    """Verify exported type aliases, TypedDict schemas, HTMXHeaders values, and submodule __all__."""
    assert issubclass(HTMXRequest, Request)
    assert set(get_args(EventAfterType)) == {"receive", "settle", "swap", None}
    assert set(get_args(PushUrlType)) == {str, bool}
    assert set(get_args(ReSwapMethod)) == {
        "innerHTML",
        "outerHTML",
        "beforebegin",
        "afterbegin",
        "beforeend",
        "afterend",
        "delete",
        "none",
        None,
    }
    assert LocationType.__required_keys__ == frozenset(
        {"path", "source", "event", "target", "select", "swap", "values", "hx_headers"}
    )
    assert TriggerEventType.__required_keys__ == frozenset({"name", "params", "after"})
    assert HtmxHeaderType.__optional_keys__ == frozenset(
        {"location", "redirect", "refresh", "push_url", "replace_url", "re_swap", "re_target", "trigger_event"}
    )
    assert {name: member.value for name, member in HTMXHeaders.__members__.items()} == {
        "REQUEST": "HX-Request",
        "BOOSTED": "HX-Boosted",
        "CURRENT_URL": "HX-Current-URL",
        "HISTORY_RESTORE_REQUEST": "HX-History-Restore-Request",
        "PROMPT": "HX-Prompt",
        "TARGET": "HX-Target",
        "TRIGGER_ID": "HX-Trigger",
        "TRIGGER_NAME": "HX-Trigger-Name",
        "TRIGGERING_EVENT": "Triggering-Event",
        "REDIRECT": "HX-Redirect",
        "REFRESH": "HX-Refresh",
        "PUSH_URL": "HX-Push-Url",
        "REPLACE_URL": "HX-Replace-Url",
        "RE_SWAP": "HX-Reswap",
        "RE_TARGET": "HX-Retarget",
        "LOCATION": "HX-Location",
        "TRIGGER_EVENT": "HX-Trigger",
        "TRIGGER_AFTER_SETTLE": "HX-Trigger-After-Settle",
        "TRIGGER_AFTER_SWAP": "HX-Trigger-After-Swap",
    }
    assert set(htmx_request.__all__) == {"HTMXDetails", "HTMXHeaders", "HTMXRequest"}
    assert set(htmx_types.__all__) == {
        "EventAfterType",
        "HtmxHeaderType",
        "LocationType",
        "PushUrlType",
        "ReSwapMethod",
        "TriggerEventType",
    }
    assert set(htmx_response.__all__) == {
        "ClientRedirect",
        "ClientRefresh",
        "HTMXTemplate",
        "HXLocation",
        "HXStopPolling",
        "PushUrl",
        "ReplaceUrl",
        "Reswap",
        "Retarget",
        "TriggerEvent",
    }


def test_vite_template_integration(tmp_path: Path) -> None:
    """Verify litestar-vite template/htmx mode and Jinja globals alongside HTMXPlugin."""
    assert render_fragment is vite_fragment
    htmx_alias_config = ViteConfig(mode="htmx")
    assert htmx_alias_config.mode == "template"
    assert htmx_alias_config.serves_own_html is True

    template_dir = tmp_path / "templates"
    resource_dir = tmp_path / "resources"
    template_dir.mkdir(parents=True)
    resource_dir.mkdir(parents=True)

    vite = VitePlugin(config=ViteConfig(mode="template", paths=PathConfig(root=tmp_path, resource_dir="resources")))
    templates = TemplateConfig(directory=template_dir, engine=JinjaTemplateEngine)
    app = Litestar(route_handlers=[], plugins=[vite, HTMXPlugin()], template_config=templates)
    assert cast("Any", app).request_class is HTMXRequest
    assert {"vite_hmr", "vite", "vite_static", "vite_routes", "vite_fragment"} <= set(
        templates.engine_instance.engine.globals
    )
    comp_resp = ComponentResponse("components/Card.tsx", props={"id": 1}, mode="static")
    assert (comp_resp.component, comp_resp.props, comp_resp.mode) == ("components/Card.tsx", {"id": 1}, "static")
