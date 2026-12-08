"""语言相关的粗略 token 估算（对齐 Go tokens.go）。"""

from __future__ import annotations

from ragbase.chunker.types import LangChinese, LangEnglish, LangGerman, LangMixed

_CHARS_PER_TOKEN = {
    LangEnglish: 4.0,
    LangGerman: 4.5,
    LangChinese: 1.7,
    LangMixed: 3.0,
}


def ApproxTokenCount(s: str, lang: str) -> int:
    if not s:
        return 0
    return ApproxTokenCountFromRuneLen(len(s), lang)


def ApproxTokenCountFromRuneLen(rune_len: int, lang: str) -> int:
    if rune_len <= 0:
        return 0
    ratio = _CHARS_PER_TOKEN.get(lang, _CHARS_PER_TOKEN[LangMixed])
    approx = float(rune_len) / ratio
    if approx < 1:
        return 1
    return int(approx + 0.5)


def DetectLanguage(s: str) -> str:
    if not s:
        return LangMixed
    cjk = latin = umlaut = 0
    for r in s:
        if "\u4e00" <= r <= "\u9fff" or "\u3040" <= r <= "\u30ff" or "\uac00" <= r <= "\ud7af":
            cjk += 1
        elif _is_german_umlaut(r):
            umlaut += 1
            latin += 1
        elif ("a" <= r <= "z") or ("A" <= r <= "Z"):
            latin += 1
    total = cjk + latin
    if total == 0:
        return LangMixed
    cjk_ratio = cjk / total
    latin_ratio = latin / total
    if cjk_ratio >= 0.15 and latin_ratio >= 0.15:
        return LangMixed
    if cjk_ratio > 0.3:
        return LangChinese
    if umlaut > 0 or _has_german_words(s):
        return LangGerman
    return LangEnglish


def _is_german_umlaut(r: str) -> bool:
    return r in ("ä", "ö", "ü", "Ä", "Ö", "Ü", "ß")


def _has_german_words(s: str) -> bool:
    sample = s[:512] if len(s) > 512 else s
    lower = sample.lower()
    for w in (" der ", " die ", " das ", " und ", " ist ", " nicht ", " mit ", " auf "):
        if w in lower:
            return True
    return False


def CharsForTokenLimit(tokens: int, lang: str) -> int:
    if tokens <= 0:
        return 0
    ratio = _CHARS_PER_TOKEN.get(lang, _CHARS_PER_TOKEN[LangMixed])
    return int(float(tokens) * ratio * 0.9)
