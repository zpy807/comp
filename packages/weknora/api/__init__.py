"""HTTP 路由挂载入口（按需 import 子模块，避免拉起整条依赖链）。"""

__all__ = [
    "mount_weknora_v1",
    "mount_model_routes",
    "mount_observability_routes",
    "mount_memory_routes",
    "mount_automation_routes",
]


def __getattr__(name: str):
    if name == "mount_weknora_v1":
        from weknora.api.v1_routes import mount_weknora_v1

        return mount_weknora_v1
    if name == "mount_model_routes":
        from weknora.api.model_routes import mount_model_routes

        return mount_model_routes
    if name == "mount_observability_routes":
        from weknora.api.observability_routes import mount_observability_routes

        return mount_observability_routes
    if name == "mount_memory_routes":
        from weknora.api.memory_routes import mount_memory_routes

        return mount_memory_routes
    if name == "mount_automation_routes":
        from weknora.api.automation_routes import mount_automation_routes

        return mount_automation_routes
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
