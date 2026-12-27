"""只读设计提问。只消费当前结果中的对照高度、目标条件，不修改原表单。"""
import re
import unicodedata

from advisor import Goal, LIGHT, RESERVE, STIFF, review_design
from intake import LENGTH, converted, read_number

ASK = re.compile(
    r"为什么|为何|怎么选|哪个好|哪个更|哪种更|哪一个|哪项|差多少|差别|区别|对比|比较|优劣|优缺点|"
    r"取舍|建议|解释|解读|分析|优化|减重|轻量|轻一点|尽量轻|更轻|最轻|省料|少弯|硬一点|刚度|"
    r"(?:减小|减少|更小的|降低)(?:下挠|挠度)|(?:挠度|下挠)(?:更小|尽量小|小一点)|"
    r"余量|预留|(?:质量|重量)(?:预算|上限|不超过|不能超过|不大于|≤|不限)|预算|不限质量|能用吗|安全吗|能生产吗|强度够|达标吗"
)
EDIT = re.compile(r"改成|改为|增加|减少到|设为|更换|换成|新增|移除|去掉|撤回|添加|删除|新题[:：]")
NUM = r"(?:\d+(?:\.\d+)?|\.\d+)"
BUDGET = re.compile(rf"(?:质量|重量|总重|重|预算)(?:上限|预算)?(?:不超过|不能超过|最多为?|至多|限制在|控制在|不大于|<=|≤|为|是|:|=)?({NUM})(kg|公斤|千克|g|克)(?![a-zA-Z/])(?:以内|以下)?", re.I)
RESERVATION = re.compile(r"(\d{1,2})%")
CANDIDATE = re.compile(rf"({NUM})(毫米|厘米|cm|mm)?", re.I)


def budget_kg(pair):
    value, unit = pair
    return read_number(value, -3 if unit.lower() in ("g", "克") else 0)


def compact_query(text):
    """保留数值边界，避免 1 2 kg 被当作 12 kg，或上标并入原数值。"""
    if any(unicodedata.category(c) in ("Nl", "No", "Cf", "Cs") for c in text):
        raise ValueError("请使用普通数字，去掉上标、圈号或隐藏字符。")
    normal = unicodedata.normalize("NFKC", text)
    if re.search(r"(?<=[\d.])\s+(?=\d|\.\d)", normal):
        raise ValueError("数字中间有空格。请写成一个明确数值，多个尺寸请用逗号分开。")
    return re.sub(r"\s+", "", normal)


def is_question(text):
    if text.lstrip().startswith(("新题：", "新题:")):
        return False
    # 完整新题常以“哪种最轻”结束，保留原有的整题解析入口。
    if re.search(r"悬臂梁|实心矩形", text) and len(re.findall(NUM, text)) >= 3:
        return False
    return bool(ASK.search(text) or re.search(r"相比|怎么改进|如何改进|有什么办法|还能轻|哪个合适", text))


def answer_query(text, inputs, previous, selected, last_pair=None):
    t = compact_query(text)
    if len(text) > 240 or not t:
        raise ValueError("请用 240 字以内的问题指定要解释的方案或目标。")
    if EDIT.search(t):
        raise ValueError("请把改参数和问结果分开发送。本次没有修改任何参数。")
    if re.search(r"安全|能用|生产|强度|屈服|寿命|疲劳|断裂|许用|成本|价格|造价|最便宜|加工|焊接|均布|简支|自重|力矩|中空|空心|换材料", t):
        raise ValueError("本例只能比较已有工况下的质量、下挠和弯曲正应力，不能判断生产安全、强度或成本。")
    if re.search(r"[①-⑩²³]", text) or re.search(
            r"(?:不想|不需要|不用|不要|别|不考虑|不再)(?:减|优|留|预留|考虑|更|刚|重|轻)|"
            r"严格|小于|(?<!不)大于|[<>](?!=)|>=|≥|[-+±~]", t):
        raise ValueError("请明确一个目标。质量上限和挠度上限都包含等号。")
    cap, mode, spare = previous.budget, previous.mode, previous.reserve
    if re.search(r"不限质量|(?:质量|重量|预算)(?:不限|不设上限)", t):
        cap = None
        t = re.sub(r"不限质量|(?:质量|重量|预算)(?:不限|不设上限)", "", t)
    budgets = BUDGET.findall(t)
    if len(budgets) > 1:
        raise ValueError("请只给一个质量预算，单位 kg。")
    if budgets:
        cap = budget_kg(budgets[0])
        t = BUDGET.sub("", t)
    if re.search(r"公斤|千克|kg|预算|(?:质量|重量)(?:上限|不超过|不大于|不能超过)", t, re.I):
        raise ValueError("请写明质量上限，例如「质量不超过 3 kg」。")
    reserve = RESERVATION.findall(t)
    if len(reserve) > 1 or "%" in t and (not reserve or not re.search(r"余量|预留|留出", t)):
        raise ValueError("请用 1 至 99 的整数百分比指定挠度余量。")
    light = re.search(r"减重|轻量|更轻|轻一点|尽量轻|最轻|质量优先|省料", t)
    stiffness = re.search(r"少弯|刚度|更硬|硬一点|(?:减小|减少|降低)(?:下挠|挠度)|(?:下挠|挠度)(?:更小|尽量小|小一点|最小)", t)
    if reserve:
        if not 1 <= int(reserve[0]) <= 99 or re.search(r"[\d.]\d{2}%|\.\d+%", t) or stiffness:
            raise ValueError("请单独指定 1 至 99 的整数余量百分比。")
        mode, spare = RESERVE, int(reserve[0])
        t = RESERVATION.sub("", t)
    elif light and stiffness and "比较" not in t and "对比" not in t:
        raise ValueError("请明确优先减重还是减小下挠，也可指定要保留的挠度余量。")
    elif stiffness:
        mode, spare = STIFF, 0
    elif light:
        mode, spare = LIGHT, 0
    if re.search(r"\d+(?:\.\d+)?(?:[a-zA-Z]+|[\u4e00-\u9fff]*米)", t, re.I):
        if re.search(r"\d(?:N|kN|牛|GPa|MPa|米|g|克)|(?:宽度|梁长|上限|限制|挠度|下挠)(?:为|到|≤|是|限制在)?\d", t, re.I):
            raise ValueError("请只指定已确认的候选高度。改载荷、尺寸或挠度上限后需重新计算。")
    values = CANDIDATE.findall(t)
    if len(values) > 2:
        raise ValueError("每次最多比较两个已确认的候选高度。")
    if values and not re.search(r"高|推荐|比较|对比|选|哪|区别|取舍|差|达标|超限|优劣|优缺点|为什么|为何|分析|解读|解释|怎么样|如何", t):
        raise ValueError("请写明要比较的候选高度，例如「比较 30 和 40 mm」。")
    first, second = last_pair or (selected, None)
    if values:
        unit = values[-1][1] or "mm"
        heights = [converted(x, u or unit, LENGTH) for x, u in values]
        first, second = heights[0], heights[1] if len(heights) == 2 else None
    return review_design(inputs, Goal(mode, spare, cap, previous.step), focus=first, peer=second)
