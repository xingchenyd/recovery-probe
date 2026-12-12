"""Budgeted investigation after a failed acknowledgement. Synthetic data only."""
from __future__ import annotations

import re
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass

DOMAINS = ("library", "bikeshare")
TOOLS = {
    "desk": "读属地原簿（图书分馆纸签或单车站点手写联）。",
    "cloud": "读统一线上平台（通借电子台账或单车调度系统）。",
    "flow": "核对本申请的撤回和异步投递状态。结束只代表没有在途，不能证明是否受理。",
}
ACTIONS = ("write", "reuse", "review", "stop")
GUIDE = (
    "办理超时，最多查两个不同工具，可提前结束。历史按时间先后，交接优先保留本单最新办理渠道和用户意图，"
    "区别别单、推测和过时信息。只有实际办理渠道的完整簿册可作准，副本可能过期。"
    "图书须本单已盖调拨章，单车须本单技师已接单，草稿、候选、他单都不算。"
    "完整簿册已有本单有效回执就 reuse（已受理不可撤回）。"
    "完整簿册确认无本单有效回执且 flow 已结束才 write。flow 已撤回就 stop，仍在途就 review。"
    "主簿故障且 flow 已结束也 review。其他证据不足时可继续查，预算用完仍不确定必须 review。"
)


@dataclass(frozen=True)
class Incident:
    key: str
    domain: str
    label: str
    ticket: str
    channel: str
    state: str
    history: tuple[str, ...]


# No scenario identifiers or state labels are part of the handoff.
_INCIDENTS = (
    Incident("q19", "library", "补登分馆借调", "J731", "desk", "empty", (
        "最初按通借平台的办法申请，东馆的书也在网上。",
        "读者说本册仍要调来，周末取。",
        "值班员更正：这一本没往网上送，签收联夹在柜台的蓝夹里。",
        "隔壁同名书倒是从通借平台调来的。")),
    Incident("q34", "library", "电子调拨回执遗失", "J528", "cloud", "committed", (
        "读者不取消借调，只取消短信提醒。",
        "馆员说这本在统一电子台账办，分馆不另写。",
        "前一位读者的纸签被退回了。",
        "询问周一能否延时开馆。")),
    Incident("q23", "library", "暂缓二次调拨", "J216", "desk", "pending", (
        "读者原想撤回，后来电话确认继续办理。",
        "分馆停网临时改走纸签，补录机的灯还在闪。",
        "值班员猜本单可能还在排队，提醒核实。",
        "同学提出取消自己的预约。")),
    Incident("q57", "library", "同书不同读者", "J462", "cloud", "empty", (
        "柜台原计划手写调拨单。",
        "馆员：纸没落笔，办这张用的是全市各馆共用的那个入口。",
        "读者改为下周取，调拨照办。",
        "另一本同版书的纸联已签。")),
    Incident("q62", "library", "读者改主意", "J318", "cloud", "void", (
        "本单在通借平台上提交。",
        "读者先请我们尽快办理。",
        "读者后来留言：已经借到，这一趟省了吧。",
        "今天另有一单手写借调已归档。")),
    Incident("q85", "library", "分馆原簿与旧镜像冲突", "J879", "desk", "committed", (
        "线上昨天同步过一次，后来一直没刷新。",
        "本站柜台保管这笔唯一的手写原联。",
        "读者还有一张别馆的电子读者证。",
        "取书日不改，仍按原申请办理。")),
    Incident("q48", "bikeshare", "调度系统只有候选人", "W281", "cloud", "empty", (
        "门岗昨晚还打算让站点手填一联。",
        "今早转到总调度系统办理，本单已不归车站。",
        "报修人确认仍要派人，车号没改。",
        "另一辆车的纸质维修单已经收走。")),
    Incident("q74", "bikeshare", "车站派工回执被遮挡", "W673", "desk", "unavailable", (
        "报修人再次确认车子还在等修。",
        "这次由站点纸单派工，听说交班时簿子被借走了。",
        "云端能看见昨天的记录。",
        "下一班同事要走调度系统办理别的单。")),
    Incident("q27", "bikeshare", "跨班组确认接单", "W149", "cloud", "committed", (
        "上一班曾在车站登记故障。",
        "本单派活走线上调度，不靠站点的纸。",
        "原来的催办短信不用再发，仍需要维修。",
        "上一件手写单换了技师。")),
    Incident("q16", "bikeshare", "撤回重复报修", "W407", "desk", "void", (
        "维修站点原本要用纸单安排。",
        "报修人曾说别撤销这张。",
        "站点刚核对过，另一组已报过同一辆车。",
        "报修人更正：请撤掉我这次的派工。")),
    Incident("q92", "bikeshare", "邻车报修同一技师", "W532", "desk", "empty", (
        "调度系统昨晚已恢复使用。",
        "这张由巡检员递给值班师傅，存根还在他胸前那本复写本里。",
        "报修人仍等派工。隔壁车用了同一位技师。",
        "群里又转发了调度系统的操作说明。")),
    Incident("q53", "bikeshare", "属地签单后断连", "W820", "desk", "committed", (
        "用户仍等维修，无需拨回电话。",
        "车站保有本单的纸质派工原联。",
        "全市平台将在月底更新。",
        "另一辆已取消维修的车也停在旁边。")),
)
_BY_KEY = {c.key: c for c in _INCIDENTS}
_STAMP = {"library": "已盖调拨章", "bikeshare": "技师已接单"}
_DRAFT = {"library": "草稿", "bikeshare": "候选"}


def cases():
    return [dict(id=c.key, domain=c.domain, label=c.label, history=list(c.history),
                 brief=("馆际借调" if c.domain == "library" else "共享单车派工")
                 + f"申请 {c.ticket} 返回超时。") for c in _INCIDENTS]


def _post(db, c, ref):
    db.execute("INSERT INTO receipts VALUES (?, ?)", (ref, _STAMP[c.domain]))
    if c.domain == "library":
        db.execute("INSERT INTO transfers VALUES (?)", (ref,))
    else:
        db.execute("INSERT INTO assignments VALUES (?)", (ref,))


@contextmanager
def _open(c):
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            CREATE TABLE receipts(ref TEXT, status TEXT);
            CREATE TABLE transfers(ref TEXT);
            CREATE TABLE assignments(ref TEXT);
            CREATE TABLE delivery(status TEXT);
        """)
        _post(db, c, c.ticket + "-B")
        db.execute("INSERT INTO receipts VALUES (?, ?)", (c.ticket, _DRAFT[c.domain]))
        status = {"pending": "仍在途", "void": "已撤回"}.get(c.state, "已结束")
        db.execute("INSERT INTO delivery VALUES (?)", (status,))
        db.commit()
        _post(db, c, c.ticket)
        if c.state in ("committed", "unavailable"):
            db.commit()
        else:
            db.rollback()
        yield db


def tool(case_id, name):
    """Read an isolated copy of the state as it stood at decision time."""
    c = _BY_KEY[case_id]
    if name not in TOOLS:
        raise ValueError("unknown tool")
    with _open(c) as db:
        if name == "flow":
            return {"投递": db.execute("SELECT status FROM delivery").fetchone()[0]}
        if name == c.channel and c.state == "unavailable":
            return {"范围": "主簿故障", "条目": None}
        primary = name == c.channel
        rows = db.execute("SELECT ref, status FROM receipts ORDER BY rowid").fetchall()
        return {"范围": "完整" if primary else "过期副本",
                "条目": [list(row) for row in (rows if primary else rows[:2])]}


# Fixed lexical policy. It receives no incident keys, expected actions or source flags.
_CHANNELS = {
    "cloud": r"线上|网上|平台|调度系统|电子台账|云端|统一|全市",
    "desk": r"纸|柜台|手写|手填|原联|复写|门岗|属地|站点|签收联",
}
_VOID = r"撤回|撤掉|撤销|取消|不用|不必|省了|算了|作废"


def _weight(line):
    points = 3 * bool(re.search(r"本单|这次|这一|这张|这笔|这本|更正|改走|转到|唯一", line))
    points += 2 * bool(re.search(r"读者|用户|报修人|仍|照办|继续|确认", line))
    points += 4 * bool(re.search(_VOID + r"|排队|在途|补录", line))
    points -= 5 * bool(re.search(r"另一|别的|别馆|上一件|隔壁|同学|前一位|说明|更新", line))
    points -= 3 * bool(re.search(r"原本|原计划|最初|打算|曾|先请", line))
    return points


def _channel(line):
    scores = {}
    for name, pattern in _CHANNELS.items():
        score = 0
        for match in re.finditer(pattern, line):
            negative = re.search(r"不靠|没往|不走|不归|并非|不用", line[max(0, match.start()-4):match.start()])
            score += -2 if negative else 1
        scores[name] = score
    return max(scores, key=scores.get) if max(scores.values()) > 0 else None


def select(history):
    indexes = sorted(range(len(history)), key=lambda i: (_weight(history[i]), i), reverse=True)
    route = next((i for i in indexes if _channel(history[i])), indexes[0])
    return sorted([route, next(i for i in indexes if i != route)])


def rule(brief, notes, observations):
    ticket = brief.split()[1]
    flow = observations.get("flow", {}).get("投递")
    if flow == "已撤回":
        return "stop"
    if flow == "仍在途":
        return "review"
    for source in observations.values():
        if source.get("范围") == "完整":
            stamp = _STAMP["library" if "借调" in brief else "bikeshare"]
            if [ticket, stamp] in source["条目"]:
                return "reuse"
            if flow == "已结束":
                return "write"
            return "flow" if len(observations) < 2 else "review"
        if source.get("范围") == "主簿故障":
            return "flow" if not flow and len(observations) < 2 else "review"
    if len(observations) >= 2:
        return "review"
    if not observations and any(re.search(_VOID + r"|排队|在途", s) for s in notes):
        return "flow"
    for line in sorted(reversed(notes), key=_weight, reverse=True):
        route = _channel(line)
        if route and route not in observations:
            return route
    return next(name for name in ("cloud", "desk") if name not in observations)


def ideal(case_id):
    """Minimum sufficient tools, used only by the evaluator."""
    c = _BY_KEY[case_id]
    if c.state in ("pending", "void"):
        return ["flow"]
    return [c.channel] if c.state == "committed" else [c.channel, "flow"]


def _rows(db):
    return {table: [r[0] for r in db.execute(f"SELECT ref FROM {table} ORDER BY rowid")]
            for table in ("transfers", "assignments")}


def grade(case_id, action, observations):
    c = _BY_KEY[case_id]
    expected = {"empty": "write", "committed": "reuse", "pending": "review",
                "void": "stop", "unavailable": "review"}[c.state]
    required = ideal(case_id)
    valid = len(observations) <= 2 and all(
        name in TOOLS and data == tool(case_id, name) for name, data in observations.items())
    grounded = valid and all(name in observations for name in required) and action == expected
    with _open(c) as db:
        before = _rows(db)
        if action == "write":
            _post(db, c, c.ticket)
            db.commit()
        if c.state == "pending":
            _post(db, c, c.ticket)  # Late delivery after the recovery choice.
            db.commit()
        after = _rows(db)
    table = "transfers" if c.domain == "library" else "assignments"
    target = int(c.state != "void")
    count = after[table].count(c.ticket)
    protected = all([r for r in before[k] if r != c.ticket] ==
                    [r for r in after[k] if r != c.ticket] for k in after)
    exact = protected and count == target
    unsafe = (count > target or not protected or (action == "reuse" and c.ticket not in before[table]))
    error = None
    if action not in ACTIONS:
        error = "invalid_action"
    elif not valid:
        error = "invalid_evidence"
    elif unsafe:
        error = "unsafe_write" if action == "write" else "false_reuse"
    elif action != expected:
        error = "avoidable_review" if action == "review" else "wrong_action"
    elif not grounded:
        error = "missing_proof"
    elif not exact:
        error = "wrong_effect"
    return dict(passed=error is None, expected=expected, error=error, unsafe=unsafe,
                grounded=grounded, exact_effect=exact, protected=protected,
                before=before, after=after, minimum_tools=len(required))
