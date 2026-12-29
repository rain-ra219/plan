"""Mount optional business APIs as a unit per feature before serving requests."""

import logging
from importlib import import_module

from fastapi import APIRouter

from . import catalog, tool_registry
from .workflow_registry import get_workflow_definition, load_entrypoint

logger = logging.getLogger(__name__)

# Only these code-reviewed routers can expose HTTP endpoints. The manifest itself
# cannot register routes or grant a department access.
FEATURES = {
    "products": ("", ("product_catalog:router", "product_archive:router")),
    "data": ("", ("routers.data:router",)),
    "mainImage": ("product-main-image", ("routers.product:router",)),
    "xhsReport": ("xhs-weekly-report", ("routers.xhs:router",)),
    "upload": ("lead-import", ("routers.workflows:upload_router",)),
    "intake": ("feishu-intake", ("routers.intake:router", "routers.feishu:router")),
}


def mount_features(app):
    installed = {m["id"] for m in tool_registry.registered_tools() if m["enabled"]}
    for key, (tool_id, routes) in FEATURES.items():
        try:
            if tool_id and tool_id not in installed:
                raise LookupError("tool not installed or disabled")
            if key not in catalog.ADMIN:
                for workflow in catalog.REGISTRY[key].workflows:
                    definition = get_workflow_definition(workflow)
                    if definition.tool_id != tool_id:
                        raise LookupError("unexpected workflow provider")
                    load_entrypoint(definition.entrypoint)
            group = APIRouter()
            for route in routes:
                module, attribute = route.split(":")
                group.include_router(getattr(import_module("." + module, __package__), attribute))
            app.include_router(group)
        except Exception:
            logger.exception("Optional feature unavailable: %s", key)
            catalog.unregister(key)
            if tool_id:
                tool_registry.UNAVAILABLE.add(tool_id)
