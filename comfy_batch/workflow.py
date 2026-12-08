"""工作流只读扫描、种子位置识别与 UI→API 忠实转换。

本模块不会写回工作流文件。所有返回结构都可 JSON 序列化。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from .paths import normalize_path

SEED_INPUT_NAMES = {
    "seed", "noise_seed", "random_seed", "seed_value", "start_seed", "seed_start"
}
LINK_TYPES = {
    "MODEL", "CLIP", "VAE", "CONDITIONING", "LATENT", "IMAGE", "MASK",
    "CONTROL_NET", "TIMESTEP", "SIGMAS", "GUIDER", "SAMPLER", "NOISE",
}
OUTPUT_HINTS = ("save", "preview", "output")

KNOWN_WIDGET_ORDER = {
    "KSampler": [
        "seed", "__control_after_generate__", "steps", "cfg",
        "sampler_name", "scheduler", "denoise",
    ],
    "RandomNoise": ["noise_seed", "__control_after_generate__"],
    "EmptyLatentImage": ["width", "height", "batch_size"],
    "VAELoader": ["vae_name"],
    "UNETLoader": ["unet_name", "weight_dtype"],
    "CLIPLoader": ["clip_name", "type", "device"],
    "LatentUpscale": ["upscale_method", "width", "height", "crop"],
    "LoraLoader": ["lora_name", "strength_model", "strength_clip"],
    "SaveImage": ["filename_prefix"],
}


@dataclass
class SeedLocation:
    node_id: str
    node_type: str
    title: str
    input_name: str
    current_value: Any
    mode: int
    active: bool
    reachable: bool
    source: str
    control_after_generate: Optional[str] = None


@dataclass
class ScanReport:
    format: str
    path: str
    sha256: str
    nodes_total: int
    seed_locations: List[SeedLocation] = field(default_factory=list)
    blockers: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    api_prompt: Optional[Dict[str, Any]] = None

    @property
    def ok(self) -> bool:
        return not self.blockers

    def to_dict(self, include_prompt: bool = False) -> Dict[str, Any]:
        data = asdict(self)
        if not include_prompt:
            data.pop("api_prompt", None)
        for item in data.get("seed_locations", []):
            item["current_value_text"] = str(item.get("current_value"))
        data["ok"] = self.ok
        data["seed_count"] = len(self.seed_locations)
        return data


def is_seed_name(name: str) -> bool:
    lowered = str(name).lower()
    return lowered in SEED_INPUT_NAMES or lowered.endswith("_seed")


def is_output_node(class_type: str) -> bool:
    lowered = str(class_type).lower()
    return any(hint in lowered for hint in OUTPUT_HINTS)


def load_workflow(path: str) -> Tuple[Dict[str, Any], str]:
    path = normalize_path(path)
    with open(path, "rb") as f:
        raw = f.read()
    sha = hashlib.sha256(raw).hexdigest()
    return json.loads(raw.decode("utf-8")), sha


def detect_format(doc: Dict[str, Any]) -> str:
    if isinstance(doc.get("nodes"), list):
        return "ui"
    if isinstance(doc, dict) and doc and all(
        isinstance(v, dict) and "class_type" in v for v in doc.values()
    ):
        return "api"
    raise ValueError("无法识别工作流格式：既不是 UI 格式也不是 API 格式")


def _ui_graph(doc: Dict[str, Any]):
    nodes = {str(n["id"]): n for n in doc["nodes"]}
    links = {}
    for item in doc.get("links", []):
        lid = int(item[0])
        links[lid] = {
            "origin": str(item[1]),
            "origin_slot": int(item[2]),
            "target": str(item[3]),
            "target_slot": int(item[4]),
            "type": item[5],
        }
    incoming = {}
    for lid, link in links.items():
        incoming[(link["target"], link["target_slot"])] = lid
    return nodes, links, incoming


def _ui_reachable(nodes, links) -> Set[str]:
    upstream = {}
    for link in links.values():
        upstream.setdefault(link["target"], []).append(link["origin"])
    seen = {nid for nid, node in nodes.items() if is_output_node(node.get("type", ""))}
    stack = list(seen)
    while stack:
        nid = stack.pop()
        for src in upstream.get(nid, []):
            if src not in seen:
                seen.add(src)
                stack.append(src)
    return seen


def _api_reachable(prompt: Dict[str, Any]) -> Set[str]:
    # dependencies[当前节点] = 它依赖的上游节点；从输出节点反向遍历即可得到可达节点。
    dependencies = {}
    for nid, node in prompt.items():
        inputs = node.get("inputs", {})
        for value in inputs.values():
            if isinstance(value, list) and len(value) == 2 and isinstance(value[1], int):
                dependencies.setdefault(str(nid), []).append(str(value[0]))
    seen = {nid for nid, node in prompt.items() if is_output_node(node.get("class_type", ""))}
    stack = list(seen)
    while stack:
        nid = stack.pop()
        for src in dependencies.get(nid, []):
            if src not in seen:
                seen.add(src)
                stack.append(src)
    return seen


def _spec_input_names(class_type: str, object_info: Optional[Dict[str, Any]]) -> List[str]:
    if not object_info or class_type not in object_info:
        return []
    spec = object_info[class_type].get("input", {})
    names: List[str] = []
    for group in ("required", "optional"):
        for key, meta in (spec.get(group) or {}).items():
            type_name = meta[0] if isinstance(meta, (list, tuple)) and meta else None
            if isinstance(type_name, str) and type_name in LINK_TYPES:
                continue
            names.append(key)
            options = meta[1] if isinstance(meta, (list, tuple)) and len(meta) > 1 and isinstance(meta[1], dict) else {}
            if options.get("control_after_generate"):
                names.append("__control_after_generate__")
    return names


def _widget_values_to_named(class_type: str, values: List[Any], object_info: Optional[Dict[str, Any]]):
    names = _spec_input_names(class_type, object_info)
    if not names or len(names) != len(values):
        names = KNOWN_WIDGET_ORDER.get(class_type, [])
    if not names or len(names) != len(values):
        return None
    control = None
    named = {}
    for name, value in zip(names, values):
        if name == "__control_after_generate__":
            control = value
            continue
        named[name] = value
    return named, control


def _seed_entries_from_named(named: Dict[str, Any], control: Optional[str], source: str):
    entries = []
    for key, value in named.items():
        if is_seed_name(key):
            entries.append((key, value, control, source))
    return entries


def find_seed_locations(doc: Dict[str, Any], fmt: str, object_info=None) -> List[SeedLocation]:
    locations: List[SeedLocation] = []
    if fmt == "ui":
        nodes, links, _ = _ui_graph(doc)
        reachable = _ui_reachable(nodes, links)
        for nid, node in nodes.items():
            named = node.get("widgets_values_named")
            control = None
            source = "named_widget"
            if isinstance(named, dict):
                control = named.get("control_after_generate")
            else:
                mapped = _widget_values_to_named(
                    node.get("type", ""), node.get("widgets_values") or [], object_info
                )
                if not mapped:
                    continue
                named, control = mapped
                source = "widget_index"
            for name, value, ctl, src in _seed_entries_from_named(named, control, source):
                mode = int(node.get("mode", 0))
                locations.append(SeedLocation(
                    node_id=nid,
                    node_type=str(node.get("type", "")),
                    title=str(node.get("title") or node.get("properties", {}).get("Node name for S&R") or ""),
                    input_name=name,
                    current_value=value,
                    mode=mode,
                    active=mode not in (2, 4),
                    reachable=nid in reachable,
                    source=src,
                    control_after_generate=ctl,
                ))
    else:
        reachable = _api_reachable(doc)
        for nid, node in doc.items():
            inputs = node.get("inputs", {})
            control = inputs.get("control_after_generate")
            for name, value in inputs.items():
                if not is_seed_name(name):
                    continue
                if isinstance(value, (list, dict)):
                    continue
                mode = int(node.get("mode", 0))
                locations.append(SeedLocation(
                    node_id=str(nid),
                    node_type=str(node.get("class_type", "")),
                    title=str(node.get("_meta", {}).get("title", "")),
                    input_name=name,
                    current_value=value,
                    mode=mode,
                    active=mode not in (2, 4),
                    reachable=str(nid) in reachable,
                    source="api_input",
                    control_after_generate=control,
                ))
    return locations


def convert_to_api(doc: Dict[str, Any], fmt: str, object_info=None) -> Dict[str, Any]:
    if fmt == "api":
        return copy.deepcopy({str(k): v for k, v in doc.items()})

    nodes, links, incoming = _ui_graph(doc)

    def resolve_output(node_id: str, slot: int, want_type: Optional[str], seen=()):
        key = (node_id, slot)
        if key in seen:
            raise ValueError("检测到旁路循环引用：%s" % (key,))
        node = nodes.get(node_id)
        if node is None:
            return None
        mode = int(node.get("mode", 0))
        if mode == 2:
            return None
        if mode == 4:
            for idx, inp in enumerate(node.get("inputs", [])):
                if want_type and inp.get("type") != want_type:
                    continue
                lid = incoming.get((node_id, idx))
                if lid is None:
                    return None
                link = links[lid]
                return resolve_output(link["origin"], link["origin_slot"], want_type, seen + (key,))
            return None
        return (node_id, slot)

    prompt: Dict[str, Any] = {}
    for nid, node in nodes.items():
        mode = int(node.get("mode", 0))
        if mode in (2, 4):
            continue
        class_type = str(node.get("type", ""))
        named = node.get("widgets_values_named")
        if isinstance(named, dict):
            inputs = {
                k: v for k, v in named.items()
                if k != "control_after_generate"
            }
        else:
            mapped = _widget_values_to_named(class_type, node.get("widgets_values") or [], object_info)
            if mapped:
                inputs = {k: v for k, v in mapped[0].items() if k != "control_after_generate"}
            elif "widgets_values" not in node:
                inputs = {}
            else:
                raise ValueError("节点 %s (%s) 无法无损映射 widget 值" % (nid, class_type))
        if object_info and class_type in object_info:
            valid = set(_spec_input_names(class_type, object_info))
            inputs = {k: v for k, v in inputs.items() if k in valid}

        for idx, inp in enumerate(node.get("inputs", [])):
            lid = incoming.get((nid, idx))
            if lid is None:
                continue
            link = links[lid]
            resolved = resolve_output(link["origin"], link["origin_slot"], inp.get("type"))
            if resolved is None:
                inputs.pop(inp["name"], None)
            else:
                inputs[inp["name"]] = [resolved[0], resolved[1]]

        prompt[nid] = {"class_type": class_type, "inputs": inputs}
    return prompt


def validate_prompt(prompt: Dict[str, Any], object_info: Dict[str, Any]):
    blockers: List[str] = []
    warnings: List[str] = []
    for nid, node in prompt.items():
        class_type = node.get("class_type")
        if class_type not in object_info:
            blockers.append("节点 %s 使用了服务中不存在或未注册的节点类型：%s" % (nid, class_type))
            continue
        spec = object_info[class_type].get("input", {})
        required = set((spec.get("required") or {}).keys())
        optional = set((spec.get("optional") or {}).keys())
        valid = required | optional
        inputs = node.get("inputs", {})
        for key in sorted(required):
            if key not in inputs:
                blockers.append("节点 %s 缺少必填输入：%s" % (nid, key))
        for key, value in inputs.items():
            if key not in valid:
                blockers.append("节点 %s 含服务不识别的输入：%s" % (nid, key))
                continue
            meta = (spec.get("required") or {}).get(key) or (spec.get("optional") or {}).get(key)
            choices = meta[0] if isinstance(meta, (list, tuple)) and meta and isinstance(meta[0], list) else None
            if choices is not None and isinstance(value, (str, int, float)) and value not in choices:
                blockers.append(
                    "节点 %s 的 %s 值 %r 不在可用选项中" % (nid, key, value)
                )
            if isinstance(value, list) and len(value) == 2 and isinstance(value[1], int):
                if str(value[0]) not in prompt:
                    blockers.append("节点 %s 的 %s 连线指向不存在的节点 %s" % (nid, key, value[0]))
    return blockers, warnings


def _check_output_dir(out_dir: Optional[str], warnings: List[str], blockers: List[str]):
    if not out_dir:
        return
    try:
        os.makedirs(out_dir, exist_ok=True)
        probe = os.path.join(out_dir, ".write_probe")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
    except Exception as exc:
        blockers.append("输出目录不可写：%s (%s)" % (out_dir, exc))
        return
    try:
        free = shutil.disk_usage(out_dir).free
        if free < 1024 ** 3:
            warnings.append("输出目录可用空间不足 1GB：%.2f GB" % (free / 1024 ** 3))
    except Exception:
        pass


def scan_workflow(path: str, object_info: Optional[Dict[str, Any]] = None,
                  out_dir: Optional[str] = None) -> ScanReport:
    """只读扫描工作流。object_info 为 None 时仅做离线静态扫描。"""
    path = normalize_path(path)
    out_dir = normalize_path(out_dir) if out_dir else None
    doc, sha = load_workflow(path)
    fmt = detect_format(doc)
    blockers: List[str] = []
    warnings: List[str] = []

    if fmt == "ui":
        nodes_total = len(doc.get("nodes", []))
    else:
        nodes_total = len(doc)

    if nodes_total == 0:
        blockers.append("工作流没有任何节点")

    try:
        prompt = convert_to_api(doc, fmt, object_info)
    except Exception as exc:
        blockers.append("UI→API 转换失败：%s" % exc)
        prompt = {}

    if prompt:
        output_nodes = [nid for nid, node in prompt.items() if is_output_node(node.get("class_type", ""))]
        if not output_nodes:
            blockers.append("工作流中没有可保存/预览的输出节点")
        elif not any("save" in str(prompt[nid].get("class_type", "")).lower() for nid in output_nodes):
            warnings.append("工作流没有 SaveImage 类输出节点，图片可能只写入 temp，无法稳定归档")
    else:
        output_nodes = []

    locations = find_seed_locations(doc, fmt, object_info)
    if not locations:
        warnings.append("未在工作流中识别到任何可修改的 seed 位置")
    for loc in locations:
        if not loc.active:
            warnings.append(
                "节点 %s (%s) 的 %s 处于 bypass/mute，修改它不会影响输出"
                % (loc.node_id, loc.node_type, loc.input_name)
            )
        elif not loc.reachable:
            warnings.append(
                "节点 %s (%s) 的 %s 未连接到任何输出节点"
                % (loc.node_id, loc.node_type, loc.input_name)
            )

    if object_info and prompt:
        b, _ = validate_prompt(prompt, object_info)
        blockers.extend(b)

    _check_output_dir(out_dir, warnings, blockers)

    return ScanReport(
        format=fmt,
        path=os.path.abspath(path),
        sha256=sha,
        nodes_total=nodes_total,
        seed_locations=locations,
        blockers=blockers,
        warnings=warnings,
        api_prompt=prompt if prompt else None,
    )
