"""悬臂梁表单的会话内编辑。每轮先验证所有改动，再一次性写入，不调用求解器。"""
from dataclasses import dataclass, field, replace
from decimal import Decimal, localcontext
import re

from beam import validate_heights
from intake import (
    DENSITY, FORCE, HEIGHTS, HISTORY, LABELS, LENGTH, LIMIT, MASS, MODULUS, NUMBER,
    QUANTITY, UNIT, UNITS, WIDTH, converted, manual_value, normalize_request,
    parse_fields, parse_requirement,
)
from local_llm import LocalModel, NAME

# 对话允许常见短称。字段按完整短语匹配，避免把“支架的宽度”当成梁宽。
NAMES = {
    LENGTH: r"(?:梁的?)?(?:伸出长度|悬伸长度|长度|长|伸出|悬伸|跨度)|L",
    WIDTH: r"(?:梁的?)?(?:截面)?(?:水平)?宽度?|b",
    HEIGHTS: r"(?:梁的?)?(?:截面)?(?:竖直)?(?:备选|候选)?高(?:度)?(?:选项|列表)?|候选项|h",
    FORCE: r"(?:(?:右端|自由端|端部)(?:的)?(?:受)?)?(?:竖直)?(?:向下)?(?:集中力|力值|力|荷载|载荷|负载|受力)|F",
    MODULUS: r"(?:材料的?)?(?:弹性模量|杨氏模量|模量)|E",
    DENSITY: r"(?:材料的?)?密度|ρ|rho",
    LIMIT: r"(?:自由端|末端)?(?:最大|允许)?(?:挠度|下挠|位移)(?:的?(?:上限|限制|限值))?|上限|δ",
}
EXAMPLE = {LENGTH: "60 cm", WIDTH: "20 mm", HEIGHTS: "20、30、40 mm", FORCE: "50 N", LIMIT: "0.5 mm"}
SHORT = {k: label.split("（")[0] for k, label in LABELS.items()}
UNITS_TXT = {k: label.split("（")[1][:-1] for k, label in LABELS.items()}
SET = (r"(?:修改|更改|改|调整|调|换|改设|设置|设|变|定|增加|减少|提高|降低|收紧|放宽|加|减)"
       r"(?:为|成|至|到)|改用|换用|改|取|选|为|是|用|按|=|:|不超过|不得大于|≤|<=")
DELTA = r"增加|加大|加宽|加长|提高|增加了|加|减少|减小|减短|缩短|降低|减"
QUESTION = r"改一改|改一下|调一下|换一下|大一点|小一点|再大点|再小点|再长点|再短点|收紧一点|放宽一点"
LEAD = r"^(?:请|麻烦|帮我|我想|只|就|再|把|将|这次|给我|还是|另外|同时|然后|并且|并)*"
ROW = rf"{NUMBER}\s*(?:{UNIT})?"
VALUES = rf"{ROW}(?:\s*(?:[,、/]|或者?|和|以及|及)\s*{ROW})*"
MAX_HISTORY = 12


def _key(name):
    return next((k for k, pattern in NAMES.items() if re.fullmatch(pattern, name, re.I)), None)


def _text(value):
    return ", ".join(map(str, value)) if isinstance(value, tuple) else str(value)


def _show(key, value):
    return f"{value} {UNITS_TXT[key]}" if value else "未填"


def _prompt(key):
    if key in (MODULUS, DENSITY):
        units = "GPa 或 MPa" if key == MODULUS else "kg/m³ 或 g/cm³"
        return f"请按实际材料数据填写{SHORT[key]}，单位用 {units}。"
    return f"请告诉我{SHORT[key]}是多少，例如 {EXAMPLE[key]}。"


@dataclass(frozen=True)
class Need:
    """追问时只记录待消歧的字段或数值，尚未写入表单。"""
    key: str = ""
    value: str = ""
    choices: tuple = ()
    delta: str = ""


@dataclass(frozen=True)
class Frame:
    fields: dict
    sources: dict
    questions: tuple = ()
    issues: dict = field(default_factory=dict)
    last: str = ""
    need: Need | None = None
    paused: bool = False

    @property
    def missing(self):
        return [key for key in LABELS if not self.fields[key].strip()]

    def next_question(self):
        if self.missing:
            return _prompt(self.missing[0])
        if self.questions:
            return "数值已齐，请核对下方的工况问题。"
        return "请核对参数和受力图，再确认计算。"


def blank():
    # “从空白开始”不带入示例、上一组的材料或任何已确认的工况。
    return Frame(dict.fromkeys(LABELS, ""), {}, tuple(parse_requirement("").questions))


@dataclass(frozen=True)
class Turn:
    number: int
    before: Frame
    user: str
    answer: str


@dataclass
class Dialogue:
    current: Frame
    turns: list[Turn] = field(default_factory=list)

    def undo(self):
        if self.turns:
            self.current = self.turns.pop().before

    def adopt(self, plan, index):
        """采用一次已验证的截面。宽和高组成同一轮，撤回时一并恢复。"""
        if type(index) is not int or not 0 <= index < len(plan.ranked):
            raise ValueError("请从本轮入围列表中选择。")
        item = plan.ranked[index]
        old = self.current
        n = self.turns[-1].number + 1 if self.turns else 1
        fields, sources = old.fields.copy(), old.sources.copy()
        fields[WIDTH] = str(item.width)
        fields[HEIGHTS] = str(item.row.height_mm)
        source = f"对话第 {n} 轮 · 多方案第 {index+1} 名 · {plan.search.priority}"
        sources[WIDTH] = sources[HEIGHTS] = source
        issues = {k: v for k, v in old.issues.items() if k not in (WIDTH, HEIGHTS)}
        self.current = Frame(fields, sources, old.questions, issues)
        answer = f"已换为宽 × 高 {item.size}，只保留这一项。原挠度上限未改。" + self.current.next_question()
        self.turns.append(Turn(n, old, f"采用第 {index+1} 名 · {item.size}", answer))
        del self.turns[:-MAX_HISTORY]

    def send(self, raw, *, use_ai=False):
        old = self.current
        number = self.turns[-1].number + 1 if self.turns else 1
        try:
            if len(raw) > 600:
                raise ValueError("一条消息最多 600 字，请拆成几次修改。")
            if raw.strip(" 。!") in {"撤销", "撤回", "撤回上句", "撤销上一步", "撤销上次修改"} and self.turns:
                self.undo()
                return "已撤回上句。"
            self.current, answer = _interpret(old, raw, number, use_ai)
        except ValueError as exc:
            # 失败也保留为一轮，便于撤回。禁用确认，避免用旧值回答新请求。
            self.current = replace(old, paused=True, last="")
            answer = f"本轮未改动表单。{exc} 请重写本轮或撤回。"
        self.turns.append(Turn(number, old, raw[:600], answer))
        del self.turns[:-MAX_HISTORY]
        return answer


def _interpret(old, raw, number, use_ai):
    # 仅接受整句为材料切换或定性调整的请求，不能忽略同一消息中的其他条件。
    short = re.sub(LEAD, "", raw.strip(" 。!"))
    material = re.fullmatch(r"(?:材料|材质)?(?:换成|改成|换为|改为|换用|改用|换)(铝合金|铝|钢材?|不锈钢|铜|钛合金)", short)
    if material:
        fields, sources = old.fields.copy(), old.sources.copy()
        for key in (MODULUS, DENSITY):
            fields[key] = ""
            sources.pop(key, None)
        changed = replace(old, fields=fields, sources=sources,
                          issues={k: v for k, v in old.issues.items() if k not in (MODULUS, DENSITY)})
        return _ask(changed, Need(MODULUS), f"换用{material[1]}需重新填写弹性模量和密度，已清空这两项。"
                    "请先给出该材料的弹性模量和单位（GPa 或 MPa）。")
    vague = re.fullmatch(r"(.+?)(?:再|改)?(?:调大|调小|增大|加大|增加|减少|缩小|收紧|放宽|大|小|长|短|宽|窄)(?:一?点|一些)", short)
    if vague and (key := _key(vague[1])):
        return _ask(old, Need(key), f"要把{SHORT[key]}改到多少？请给出最终数值和单位。")
    text = normalize_request(raw).strip(" 。!")
    if not text:
        raise ValueError("请输入要修改的参数或要补充的数值。")
    if re.search(HISTORY, text):
        raise ValueError("这里接着当前表单修改。如需上次计算的值，先点「恢复上组参数」。")
    if text.startswith("新题:") or (len(old.missing) == len(LABELS) and re.search(r"悬臂梁|实心矩形", text)
                                     and QUANTITY.search(text)):
        return _new_request(text.removeprefix("新题:"), number, use_ai)
    return _reply(old, text, number, use_ai)


def _new_request(text, number, use_ai):
    draft = parse_requirement(text)
    if use_ai and draft.blocked.startswith("无法确定"):
        model = LocalModel()
        draft = parse_requirement(text, model=model)
        if model.problem:
            raise ValueError(model.problem)
    if draft.blocked or not draft.values:
        raise ValueError(draft.blocked or "请至少写明一项梁参数。")
    fields = {k: _text(draft.values[k]) if k in draft.values else "" for k in LABELS}
    sources = {k: f"对话第 {number} 轮 · " + (f"{NAME} · " if k in draft.assisted else "") + draft.origin(k)
               for k in draft.values}
    new = Frame(fields, sources, tuple(draft.questions), draft.issues)
    return new, f"新题已识别 {len(draft.values)} 项，没有沿用旧参数。" + new.next_question()


def _ask(old, need, message):
    return replace(old, need=need, last="", paused=True), message


def _single(old, value, key="", *, refer=False):
    """解析省略的字段或单位。只有明确的追问和指代可以消除歧义。"""
    match = QUANTITY.fullmatch(value)
    unit = (match["unit"] or "") if match else ""
    if unit.lower() in MASS:
        if key and key != FORCE:
            raise ValueError(f"{SHORT[key]}不能使用质量单位。")
        return _ask(old, Need(FORCE), "这是质量。请给出右端向下的集中力，单位 N 或 kN。")
    if not key:
        if old.need and old.need.key:
            key = old.need.key
        elif refer:
            key = old.last
            if not key:
                raise ValueError("上一轮没有唯一的修改对象，请写清参数名。")
        elif old.missing:
            key = old.missing[0]
        elif match:
            choices = tuple(k for k in LABELS if not unit or unit.lower() in UNITS[k])
            if len(choices) == 1:
                key = choices[0]
            elif choices:
                names = "、".join(SHORT[k] for k in choices)
                return _ask(old, Need(value=value, choices=choices),
                            f"{value} 指哪一项？请回复{names}中的一项。")
    if not key:
        raise ValueError("请写清参数名、数值和单位。")
    if match and not unit:
        return _ask(old, Need(key, value), f"{SHORT[key]}的 {value} 用什么单位？请回复单位，或重写完整数值。")
    return key, _absolute(key, value), value


def _absolute(key, value):
    if key != HEIGHTS:
        match = QUANTITY.fullmatch(value)
        if not match:
            raise ValueError(f"{SHORT[key]}只能指定一个值。")
        return converted(match["number"], match["unit"], key)
    draft = parse_fields("高" + value)
    if draft.blocked or draft.issues or draft.questions or draft.values.keys() != {HEIGHTS}:
        raise ValueError("请列出各候选高度，注明单位并去掉重复值，例如 20、30、40 mm。")
    return draft.values[HEIGHTS]


def _relative(old, key, verb, value):
    if key == HEIGHTS:
        raise ValueError("请写出修改后的完整高度列表，或说「新增候选高度 35 mm」。")
    if not key or not old.fields[key]:
        raise ValueError("相对增减需要已有值和明确的参数名。")
    base = manual_value(key, old.fields[key])
    if re.fullmatch(NUMBER, value, re.I):
        return _ask(old, Need(key, value, delta=verb),
                    f"{SHORT[key]}{verb} {value}，变化量用什么单位？请回复单位或完整的变化量。")
    step = _absolute(key, value)
    sign = "-" if verb in {"减少", "减小", "减短", "缩短", "降低", "减"} else "+"
    # 先按表单单位做十进制加减，再沿用原有的精度和正数检查。
    with localcontext() as ctx:
        ctx.prec = 700
        result = Decimal(str(base)) + Decimal(sign + str(step))
    new = manual_value(key, str(result))
    return key, new, f"{_show(key, str(base))} {sign} {value}"


def _candidates(old, verb, value):
    current = manual_value(HEIGHTS, old.fields[HEIGHTS]) if old.fields[HEIGHTS] else ()
    items = _absolute(HEIGHTS, value)
    if verb in ("去掉", "删除", "移除"):
        if not set(items).issubset(current):
            raise ValueError("要移除的高度不在现有候选中。")
        updated = tuple(v for v in current if v not in items)
    else:
        updated = current + items
    validate_heights(updated)
    return HEIGHTS, updated, f"{verb} {value}，现为 {_show(HEIGHTS, _text(updated))}"


def _spoken(old, clause, use_ai):
    # 模型只处理有明确尺寸语境的单条改值。禁止把一句指令截成一个孤立数字。
    if not use_ai or not re.search(r"截面|夹具|虎钳|夹持|梁尖|末端|下沉|下移|悬出|露在|加载点|自由端", clause):
        raise ValueError("请明确要修改的参数，例如「宽度改为 25 mm」。")
    if re.search(r"不要|不是|并非|别|不改|取消|不变|保持|以外|约|左右$|增加|减少|加上|减去|另|以及|然后", clause):
        raise ValueError("请只写一个明确的最终值。")
    context = {"已有字段": [SHORT[k] for k in LABELS if old.fields[k]],
               "上一轮修改": SHORT.get(old.last, ""),
               "正在追问": SHORT.get(old.need.key, "") if old.need else ""}
    model = LocalModel(context=context)
    draft = parse_fields(clause, model=model)
    if model.problem or draft.blocked:
        raise ValueError(model.problem or draft.blocked)
    if draft.issues or draft.questions or len(draft.values) != 1 or not draft.assisted:
        raise ValueError("请明确这项尺寸的名称，并给出最终值和单位。")
    key, value = next(iter(draft.values.items()))
    return key, value, f"{NAME} · {draft.sources[key]}"


def _edit(old, clause, use_ai):
    short = re.sub(LEAD, "", clause.strip()).strip()
    compact = re.sub(r"\s+", "", short)
    if old.need and old.need.value:
        if old.need.choices:
            key = _key(compact.removeprefix("是"))
            if key in old.need.choices:
                return _single(old, old.need.value, key)
        elif re.fullmatch(UNIT, short, re.I):
            if old.need.delta:
                return _relative(old, old.need.key, old.need.delta, old.need.value + " " + short)
            return _single(old, old.need.value + " " + short, old.need.key)
        elif old.need.delta and re.fullmatch(ROW, short, re.I):
            return _relative(old, old.need.key, old.need.delta, short)

    item = re.fullmatch(rf"(新增|添加|加入|加一个|去掉|删除|移除)(?:一个)?(?:候选高度|高度|候选项)\s*({VALUES})", short, re.I)
    if item:
        return _candidates(old, *item.groups())
    # 后缀匹配从第一个数开始，不能将负号、前一个数或多余单位当成词语跳过。
    first = re.search(NUMBER, short, re.I)
    if not first:
        label = re.sub(rf"(?:{QUESTION}|{SET})$", "", compact).rstrip("再")
        key = _key(label)
        if key:
            return _ask(old, Need(key), _prompt(key))
        raise ValueError("请告诉我要改的参数和目标值，或点「新建对话」从头填写。")
    head = re.sub(r"\s+", "", short[:first.start()])
    value = short[first.start():]
    if not re.fullmatch(VALUES, value, re.I):
        raise ValueError("请在数值后写明单位，多项修改用逗号隔开。")
    if re.fullmatch(rf"(?:它|这个|这一项)?(?:{SET})?", head):
        if re.search(r"不超过|不得大于|≤|<=", head):
            if (old.need and old.need.key == LIMIT) or (not old.need and old.missing == [LIMIT]):
                return _single(old, value, LIMIT)
            raise ValueError("只有挠度可以指定上限。请给出明确的集中力，或写明「挠度上限」。")
        refer = bool(re.search(r"它|这个|这一项|再改|再调|再换", clause))
        return _single(old, value, refer=refer)
    if match := re.fullmatch(rf"(.*?)(?:再)?({DELTA})", head):
        key = _key(match[1]) if match[1] else {"加宽": WIDTH, "加长": LENGTH, "缩短": LENGTH}.get(match[2])
        return _relative(old, key, match[2], value)
    label = re.sub(rf"(?:{SET})$", "", head).removesuffix("再")
    key = _key(label)
    if key:
        if re.search(r"不超过|不得大于|≤|<=", head) and key != LIMIT:
            raise ValueError("只有挠度可以指定上限，其他参数请给出确切数值。")
        return _single(old, value, key)
    if not re.fullmatch(ROW, value, re.I) or re.search(r"[-+*/%]|(?:不|别|未|另|还)要|[A-Za-z]", head):
        raise ValueError("请写明参数名和最终值。")
    return _spoken(old, clause, use_ai)


def _reply(old, text, number, use_ai):
    # 固定的工况追问可以通过显式说明回答，不把“好”视为确认计算。
    if re.fullmatch(r"(?:(?:左端固定|右端(?:竖直)?向下(?:受)?集中力|实心矩形(?:悬臂梁)?|悬臂梁)[,;。 ]*)+", text):
        remaining = parse_requirement(text).questions
        scope = parse_requirement("").questions
        questions = tuple(q for q in old.questions if q not in scope or q in remaining)
        if questions == old.questions or old.need:
            raise ValueError("当前需要补充的是数值，请核对已有工况。")
        new = replace(old, questions=questions, paused=False, last="")
        return new, "已核对本轮说明的工况。" + new.next_question()

    text = re.sub(r"[,; ]*(?:其他|其它|其余)(?:条件|参数)?(?:保持)?不变$", "", text).strip()
    if not text or re.search(r"为什么|是否|能否|可不可以|行不行|可以吗|是多少|要不要|不改|保持原|不需要|不要|别改|不是", text):
        raise ValueError("这里支持补参数和改值，请明确写出要采用的数值。")
    clauses = re.split(r"[,;。](?!\s*[\d.])|(?<=\D)(?:并且|以及|和|并)(?=(?:把|将)?(?:长|宽|高|载荷|力|密度|挠度|弹性模量))", text)
    if len(clauses) > len(LABELS):
        raise ValueError("每个参数请只写一次。")
    updates = {}
    for clause in clauses:
        result = _edit(old, clause, use_ai and len(clauses) == 1)
        if isinstance(result[0], Frame):
            if len(clauses) != 1:
                raise ValueError("有一项需要追问，请分开发送或写全每项的名称、数值和单位。")
            return result
        key, value, source = result
        if key in updates:
            raise ValueError(f"{SHORT[key]}出现了两次，请给出唯一的最终值。")
        updates[key] = value, source

    fields, sources, issues = old.fields.copy(), old.sources.copy(), old.issues.copy()
    changes = []
    for key, (value, source) in updates.items():
        fields[key] = _text(value)
        sources[key] = f"对话第 {number} 轮 · {source}"
        issues.pop(key, None)
        changes.append(f"{SHORT[key]} {_show(key, old.fields[key])} → {_show(key, fields[key])}")
    questions = tuple(q for q in old.questions if not (FORCE in updates and "质量" in q))
    last = next(iter(updates)) if len(updates) == 1 else ""
    new = Frame(fields, sources, questions, issues, last)
    prefix = f"{NAME} 辅助识别 · " if any(NAME in s for _, s in updates.values()) else ""
    return new, prefix + "，".join(changes) + "。" + new.next_question()
