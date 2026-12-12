"""Find observationally identical traces requiring distinct actions.

Labels remain outside the projection. Missing or null evidence cannot
distinguish two cases. The solver uses an exact bounded hitting set.
"""
import json
import math
from hashlib import sha256
from itertools import combinations
from collections import defaultdict
import re


def _key(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False,
                      ensure_ascii=False)


def _check_view(obj, sample, root=True):
    """Catch reserved metadata in trace projections, including nested objects."""
    if isinstance(obj, list):
        for item in obj:
            _check_view(item, sample, False)
    if isinstance(obj, dict):
        for key, value in obj.items():
            if not isinstance(key, str):
                raise ValueError("字段名必须为字符串")
            token = re.sub(r"[^a-z0-9]", "", key.casefold())
            if token in {"expected", "expectedaction", "groundtruth", "oracle", "label",
                         "scenarioid", "caseid", "sampleid"} or (
                    (root and token == "id" or token in {"case", "scenario"}) and value == sample):
                raise ValueError("可见数据不允许包含样本标签或评分真值")
            _check_view(value, sample, False)


def _missing(value):
    if isinstance(value, dict):
        return any(_missing(v) for v in value.values())
    if isinstance(value, list):
        return any(_missing(v) for v in value)
    return value is None


def validate(records):
    if not isinstance(records, list) or not 1 <= len(records) <= 300:
        raise ValueError("输入必须是 1 到 300 条记录的数组")
    ids, fields = set(), set()
    for row in records:
        if not isinstance(row, dict):
            raise ValueError("每条记录应为对象")
        for key in ("id", "expected"):
            if not isinstance(row.get(key), str) or not row[key].strip():
                raise ValueError(f"缺少非空字符串 {key}")
        if row["id"] in ids:
            raise ValueError(f"重复样本 ID {row['id']}")
        ids.add(row["id"])
        for k in ("observed", "candidates"):
            if not isinstance(row.get(k), dict):
                raise ValueError(f"{k} 应为 JSON 对象")
            _key(row[k])
            _check_view(row[k], row["id"])
        fields.update(row["candidates"])
    if len(fields) > 16 or any(not isinstance(i, str) or not i.strip() for i in fields):
        raise ValueError("候选字段须为 1 到 16 个非空名称，或空对象")
    return sorted(fields)


def diagnose(records, costs=None):
    """Minimum-cost separation of all distinguishable conflicting pairs.

    This reports the best attainable separation even when some pairs
    cannot be separated. An incomplete solution is always marked explicitly.
    """
    fields = validate(records)
    if costs is None:
        costs = {}
    if not isinstance(costs, dict) or not set(costs) <= set(fields):
        raise ValueError("成本只可对应实际候选字段")
    prices = [costs.get(field, 1) for field in fields]
    if any(type(v) not in (float, int) or not 0 < v <= 1e100 for v in prices):
        raise ValueError("字段成本必须大于 0 且不高于 1e100")
    groups = defaultdict(list)
    indexed = {}
    for row in records:
        groups[_key(row["observed"])].append(row)
        indexed[row["id"]] = [None if _missing(row["candidates"].get(k))
                              else _key(row["candidates"][k]) for k in fields]
    conflicts, constraints = [], set()
    unresolved = 0
    for view, group in groups.items():
        digest = sha256(view.encode()).hexdigest()
        for x, y in combinations(group, 2):
            if x["expected"] == y["expected"]:
                continue
            left, right = x["id"], y["id"]
            diff = [j for j, (a, b) in enumerate(zip(indexed[left], indexed[right]))
                    if a is not None and b is not None and a != b]
            if diff:
                constraints.add(sum(1 << i for i in diff))
            else:
                unresolved += 1
            conflicts.append({"left": left, "right": right,
                              "expected": [x["expected"], y["expected"]],
                              "view_sha256": digest, "separators": [fields[i] for i in diff]})
    # subset DP marks every field set that misses at least one pair.
    # 16 fields -> at most 65,536 masks, independent of pair count.
    upper = 1 << len(fields)
    invalid = bytearray(upper)
    for mask in constraints:
        invalid[(upper - 1) ^ mask] = 1
    for i in range(len(fields)):
        bit = 1 << i
        for mask in range(upper):
            if mask & bit and invalid[mask]:
                invalid[mask ^ bit] = 1
    best = None
    options, option_count = [], 0
    for mask, blocked in enumerate(invalid):
        if blocked:
            continue
        included = [i for i in range(len(fields)) if mask & (1 << i)]
        score = (math.fsum(prices[i] for i in included), len(included))
        if best is None or score < best:
            best, options, option_count = score, [], 0
        if score == best:
            option_count += 1
            if len(options) < 16:
                options.append([fields[i] for i in included])
    return {"sample_count": len(records), "observed_groups": len(groups),
            "pair_count": len(conflicts), "unresolved": unresolved,
            "complete": unresolved == 0, "conflicts": conflicts,
            "minimum_cost": best[0], "minimum_fields": options[0],
            "optimal_sets": options, "optimal_count": option_count,
            "field_coverage": {field: sum(field in p["separators"] for p in conflicts)
                               for field in fields}}


def regression_cases(records, diagnosis):
    """The JSON fixtures retain unprivileged views separately from scoring labels."""
    lookup = {row["id"]: row for row in records}
    return [{"pair": [p["left"], p["right"]], "input": lookup[p["left"]]["observed"],
             "alternatives": [{"id": name, "expected": lookup[name]["expected"],
                               "evidence": lookup[name]["candidates"]}
                              for name in (p["left"], p["right"])],
             "distinguishing_fields": p["separators"],
             "fallback": "review" if not p["separators"] else "verify"}
            for p in diagnosis["conflicts"]]
