"""用户输入路径的清洗与规范化。"""
from __future__ import annotations

import os
import re

INVISIBLE_CHARS = "\ufeff\u200b\u200c\u200d\u2060"
DRIVE_PREFIX = re.compile(r"^[/\\]([A-Za-z]:[/\\].*)$")


def clean_path(value) -> str:
    """去掉首尾空白和复制粘贴常见的不可见字符。"""
    text = str(value or "")
    for char in INVISIBLE_CHARS:
        text = text.replace(char, "")
    text = text.strip()
    match = DRIVE_PREFIX.match(text)
    if match:
        text = match.group(1)
    return text


def normalize_path(value, base: str = None) -> str:
    """清洗后转为绝对路径；空值返回空字符串。"""
    text = clean_path(value)
    if not text:
        return ""
    text = os.path.expanduser(text)
    if not os.path.isabs(text):
        text = os.path.join(base or os.getcwd(), text)
    return os.path.abspath(text)
