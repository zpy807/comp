"""Agent 配置/能力错误。"""


class ConfigError(RuntimeError):
    """配置超出 Scope A，或必需能力未启用。不会静默伪装成功。"""
