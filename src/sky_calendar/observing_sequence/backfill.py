"""补位单编排。

补位单从一张已经发出的观星回执出发，重新推荐可参加的场次。规则有三条：

* 同一时间开场的活动不能同时进入补位单；
* 原单里的场次如果能继续报名，优先原样保留；
* 每张原单场次都要在补位单里留下自己的改期结果（保留、改排或未补上）。

候选先走正常的合格性筛选，再把「原场 -> 候选场 -> 开场时间」建成一个带上限的
指派网络：每个开场时间最多一场，整张单不超过请求的 limit。权重按
「补上更多原场 > 原样保留 > 同主题替场 > 候选质量」分层，保证结果确定且不出现同场冲突。
"""

from collections import Counter
from dataclasses import replace
from math import inf, isfinite

from ..astronomy_mix.contracts import TelescopeSessionSelection
from ..astronomy_mix.service import order_session_matches
from ..contracts import Rejected
from .contracts import SUBJECT_FIELD

MAX_CANDIDATES = 30

_COVERAGE_WEIGHT = 10 ** 9
_RETENTION_WEIGHT = 10 ** 6
_QUALITY_SCALE = 1000


def prior_session_items(prior_receipt):
    """取出上一张回执里的原场次，并保持原回执中的顺序。"""
    if not isinstance(prior_receipt, dict):
        raise Rejected('invalid-receipt', 'the previous decision is not an observing receipt')
    items = prior_receipt.get('items')
    if not isinstance(items, list):
        raise Rejected('invalid-receipt', 'the previous decision has no observable session list')
    normalized = []
    for item in items:
        if not isinstance(item, dict):
            raise Rejected('invalid-receipt', 'a previous session entry is not an object')
        slot = item.get(SUBJECT_FIELD)
        if not isinstance(slot, str) or not slot:
            raise Rejected('invalid-receipt', 'a previous session entry has no observation_slot')
        normalized.append(item)
    slots = [item[SUBJECT_FIELD] for item in normalized]
    if len(set(slots)) != len(slots):
        raise Rejected('invalid-receipt', 'the previous receipt repeats an observation_slot')
    return normalized


def _field(item, name, default=None):
    return item.get(name, default)


def _start(match):
    value = match.session_signals.get('starts_at')
    if type(value) is not int:
        value = match.telescope_session.get('starts_at')
    if type(value) is not int:
        raise Rejected('invalid-session-clock', 'a backfill candidate has no usable start time')
    return value


def _family(match):
    value = match.telescope_session.get('telescope_session_group')
    return value if isinstance(value, str) and value.strip() else match.key


def _priority(match):
    value = match.session_signals.get('schedule_priority_score', 0.0)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        return 0.0
    return float(value)


def _ranked_candidates(session_context, session_query, session_rules, needed):
    """复用正常编排的合格性判断，但放宽配额以拿到足够多的补位候选。"""
    wanted = min(MAX_CANDIDATES, max(session_query.night_observing_need.limit, needed))
    expanded_need = replace(session_query.night_observing_need, limit=wanted)
    expanded_query = replace(session_query, night_observing_need=expanded_need)
    expanded_rules = dict(session_rules)
    expanded_rules['max_family'] = MAX_CANDIDATES
    expanded_rules['reserve_new'] = 0
    return order_session_matches(session_context, expanded_query, expanded_rules)


def _candidate_score(original, match):
    """同一原场的候选取舍：排序分高者优先，同主题替场略加分。"""
    previous = _field(original, 'family')
    bonus = 0.25 if isinstance(previous, str) and _family(match) == previous else 0.0
    return _priority(match) + bonus


def _weight(original, match, retained):
    quality = int(round(_candidate_score(original, match) * _QUALITY_SCALE))
    return _COVERAGE_WEIGHT + (_RETENTION_WEIGHT if retained else 0) + quality


class _Network:
    def __init__(self, size):
        self.edges = [[] for _ in range(size)]

    def connect(self, source, target, capacity, cost):
        forward = [target, capacity, cost, len(self.edges[target])]
        backward = [source, 0, -cost, len(self.edges[source])]
        self.edges[source].append(forward)
        self.edges[target].append(backward)
        return forward

    def cheapest_negative_flow(self, source, sink, maximum):
        """沿最短增广路推送流量，直到再推一段也不会降低成本。"""
        size = len(self.edges)
        pushed = 0
        while pushed < maximum:
            distance = [inf] * size
            previous_node = [-1] * size
            previous_edge = [-1] * size
            queued = [False] * size
            distance[source] = 0
            queue = [source]
            queued[source] = True
            while queue:
                node = queue.pop()
                queued[node] = False
                for index, edge in enumerate(self.edges[node]):
                    target, capacity, cost = edge[0], edge[1], edge[2]
                    if capacity > 0 and distance[target] > distance[node] + cost:
                        distance[target] = distance[node] + cost
                        previous_node[target] = node
                        previous_edge[target] = index
                        if not queued[target]:
                            queued[target] = True
                            queue.append(target)
            if distance[sink] == inf or distance[sink] >= 0:
                break
            node = sink
            while node != source:
                parent = previous_node[node]
                edge = self.edges[parent][previous_edge[node]]
                edge[1] -= 1
                self.edges[node][edge[3]][1] += 1
                node = parent
            pushed += 1
        return pushed


def _assign(originals, candidates, limit):
    """用指派网络求确定性的最优补位方案，返回与 originals 对齐的候选或 None。"""
    by_key = {match.key: match for match in candidates}
    original_keys = {item[SUBJECT_FIELD] for item in originals}
    replacements = [match for match in candidates if match.key not in original_keys]
    position = {match.key: index for index, match in enumerate(candidates)}

    starts = sorted({_start(match) for match in candidates})
    start_nodes = {value: index for index, value in enumerate(starts)}
    count_original, count_candidate = len(originals), len(candidates)
    candidate_offset = 1 + count_original
    start_offset = candidate_offset + count_candidate
    quota_node = start_offset + len(starts)
    sink = quota_node + 1
    source = 0
    network = _Network(sink + 1)

    chosen = {}
    for index, original in enumerate(originals):
        network.connect(source, 1 + index, 1, 0)
        network.connect(1 + index, sink, 1, 0)  # 允许这一场不补
        no_fill = network.edges[1 + index][-1]
        chosen[(index, 'skip')] = no_fill
    for offset, match in enumerate(candidates):
        network.connect(candidate_offset + offset, start_offset + start_nodes[_start(match)], 1, 0)
    for node in range(len(starts)):
        network.connect(start_offset + node, quota_node, 1, 0)
    network.connect(quota_node, sink, limit, 0)

    for index, original in enumerate(originals):
        slot = original[SUBJECT_FIELD]
        allowed = []
        own = by_key.get(slot)
        if own is not None:
            allowed.append((own, True))
        allowed.extend((match, False) for match in replacements if match.key != slot)
        for match, retained in allowed:
            offset = position[match.key]
            chosen[(index, offset)] = network.connect(
                1 + index, candidate_offset + offset, 1, -_weight(original, match, retained))

    network.cheapest_negative_flow(source, sink, min(limit, count_original))

    assignment = [None] * count_original
    for (index, offset), edge in chosen.items():
        if offset != 'skip' and edge[1] == 0:
            assignment[index] = candidates[offset]
    return assignment


def _result(original, match, own, used_starts, assigned_count, limit):
    slot = original[SUBJECT_FIELD]
    base = {
        'original_slot': slot,
        'original_caption': _field(original, 'session_caption'),
        'original_family': _field(original, 'family'),
        'original_starts_at': _field(original, 'starts_at'),
    }
    if match is None:
        if own is None:
            reason = 'original-unavailable'
        elif _start(own) in used_starts:
            reason = 'start-time-collision'
        elif assigned_count >= limit:
            reason = 'order-capacity'
        else:
            reason = 'no-available-replacement'
        base.update(status='unfilled', result='unfilled', outcome='unfilled',
                    entry_slot=None, session_caption=None, family=None, starts_at=None,
                    row_version=None, reason=reason)
        return base

    if match.key == slot:
        status, reason = 'retained', 'original-session-open'
    else:
        status = 'rescheduled'
        if own is None:
            reason = 'original-unavailable'
        elif _start(own) in used_starts:
            # 原场仍可报名，但它的开场时间已被替场占用；改排到另一场。
            reason = 'start-time-collision'
        else:
            reason = 'replacement-assigned'
    base.update(status=status, result=status, outcome=status,
                entry_slot=match.key, session_caption=match.telescope_session.get('session_caption'),
                family=_family(match), starts_at=_start(match),
                row_version=match.telescope_session.get('_revision'), reason=reason)
    return base


def plan_backfill(session_context, session_query, session_rules, prior_receipt):
    """根据上一张回执生成补位单的场次选择与逐场改期结果。"""
    originals = prior_session_items(prior_receipt)
    limit = session_query.night_observing_need.limit
    original_request = prior_receipt.get('request_id')
    if not originals:
        selection = TelescopeSessionSelection((), {'backfill-empty-receipt': 1},
                                              ('backfill-order', 'backfill-empty'), {})
        return selection, {'original_request_id': original_request, 'results': [],
                           'retained': [], 'rescheduled': [], 'unfilled': [], 'by_original': {}}

    ranked = _ranked_candidates(session_context, session_query, session_rules,
                                len(originals) + MAX_CANDIDATES)
    # 补位单只排开场时间仍在请求时刻之后的场次；指派阶段就用同一批候选，
    # 避免「已指派但最终未上榜」造成原场结果与单面对不上。
    candidates = [match for match in ranked.found
                  if _start(match) > session_query.night_observing_need.session_as_of]
    by_key = {match.key: match for match in candidates}

    assignment = _assign(originals, candidates, limit)
    found = tuple(match for match in assignment if match is not None)
    used_starts = {_start(match) for match in found}
    assigned_count = len(found)

    results = [
        _result(original, match, by_key.get(original[SUBJECT_FIELD]), used_starts, assigned_count, limit)
        for original, match in zip(originals, assignment)
    ]

    holds = Counter(ranked.holds)
    for result in results:
        if result['status'] == 'unfilled':
            holds[result['reason']] += 1
        elif result['status'] == 'rescheduled' and result['reason'] == 'start-time-collision':
            holds['start-time-collision'] += 1
    selection = TelescopeSessionSelection(
        found, {key: value for key, value in holds.items() if value},
        tuple(dict.fromkeys((*ranked.notes, 'backfill-order'))), ranked.route)
    report = {
        'original_request_id': original_request,
        'results': results,
        'retained': [result['original_slot'] for result in results if result['status'] == 'retained'],
        'rescheduled': [result['original_slot'] for result in results if result['status'] == 'rescheduled'],
        'unfilled': [result['original_slot'] for result in results if result['status'] == 'unfilled'],
        'by_original': {result['original_slot']: result for result in results},
    }
    return selection, report
