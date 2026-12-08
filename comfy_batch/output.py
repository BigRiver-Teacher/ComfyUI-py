"""输出文件命名与图片取回。"""
from __future__ import annotations

import os
import shutil
import urllib.parse
import urllib.request
from typing import Dict, Optional, Set


def unique_path(out_dir: str, seed: int, filename: str,
                reserved: Optional[Set[str]] = None) -> str:
    """生成 <seed>.<ext>；重名时追加全角括号序号。"""
    reserved = reserved if reserved is not None else set()
    ext = os.path.splitext(filename)[1] or ".png"
    if not ext.startswith("."):
        ext = "." + ext
    stem = str(seed)
    candidate = os.path.join(out_dir, stem + ext)
    index = 1
    while os.path.exists(candidate) or os.path.abspath(candidate) in reserved:
        candidate = os.path.join(out_dir, "%s（%d）%s" % (stem, index, ext))
        index += 1
    return candidate


def download_image(base_url: str, img: Dict[str, object], dest: str,
                   timeout: int = 120) -> str:
    params = urllib.parse.urlencode({
        "filename": img.get("filename", ""),
        "subfolder": img.get("subfolder", ""),
        "type": img.get("type", "output"),
    })
    url = base_url.rstrip("/") + "/view?" + params
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".part"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            with open(tmp, "wb") as f:
                shutil.copyfileobj(response, f)
        os.replace(tmp, dest)
    except Exception:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise
    return dest
