"""对照 types/placeholder.go：RenderPromptPlaceholders。"""

from __future__ import annotations

from datetime import date, timedelta


def render_prompt_placeholders(template: str, vals: dict[str, str] | None = None) -> str:
    """替换 {{key}}；未提供的 current_time / current_week / yesterday 自动填。"""
    if not template:
        return ""
    values = dict(vals or {})
    today = date.today()

    def auto_fill(key: str, value: str) -> None:
        if key not in values and ("{{" + key + "}}") in template:
            values[key] = value

    auto_fill("current_time", today.isoformat())
    auto_fill("current_week", today.strftime("%A"))
    auto_fill("yesterday", (today - timedelta(days=1)).isoformat())

    result = template
    for key, value in values.items():
        placeholder = "{{" + key + "}}"
        if placeholder in result:
            result = result.replace(placeholder, value)
    return result
