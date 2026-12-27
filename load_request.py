"""联合选型里的独立工况和名义弯曲屈服参数，严格区分新增、替换和删除。"""
from dataclasses import replace
import re

from design_query import compact_query, NUM
from intake import read_number
from load_cases import Load, POINT, UNIFORM, Combination
from portfolio import STEEL, INOX, AL, OWN

_PREFIX = re.compile(r"^(?:请|再|帮我|把|将)+")
_TRIGGER = re.compile(r"^(?:增加工况|新增工况|添加工况|删除工况|工况\d|清空附加工况|"
                      r"增加组合|新增组合|添加组合|组合\d|删除组合|清空组合|"
                      r"清除附加工况|安全系数|要求安全系数|关闭强度校核|屈服强度|校核强度|强度校核)")
_LIMIT = re.compile(rf"^(.*?)[,、;](?:端部|自由端)?(?:下挠|挠度)(?:上限)?(?:为|不超过|≤|<=|:|=)?({NUM})(?:mm|毫米)$",re.I)
_FORCE = re.compile(rf"(?:自由端|端部)?(?:向下)?(?:集中力|载荷|端力)?(?:为)?({NUM})(?:N|牛)",re.I)
_DIST = re.compile(rf"(?:距|距离)固定端({NUM})(?:mm|毫米)(?:处)?",re.I)
_UNIFORM = re.compile(rf"(?:全长)?均布(?:载荷|荷载)?(?:为)?({NUM})(N/mm|N/m|牛/毫米|牛/米)",re.I)
_MATERIALS = {
    STEEL: ("结构钢","钢"), AL: ("6060铝合金","铝合金","铝"),
    INOX: ("304不锈钢","304/304L不锈钢","不锈钢"), OWN: ("自定材料","自定义材料"),
}


def requested(text):
    t = _PREFIX.sub("", re.sub(r"\s+","",text))
    return bool(_TRIGGER.match(t)) or any(t.startswith(alias+"屈服")
                                         for aliases in _MATERIALS.values() for alias in aliases)


def _load(body):
    result = _LIMIT.fullmatch(body)
    if not result:
        raise ValueError("请把载荷与自由端下挠上限写在一起，例如「新增工况，集中力120 N，下挠上限1 mm」。")
    data, cap = result[1], read_number(result[2])
    if m := _UNIFORM.fullmatch(data):
        return Load(UNIFORM, read_number(m[1], -3 if m[2].lower() in ("n/m","牛/米") else 0), cap)
    if m := _FORCE.fullmatch(data):
        return Load(POINT, read_number(m[1]), cap)
    parts = re.split(r"[,、;]", data)
    if len(parts) == 2:
        for distance, force in (parts, parts[::-1]):
            d, f = _DIST.fullmatch(distance), _FORCE.fullmatch(force)
            if d and f and not re.search("自由端|端部|端力", force):
                return Load(POINT, read_number(f[1]), cap, read_number(d[1]))
    raise ValueError("请指定一个独立载荷，例如「距固定端300 mm，集中力180 N」或「全长均布载荷0.25 N/mm」。")


def weights(text):
    items = re.split(r"[,、]",compact_query(text))
    if not all(re.fullmatch(NUM,x,flags=re.ASCII) for x in items):
        raise ValueError("请按工况顺序填写非负系数，用逗号分隔，未加载项写 0。")
    return tuple(read_number(x) for x in items)


def _combination(t,space):
    items = list(space.checks.combinations)
    if t=="清空组合":
        items.clear()
    elif m:=re.fullmatch(r"删除组合(\d+)",t):
        if not 1<=int(m[1])<=len(items):
            raise ValueError("请核对要删除的组合编号。")
        items.pop(int(m[1])-1)
    else:
        m = re.fullmatch(r"(?:(?:新增|添加|增加)组合|组合(\d+)(?:改成|改为))[:,]?(?:系数)?(.+)",t)
        if not m or not (row:=_LIMIT.fullmatch(m[2])):
            raise ValueError("请提供每个工况的系数及本组合下挠上限，如「新增组合，系数1、0、1，下挠上限0.7 mm」。")
        combo = Combination(weights(row[1]),read_number(row[2]))
        if m[1]:
            if not 1<=int(m[1])<=len(items):
                raise ValueError("请核对要修改的组合编号。")
            items[int(m[1])-1] = combo
        else:
            items.append(combo)
    return replace(space,checks=replace(space.checks,combinations=tuple(items)))


def edit(text, space):
    """仅响应完整短句，保留未修改的工况与校核条件。"""
    t = _PREFIX.sub("", compact_query(text).rstrip("。"))
    settings = space.checks
    extra = list(settings.extra)
    if "组合" in t:
        return _combination(t,space)
    if t in ("清空附加工况","清除附加工况"):
        return replace(space, checks=replace(settings, extra=()))
    if t == "关闭强度校核":
        return replace(space, checks=replace(settings,factor=None,yields=()))
    if match := re.fullmatch(r"(?:增加|新增|添加)工况[,、;:]?(.+)", t):
        extra.append(_load(match[1]))
    elif match := re.fullmatch(r"(?:删除工况(\d+)|工况(\d+)(?:改为|改成|[:，,])(.+))",t):
        i = int(match[1] or match[2]) - 2
        if not 0 <= i < len(extra):
            raise ValueError("请核对附加工况编号。工况 1 来自原题，只能在侧栏改动。")
        if match[1]:
            extra.pop(i)
        else:
            extra[i] = _load(match[3])
    else:
        return _strength(t,space)
    return replace(space, checks=replace(settings, extra=tuple(extra)))


def _strength(text, space):
    fields = re.split(r"[,、;]", re.sub(r"^(?:强度校核|校核强度)[,:]?", "", text))
    factor = None
    values = {}
    for token in fields:
        m = re.fullmatch(rf"(?:要求)?安全系数(?:改为|改成|至少|不小于|≥|>=|为|=|:)?({NUM})", token)
        if m and factor is None:
            factor = read_number(m[1])
            continue
        m = re.fullmatch(rf"(.*?)(?:屈服强度|屈服)(?:为|改为|改成|:|=)?({NUM})MPa",token,re.I)
        if not m:
            raise ValueError("请指定安全系数和每种材料的屈服强度，如「安全系数2，结构钢屈服强度235 MPa」。")
        name = next((k for k,aliases in _MATERIALS.items() if m[1] in aliases),None)
        if not m[1] and len(space.materials)==1:
            name = space.materials[0].name
        if not name or name in values:
            raise ValueError("请为每个选中材料写明唯一的屈服强度和单位 MPa。")
        values[name] = read_number(m[2])
    previous = space.checks
    required = previous.factor if factor is None else factor
    if required is None:
        raise ValueError("请同时指定要求的安全系数。")
    strengths = {**dict(previous.yields), **values}
    return replace(space, checks=replace(previous,factor=required,yields=tuple(strengths.items())))
