"""整机瞬态分析的输入与序列化。基础命令不依赖 NumPy 或 SciPy。"""
from dataclasses import dataclass, asdict
import json
from rotor_input import _fields
from shaft import _within


PARAMS = (
    ("duration",.01,86400,"加载和保温时间 s"),
    ("cooling",0,86400,"卸载散热时间 s"),
    ("scale",0,12,"机械载荷倍率"),
    ("bearing_fit",.1,100,"轴承内圈直径过盈 μm"),
    ("tangent",1,1e6,"切向刚度密度 N/mm³"),
    ("specific",50,5000,"比热容 J/(kg·K)"),
    ("hardening",0,1e5,"等向硬化模量 MPa"),
    ("conversion",0,1,"塑性功转热比例"),
)

NOTE = ("仅供整机轴系教学复核。阶梯轴、双轮毂和两端支承共同求解。"
        "轴承等效为内圈，隔圈与内圈共节点，平键等效为扭簧。"
        "采用小滑移、准静态力学与瞬态热传导，忽略滚动体、齿形、键槽、磨损、大变形和断裂。"
        "塑性、开缝和滑移均需另行工程复核，不能据此定型或试车。")


@dataclass(frozen=True)
class AdaptOptions:
    rounds: int = 3
    tolerance: float = 5.
    cross: bool = False
    max_sectors: int = 24

    def __post_init__(self):
        if type(self.rounds) is not int or not 1<=self.rounds<=5:
            raise ValueError("自适应加密轮数应为 1 至 5 的整数。")
        _within(self.tolerance,.1,20,"相邻轮变化阈值 %")
        if type(self.cross) is not bool:
            raise ValueError("周向复核开关无效。")
        if type(self.max_sectors) is not int or self.max_sectors not in (12,16,24,32):
            raise ValueError("周向复核上限可选 12、16、24 或 32 段。")


@dataclass(frozen=True)
class Schedule:
    duration: float = 60
    cooling: float = 30
    scale: float = 1
    bearing_fit: float = 12
    tangent: float = 1000
    specific: float = 460
    hardening: float = 1500
    conversion: float = .9
    steps: int = 6
    level: int = 2
    order: int = 1

    def __post_init__(self):
        for key,lo,hi,name in PARAMS:
            _within(getattr(self,key),lo,hi,name)
        if type(self.steps) is not int or not 2 <= self.steps <= 80:
            raise ValueError("加载步数应为 2 至 80 的整数。")
        if type(self.level) is not int or self.level not in (2,4):
            raise ValueError("整机接触网格等级可选 2、4。")
        if type(self.order) is not int or self.order not in (1,2):
            raise ValueError("整机单元阶次可选 1 或 2。")
        if self.order==2 and self.level!=2:
            raise ValueError("二次单元请从整机网格等级 2 开始，可另行自适应加密。")

    def timeline(self, *, half_step=False):
        # 在原来的折点之间插入半步。重算步数会移动奇数步的卸载终点。
        previous = 0.
        for dt,factor,hot in self._increments():
            if half_step:
                dt *= .5
                yield dt,(previous+factor)*.5,hot
            yield dt,factor,hot
            previous = factor

    def _increments(self):
        ramp = max(1,self.steps//2)
        for i in range(1,self.steps+1):
            yield self.duration/self.steps,self.scale*min(i/ramp,1),True
        if self.cooling:
            n = max(2,round(self.steps*self.cooling/self.duration))
            n = min(n,self.steps)
            for i in range(1,n+1):
                yield self.cooling/n,self.scale*max(0,1-i/max(1,n//2)),False


def encode_cycle(cfg):
    values = asdict(cfg)
    if cfg.order==1:
        del values["order"]  # 保持已有八节点复算包逐字节兼容
    return json.dumps(values,indent=2,allow_nan=False).encode("ascii")


def read_cycle(raw):
    try:
        if type(raw) is not bytes or len(raw)>8192:
            raise ValueError
        obj = json.loads(raw.decode("utf-8-sig"),object_pairs_hook=_fields)
        if type(obj) is not dict or (set(obj)|{"order"})!=set(asdict(Schedule())):
            raise ValueError
        return Schedule(**obj)
    except (ValueError,TypeError,RecursionError,OverflowError):
        raise ValueError("请使用完整的 cycle.json，核对参数范围。最大 8 KiB。") from None
