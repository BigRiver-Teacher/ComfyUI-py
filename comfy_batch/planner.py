"""种子范围规划与“仅替换目标 seed”保障。"""
from __future__ import annotations

import copy
from typing import Any, Dict, Iterable, List, Sequence, Tuple

SeedTarget = Tuple[str, str]  # (node_id, input_name)

MAX_SEEDS = 10000


def generate_seeds(start: int, end: int, step: int = 1, max_count: int = MAX_SEEDS) -> List[int]:
    if step <= 0:
        raise ValueError("步长必须为正整数")
    if start > end:
        raise ValueError("种子起始值不能大于结束值")
    count = (end - start) // step + 1
    if count > max_count:
        raise ValueError("种子数量 %d 超过上限 %d" % (count, max_count))
    return list(range(start, end + 1, step))


def apply_seeds(prompt: Dict[str, Any], targets: Sequence[SeedTarget], seed: int) -> Dict[str, Any]:
    result = copy.deepcopy(prompt)
    for node_id, input_name in targets:
        node = result.get(str(node_id))
        if node is None:
            raise KeyError("目标节点不存在：%s" % node_id)
        if input_name not in node.get("inputs", {}):
            raise KeyError("节点 %s 不存在输入 %s" % (node_id, input_name))
        current = node["inputs"][input_name]
        if isinstance(current, (list, dict)):
            raise ValueError(
                "节点 %s 的 %s 当前是连线/复杂值，不能直接替换为种子" % (node_id, input_name)
            )
        node["inputs"][input_name] = seed
    return result


def seed_values(prompt: Dict[str, Any], names: Iterable[str]) -> Dict[Tuple[str, str], Any]:
    result = {}
    for nid, node in prompt.items():
        for name in names:
            if name in node.get("inputs", {}):
                result[(str(nid), name)] = node["inputs"][name]
    return result


def verify_only_targets_changed(base: Dict[str, Any], changed: Dict[str, Any],
                                targets: Sequence[SeedTarget]) -> bool:
    """确认除目标 seed 外没有任何输入被改动。"""
    target_set = {(str(n), name) for n, name in targets}
    if set(base.keys()) != set(changed.keys()):
        return False
    for nid, node in base.items():
        other = changed[nid]
        if node.get("class_type") != other.get("class_type"):
            return False
        base_inputs = node.get("inputs", {})
        new_inputs = other.get("inputs", {})
        if set(base_inputs.keys()) != set(new_inputs.keys()):
            return False
        for key, value in base_inputs.items():
            key_tuple = (str(nid), key)
            if key_tuple in target_set:
                continue
            if value != new_inputs[key]:
                return False
    return True


def infer_targets(locations, explicit: Sequence[str]) -> List[SeedTarget]:
    """解析用户指定的 --seed-node，格式 ID 或 ID:INPUT。"""
    by_node = {}
    for loc in locations:
        by_node.setdefault(str(loc.node_id), []).append(loc)

    targets: List[SeedTarget] = []
    for raw in explicit:
        text = str(raw)
        if ":" in text:
            node_id, input_name = text.split(":", 1)
        else:
            node_id, input_name = text, ""
        candidates = by_node.get(str(node_id), [])
        if not candidates:
            raise KeyError("工作流中未找到 seed 节点：%s" % node_id)
        if not input_name:
            preferred = [c for c in candidates if c.input_name == "seed"]
            chosen = preferred[0] if preferred else candidates[0]
            input_name = chosen.input_name
        elif not any(c.input_name == input_name for c in candidates):
            raise KeyError("节点 %s 未找到 seed 输入 %s" % (node_id, input_name))
        target = (str(node_id), input_name)
        if target not in targets:
            targets.append(target)
    return targets


def default_target(locations) -> List[SeedTarget]:
    """默认选第一个启用且可达的 KSampler seed，否则第一个启用且可达的 seed。"""
    active = [loc for loc in locations if loc.active and loc.reachable]
    if not active:
        raise ValueError("没有可用（启用且可达）的 seed 位置")
    samplers = [loc for loc in active if loc.node_type == "KSampler"]
    chosen = samplers[0] if samplers else active[0]
    return [(str(chosen.node_id), chosen.input_name)]
