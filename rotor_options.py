"""第十阶段可复算设置。导入、预览和基础命令无需加载数值库。"""
from dataclasses import dataclass, asdict
import json

from rotor_input import _fields
from shaft import _within

INPUTS = (
    ("watts1", 0, 2000, "轮毂 1 发热 W"),
    ("watts2", 0, 2000, "轮毂 2 发热 W"),
    ("ambient", -60, 300, "环境与轴段端温 °C"),
    ("reference", -60, 300, "无热应变参考温度 °C"),
    ("conductivity", .1, 500, "导热系数 W/(m·K)"),
    ("expansion", 0, 100, "线膨胀系数 μm/(m·K)"),
    ("transfer", 1, 1e6, "配合面等效热导 W/(m²·K)"),
    ("film", 0, 5000, "外圆对流系数 W/(m²·K)"),
    ("margin", 0, 95, "工作点最小临界间隔 %"),
    ("pressure", .01, 1e4, "局部接触压强上限 MPa"),
    ("temperature", -50, 500, "节点温度上限 °C"),
    ("minimum", 0, 100, "最小受压面积比例 %"),
)

GOALS = ("轻量优先","减振优先","临界间隔优先")
NOTE = ("仅供教学比较。局部三维模型按光轴与光孔、无摩擦小滑移、两端约束、恒定热导和线弹性材料计算。"
        "未建键槽、螺纹或滚动体，未模拟热瞬态、滑动发热或塑性。"
        "转子模型使用冷态配合切线与刚性盘倾转假设。临界交点和目录限速均不能作为安全转速。")


@dataclass(frozen=True)
class Options:
    watts1: float = 48
    watts2: float = 32
    ambient: float = 25
    reference: float = 20
    conductivity: float = 45
    expansion: float = 12
    transfer: float = 2500
    film: float = 35
    margin: float = 20
    pressure: float = 35
    temperature: float = 90
    minimum: float = 80
    level: int = 4
    goal: str = GOALS[0]
    rounds: int = 5

    def __post_init__(self):
        for key, lo, hi, name in INPUTS:
            _within(getattr(self,key),lo,hi,name)
        if type(self.level) is not int or self.level not in (2,4,6):
            raise ValueError("接触网格可选 2、4、6。")
        if type(self.rounds) is not int or not 1 <= self.rounds <= 12 or self.goal not in GOALS:
            raise ValueError("请选择优化目标，迭代预算须为 1 至 12 轮。")


def save_options(cfg):
    return json.dumps(asdict(cfg),ensure_ascii=False,indent=2,allow_nan=False).encode("utf8")


def read_options(raw):
    try:
        if type(raw) is not bytes or len(raw)>8192:
            raise ValueError
        obj = json.loads(raw.decode("utf-8-sig"),object_pairs_hook=_fields)
        if type(obj) is not dict or set(obj) != set(asdict(Options())):
            raise ValueError
        return Options(**obj)
    except (ValueError,TypeError,RecursionError,OverflowError):
        raise ValueError("请使用完整的进阶参数 advanced.json，检查单位和范围，文件最大 8 KiB。") from None
