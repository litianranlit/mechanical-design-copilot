"""联算输入是普通 JSON，只存数值、选项和查看位置，不信任外部结果。"""
from dataclasses import asdict
import json

from rotor import Settings, Layout
from rotor_fem import Boundary
from rotor_life import Bearing, Fit, Curve, Schedule
from shaft import Spec, Drive, ParallelKey, SpurGears, Factors

FORMAT = "rotor-study-1"
MAX_INPUT = 32768


def _selection(spec, diameter, case):
    if type(diameter) not in (int, float) or diameter not in spec.diameters:
        raise ValueError("查看直径须在本轮候选中。")
    if type(case) is not int or not 1 <= case <= len(spec.combos):
        raise ValueError("请核对载荷组合编号。")


def encode(spec, settings, diameter, case):
    settings.duty.check(spec)
    _selection(spec, diameter, case)
    data = dict(format=FORMAT, shaft=asdict(spec), settings=asdict(settings),
                diameter=diameter, case=case)
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode("utf8")


def _fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("重复字段")
    return result


def decode(raw):
    if type(raw) is not bytes or len(raw) > MAX_INPUT:
        raise ValueError("轴系输入文件须小于等于 32 KiB。")
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_fields)
        spec = dict(data["shaft"])
        if not isinstance(spec["diameters"], list) or not 1 <= len(spec["diameters"]) <= 60:
            raise ValueError
        if type(spec["combos"]) is not list or not 1 <= len(spec["combos"]) <= 8:
            raise ValueError
        spec["diameters"] = tuple(spec["diameters"])
        spec["combos"] = tuple(Factors(**c) for c in spec["combos"])
        for key, cls in (("drive", Drive), ("key", ParallelKey), ("gears", SpurGears)):
            if spec[key] is not None:
                spec[key] = cls(**spec[key])
        s = Spec(**spec)
        cfg = data["settings"]
        duty, fit = dict(cfg["duty"]), dict(cfg["fit"])
        if type(duty["shares"]) is not list:
            raise ValueError
        duty["shares"] = tuple(duty["shares"])
        if fit["custom"] is not None:
            fit["custom"] = Bearing(**fit["custom"])
        settings = Settings(Schedule(**duty), Curve(**cfg["curve"]), Fit(**fit),
                            Layout(**cfg["layout"]), Boundary(**cfg["boundary"]))
        d, case = data["diameter"], data["case"]
        # 不接收丢失字段后依赖默认值、附带指令或带既有结论的文件。
        if data != json.loads(encode(s, settings, d, case)):
            raise ValueError
        return s, settings, d, case
    except (KeyError, TypeError, ValueError, IndexError, RecursionError, ArithmeticError):
        raise ValueError("轴系输入格式或数值无效，请核对原始 JSON 中的完整参数与组合。") from None
