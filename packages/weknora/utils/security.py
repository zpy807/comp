"""对照 WeKnora internal/utils/security.go：输入校验。"""

from __future__ import annotations

import re

_XSS_PATTERNS = [
    re.compile(r"(?i)<script[^>]*>.*?</script>", re.DOTALL),
    re.compile(r"(?i)<iframe[^>]*>.*?</iframe>", re.DOTALL),
    re.compile(r"(?i)<object[^>]*>.*?</object>", re.DOTALL),
    re.compile(r"(?i)<embed[^>]*>.*?</embed>", re.DOTALL),
    re.compile(r"(?i)<embed[^>]*>"),
    re.compile(r"(?i)<form[^>]*>.*?</form>", re.DOTALL),
    re.compile(r"(?i)<input[^>]*>"),
    re.compile(r"(?i)<button[^>]*>.*?</button>", re.DOTALL),
    re.compile(r"(?i)javascript:"),
    re.compile(r"(?i)vbscript:"),
    re.compile(r"(?i)onload\s*="),
    re.compile(r"(?i)onerror\s*="),
    re.compile(r"(?i)onclick\s*="),
    re.compile(r"(?i)onmouseover\s*="),
    re.compile(r"(?i)onfocus\s*="),
    re.compile(r"(?i)onblur\s*="),
]


def ValidateInputSyntax(input_text: str) -> tuple[str, bool]:
    """对照 ValidateInputSyntax：控制字符 + UTF-8，不做 XSS。"""
    text = input_text if isinstance(input_text, str) else str(input_text or "")
    for ch in text:
        code = ord(ch)
        if code < 32 and code not in (9, 10, 13):
            return "", False
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return "", False
    return text.strip(), True


def ValidateInput(input_text: str) -> tuple[str, bool]:
    """对照 ValidateInput：语法 + XSS 模式。"""
    validated, ok = ValidateInputSyntax(input_text)
    if not ok:
        return "", False
    raw = input_text if isinstance(input_text, str) else str(input_text or "")
    for pattern in _XSS_PATTERNS:
        if pattern.search(raw):
            return "", False
    return validated, True
