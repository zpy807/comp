# -*- coding: utf-8 -*-
"""内置问题分类：可空回落，禁止自定义编码。"""

from __future__ import annotations

import pytest

from common.models import resolve_builtin_check_type


def test_resolve_empty_defaults_to_vague():
    assert resolve_builtin_check_type("") == "vague"
    assert resolve_builtin_check_type(None) == "vague"
    assert resolve_builtin_check_type("  ") == "vague"


def test_resolve_known_codes():
    assert resolve_builtin_check_type("overlap") == "overlap"
    assert resolve_builtin_check_type("suspended") == "suspended"


def test_resolve_rejects_custom():
    with pytest.raises(ValueError, match="不支持的内置分类"):
        resolve_builtin_check_type("delay_handoff")
