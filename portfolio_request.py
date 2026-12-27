"""分离联合选型与原题。只读取明确材料、几何和数值，未识别的限制不自动放弃。"""
from dataclasses import dataclass, replace
import re

from design_query import NUM, compact_query
import load_request
from intake import read_number
from plan_request import parse, normalize, requested, _read_widths, _MM
from portfolio import (Space, CARDS, BY_NAME, STEEL, AL, INOX, OWN, SHAPES, RECT, BOX, PIPE, ROUND, I,
                       CIRCULAR, HOLLOW)

_LABELS = {
    INOX: r"(?:(?:304(?:/304L|L)?)?不锈钢|(?<![\d.])304(?:/304L|L)?(?=[,、。;和或与及]|$))",
    AL: r"(?:(?:ENAW-?)?6060(?:铝合金|铝材|铝|(?=[,、。;和或与及]|$))|铝合金|铝材|铝)",
    STEEL: r"(?:结构钢|钢材|钢)",
    OWN: r"(?:自定[义]?材料|原题材料|原材料|当前材料)",
    BOX: r"(?:空心矩形(?:管)?|中空矩形|矩形空心管|矩形管|矩管)",
    RECT: r"(?:实心矩形|矩形实心梁|矩形实心|矩形)",
    PIPE: r"(?:空心圆(?:管)?|中空圆(?:管)?|圆形管|圆管)",
    ROUND: r"(?:实心圆(?:棒|形)?|圆实心|圆棒|圆杆)",
    I: r"(?:工字形(?:截面)?|工字型(?:截面)?|I形截面|I型截面|工型截面)",
}
_NAMES = re.compile("|".join(f"(?P<n{i}>{pattern})" for i, pattern in enumerate(_LABELS.values())), re.I)
_JOINT = re.compile(r"(?:进行|做)?(?:联合选型|综合选型|材料选[型择]|选材料|选材|多材料|多截面|截面选型|截面形式|材料和截面|材料与截面)")
_STRONG = re.compile(r"铝|不锈钢|结构钢|钢管|矩形管|矩管|圆管|圆棒|圆杆|空心矩形|实心圆|工字|壁厚|净宽|空心截面|实心截面|管材|自定[义]?材料|(?:用|选|考虑|比较|只看)钢")
_WALLS = re.compile(rf"(?:等厚|壁厚|厚度|板厚)(?:可选|分别为|选|取|为|改成|改为|:|=)?({NUM}(?:{_MM}?[,、/和或]{NUM})*){_MM}", re.I)
_CLEARANCE = re.compile(rf"(?:安装净宽|净宽|最大外宽|外宽上限|安装宽度)(?:为|不超过|上限为?|≤|<=|:|=)?({NUM}){_MM}", re.I)
_BORE = re.compile(
    rf"(?:内孔(?:净空|净径|直径)?(?:至少|不小于|为|≥|>=|:|=)?|"
    rf"(?:梁内|内部|中间|管内)?(?:要求|需要|必须|要)?(?:能|可)?(?:穿过|通过|容纳|穿入|穿)(?:一根|一束)?(?:直径为?|外径为?|[ΦØ⌀])?)"
    rf"({NUM}){_MM}(?:的)?(?:线缆|电缆|线束|导线|圆棒|圆杆|圆形物体|圆)?", re.I)
_CLEAR_BORE = re.compile(r"取消内孔(?:限制|要求)|内孔不限")
_WIRING = re.compile(r"(?:梁内|内部|中间|管内)?(?:要求|需要|必须|要)?(?:能|可)?(?:穿线|走线)(?=[,。;!?]|$)")
_CLEAR = re.compile(r"(?:安装)?净宽不限|取消净宽限制")
_DIMS = re.compile(rf"(?<![\d.])(?:尺寸(?:为|取)?)?({NUM})[×x*]({NUM})(?:[×x*]t?({NUM}))?{_MM}",re.I)
_DIA = re.compile(rf"(?:尺寸(?:为|取)?)?[ØΦ⌀]({NUM})(?:[×x*]t?({NUM}))?{_MM}",re.I)
_ALL_STOCKS = re.compile("全部内置材料|所有内置材料|全部材料|所有材料|材料不限")
_ALL_SHAPES = re.compile("全部截面|所有截面|截面不限")
_ALL_PAIRS = re.compile("全部组合|所有组合|取消配对限制|不限配对|自由组合")
_WALL_WORD = re.compile("壁厚|厚度|板厚|等厚")
_FOLLOW = re.compile(r"^(?:请|改成|改为|换成|这次|再|只|设置|把)*(?:宽度?|外径|直径|高度?|厚度|安装|预留|留出|尺寸|[ØΦ⌀]|\d+(?:\.\d+)?[×x*]|"
                     r"下挠|挠度|质量|重量|预算|步长|外宽|最大外宽|净宽|排名|优先|只用|取消净宽|材料|截面|刚度|"
                     r"重新选|折中|均衡|兼顾|尽量轻|想要更轻|轻量化|减重)")
_PREFERENCE = re.compile(r"轻便|轻巧|轻一点|抬起来|携带|不费力|搬动|不易弯|容易弯|更挺|别塌|少弯|不下垂|挺一点|更轻")
_UNKNOWN = re.compile(r"合金|不锈|碳钢|低碳|铸造|钛|铜|镁|铸铁|木|塑料|玻璃|纤维|复材|镀|型材|槽|角铁|型钢|板材|焊接|涂层|耐温|耐水|防锈|材质|牌号|硬度|孔径|抗压|扭矩|承载力|寿命")
_BAD = re.compile(r"不要|不用|不想|不含|不考虑|排除|除了?|去掉|移除|增加|再加|添加|新增|"
                  r"取消材料|不选|不锈钢以外|以外|不允许|不得|禁止|无缝|焊|价格|预算成本|成本|便宜|安全|屈服|强度|"
                  r"承载|冲击|应力|耐蚀|耐腐蚀|腐蚀|耐热|稳定性|抗扭|抗疲劳|生产|加工|库存|自重|承重|简支|均布")
_SPLIT = re.compile(r"^(?:请|再|然后|帮我|给我|同时|并|自动|智能|AI)*(?:联合选型|综合选型|选材|比较|推荐|"
                    r"生成|多材料|多截面|材料选[型择]|截面选型|对比|仅用|只用|用|选择|考虑)")


@dataclass(frozen=True)
class Choice:
    space: Space
    inferred: bool


def question_option(text):
    """只问某种材料或截面时返回标准名称。含有修改要求的句子不按原排名回答。"""
    t = normalize(text).strip("。?!？")
    q = re.fullmatch(r"(?:(?:为什么|为何)(?:不选用|不推荐|不用|不选|选用|推荐|选)(.+?)|"
                     r"(?:如果|那)?(?:换成|换用|改用|用)?(.+?)(?:会怎么样|会怎样|怎么样|如何|呢))",t)
    if q:
        token = q[1] or q[2]
        match = _NAMES.fullmatch(token)
        if match:
            return list(_LABELS)[match.lastindex-1]
    return None


def complete_opening(prior,text):
    """只在追问走线净空后，才把带单位的单个尺寸接回原要求。"""
    if not prior:
        return None
    try:
        earlier,answer=compact_query(prior),compact_query(text).rstrip("。")
    except ValueError:
        return None
    if len(_WIRING.findall(earlier))!=1:
        return None
    if match := re.fullmatch(rf"(?:内孔|直径|至少|外径)?({NUM}){_MM}",answer,re.I):
        return _WIRING.sub(f"内孔至少{match[1]}mm",earlier)
    return None


def joint_request(text, *, active=False):
    t = normalize(text)
    if load_request.requested(t):
        return True
    if t.startswith("新题:") or re.search("悬臂梁|集中力|载荷|梁长|弹性模量|密度", t):
        return False
    return bool(_JOINT.search(t) or _STRONG.search(t) or _ALL_PAIRS.search(t)
                or re.search(r"内孔|穿线|走线|线束|电缆|穿过|线缆",t)
                or active and (_NAMES.search(t) or _FOLLOW.match(t) or _PREFERENCE.search(t)
                               or requested(t, active=True)))


def split_joint(text):
    for token in re.finditer(r"[。！？!?；;\n，,]", text):
        before, tail = text[:token.end()], text[token.end():].strip()
        if (re.search("悬臂梁|载荷|集中力|挠度|下挠", before) and _SPLIT.match(normalize(tail))
                and joint_request(tail)):
            return before, tail
    return text, ""


def choose(text, previous=Space(), *, own=None, use_ai=False):
    if not text.strip() or len(text) > 300 or "§" in text:
        raise ValueError("请用 300 字以内的短句说明材料与截面要求。")
    t = compact_query(text)
    if load_request.requested(t):
        return Choice(load_request.edit(t,previous),False)
    if _BAD.search(t):
        raise ValueError("请单独列出要保留的材料或截面。要校核弯曲屈服，请另发安全系数与材料屈服强度。"
                         "不判断整体安全、成本或制造条件。")
    if re.search(r"(?<![\d.])(?!6060)\d{4}(?:-?T\d+)?铝", t, re.I):
        raise ValueError("内置铝合金为 6060。其他牌号请用自定材料并填写对应的弹性模量与密度。")
    t = re.sub(r"(?<=钢)管(?!材)|(?<=铝)管(?!材)|(?<=铝合金)管(?!材)", "管材", t)
    t = re.sub(r"空心截面|中空截面|管材|管状截面", "矩形管、圆管", t)
    t = re.sub(r"实心截面|实心(?=[,。]|$)", "实心矩形、实心圆", t)
    t = re.sub(r"圆形截面", "实心圆、圆管", t)
    t = re.sub(r"把(?=宽度?|高度?|外宽|直径|外径|净宽|步长|壁厚|厚度)", "", t)
    t = re.sub(r"(宽度?|高度?|外宽|直径|外径|净宽|步长)(?:改成|改为|换成|设为)", r"\1", t)
    t = re.sub(r"更换(?:成|为)?", "换成", t).replace("只有","只用")
    t = re.sub(r"(?:质量|重量|取)(?:尽量轻|最轻)", "尽量轻", t)
    t = t.replace("·",",")
    new = {}
    openings = _BORE.findall(t)
    if len(openings) + len(_CLEAR_BORE.findall(t)) > 1:
        raise ValueError("请只指定一个需要通过的圆形外径。")
    if openings or _CLEAR_BORE.search(t):
        new["bore"] = read_number(openings[0]) if openings else None
        t = _BORE.sub(",", _CLEAR_BORE.sub(",",t))
    if re.search(r"内孔|穿线|走线|线束|电缆|穿过|线缆",t):
        raise ValueError("请给出所需的封闭内孔尺寸，例如「梁内要穿过直径18 mm的线束」。请自行计入装配间隙。")
    if _DIA.search(t) and _DIMS.search(_DIA.sub("",t)):
        raise ValueError("请一次指定一种截面尺寸。")
    if _DIA.search(t):
        t = _DIA.sub(lambda x: f",外径{x[1]}mm"+(f",壁厚{x[2]}mm" if x[2] else ""), t)
    elif _DIMS.search(t):
        if not any(k in t for k in ("矩形","工字","矩管")) and any(k in CIRCULAR for k in previous.shapes):
            raise ValueError("请在宽 × 高前写明截面，如「矩形管 20 × 40 × t2 mm」。")
        t = _DIMS.sub(lambda x: f",宽{x[1]}mm,高{x[2]}mm"+(f",壁厚{x[3]}mm" if x[3] else ""), t)
    clear = _CLEAR.search(t)
    limit = _CLEARANCE.findall(t)
    if len(limit) + len(_CLEAR.findall(t)) > 1:
        raise ValueError("请只给一个安装净宽上限。")
    if clear or limit:
        new["clearance"] = read_number(limit[0]) if limit else None
        t = _CLEARANCE.sub(",", _CLEAR.sub(",", t))
    walls = _WALLS.findall(t)
    if len(walls) > 1:
        raise ValueError("请只给一组壁厚。")
    if walls:
        new["walls"] = _read_widths(walls[0])
        t = _WALLS.sub(",", t)
    if _WALL_WORD.search(t):
        raise ValueError("请注明壁厚的单位，例如壁厚 1、2 mm。")
    all_materials, all_shapes = _ALL_STOCKS.search(t), _ALL_SHAPES.search(t)
    t = _ALL_STOCKS.sub(",", _ALL_SHAPES.sub(",", t))
    unrestricted = _ALL_PAIRS.search(t)
    t = _ALL_PAIRS.sub(",",t)
    tokens = list(_NAMES.finditer(t))
    hits = [list(_LABELS)[m.lastindex-1] for m in tokens]
    shapes = tuple(x for x in hits if x in SHAPES)
    stocks = tuple(x for x in hits if x not in SHAPES)
    linked = [(hits[i],hits[i+1]) for i,m in enumerate(tokens[:-1])
              if hits[i] not in SHAPES and hits[i+1] in SHAPES
              and t[m.end():tokens[i+1].start()] in ("","的","配","配对","制")]
    if len(linked)>=2 and not unrestricted:
        if len(linked)*2 != len(hits):
            raise ValueError("材料与截面配对不完整，请逐对列出，例如「钢圆管和铝矩形管」。")
        new["pairs"] = tuple(linked)
        stocks = tuple(dict.fromkeys(stocks))
        shapes = tuple(dict.fromkeys(shapes))
    elif unrestricted:
        new["pairs"] = ()
    if all_materials and stocks or all_shapes and shapes:
        raise ValueError("请明确要全部选项，还是只用列出的材料或截面。")
    if OWN in stocks and not own:
        raise ValueError("自定材料需要先提供弹性模量和密度。")
    if stocks or all_materials:
        new["materials"] = CARDS if all_materials else tuple(own if x == OWN else BY_NAME[x] for x in stocks)
    if shapes or all_shapes:
        new["shapes"] = SHAPES if all_shapes else shapes
    if previous.pairs and "pairs" not in new and ("shapes" in new or "materials" in new):
        ms = {m.name for m in new.get("materials",previous.materials)}
        ks = set(new.get("shapes",previous.shapes))
        keep = tuple((m,k) for m,k in previous.pairs if m in ms and k in ks)
        if (not keep or "materials" in new and ms != {m for m,k in keep}
                or "shapes" in new and ks != {k for m,k in keep}):
            raise ValueError("与原配对不符。请重列允许的配对，或先发「取消配对限制」。")
        new["pairs"] = keep
        new["materials"] = tuple(m for m in new.get("materials",previous.materials)
                                 if m.name in {x for x,_ in keep})
        new["shapes"] = tuple(k for k in new.get("shapes",previous.shapes) if k in {x for _,x in keep})
    selected = new.get("shapes", previous.shapes)
    if walls and all(x not in HOLLOW for x in selected):
        raise ValueError("当前仅有实心截面，不使用壁厚。若需空心件请选择管材。")
    t = _NAMES.sub("§", t)
    t = re.sub(r"(?<=§)(?:配对|配|制)(?=§)", "", t)
    if _UNKNOWN.search(t):
        raise ValueError("存在未识别的材料、截面或性能要求。请明确内置材料或使用自定材料，并单独说明质量与刚度目标。")
    if use_ai:
        t = t.replace("更轻便","轻便").replace("更轻巧","轻巧")
    if re.search(r"(?:外径|直径)", t) and any(x not in CIRCULAR for x in selected):
        raise ValueError("外径范围只适用于圆截面。混合比较时请写「高度20到40 mm」，作为统一高度和外径范围。")
    if "宽" in t and all(x in CIRCULAR for x in selected):
        raise ValueError("圆截面只按外径取值。请用「外径20到40 mm」或「净宽30 mm」。")
    t = re.sub(r"(?:外径|直径|外高|高度?或外径)", "高度", t)
    t = re.sub(rf"高(?:度)?(?:取|为|:|=)?({NUM}){_MM}(?!到|至|~|—|–|-)", r"高度\1到\1mm", t, flags=re.I)
    t = t.replace("外宽", "宽").replace("重新选型", "联合选型")
    t = re.sub(r"(?:材料|截面(?:形式)?|方案)?(?:改用|换用|只用|仅用|换成|改成|改为|只看|只选|选用|采用|仅考虑|只考虑|"
               r"考虑|使用|用|可选|选|为|是|比较|对比|比一比|限定为|只保留|保留|:)(?=§)", "", t)
    t = _JOINT.sub("", t)
    t = re.sub(r"材料|截面形式|截面类型|联合优化|尺寸优化|对比|比较|比一比|先比|只要|只|以及|及|§|要求|哪[个种]更?好|哪[个种]更?合适", ",", t)
    t = re.sub(r"(?<=,)[与或、/]+|[与或、/]+(?=,)", ",", t)
    t = re.sub(r"(?<=,)截面(?=,|。|$)", "", t)
    t = re.sub(r"[,，]+", ",", t).strip(",。")
    intent = parse(t or "生成方案", previous.search, use_ai=use_ai)
    if "materials" in new and previous.checks.factor is not None:
        new["checks"] = previous.checks.subset({m.name for m in new["materials"]})
    return Choice(replace(previous, search=intent.search, **new), intent.inferred)
