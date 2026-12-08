from ragbase.services.util import expand_search_queries, tokenize


def test_chinese_tokenize_shares_entity_terms():
    q = set(tokenize("装备保障部的职责"))
    d = set(tokenize("装备保障部 调配处 装备调配计划拟制"))
    # 字与二元组应对上专名片段（整句不再粘成一个词）
    assert {"装", "备", "保", "障", "部"} <= q
    assert {"装", "备", "保", "障", "部"} <= d
    assert "装备" in q & d
    assert "保障" in q & d
    assert len(q & d) >= 5


def test_expand_search_queries_strips_duty_suffix():
    variants = expand_search_queries("装备保障部的职责")
    assert variants[0] == "装备保障部的职责"
    assert "装备保障部" in variants
