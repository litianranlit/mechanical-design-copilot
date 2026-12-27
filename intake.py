"""有限中文句式 → 待确认的参数。离线运行，不调用力学求解器。"""
from dataclasses import dataclass, field
from decimal import Decimal, localcontext
import re
import unicodedata

from beam import Beam, positive, validate_heights
from local_tags import nearest
from semantic import Model, annotate, request_json


@dataclass(frozen=True)
class Inputs:
    beam: Beam
    heights_mm: tuple[float, ...]
    max_deflection_mm: float

    def __post_init__(self):
        if not isinstance(self.beam, Beam):
            raise ValueError("缺少梁参数")
        positive("max_deflection_mm", self.max_deflection_mm)
        validate_heights(self.heights_mm)

    def values(self):
        return {**vars(self.beam), "heights_mm": self.heights_mm,
                "max_deflection_mm": self.max_deflection_mm}

    @classmethod
    def from_values(cls, values):
        """核对已按表单单位换算的七项数据。接受 JSON 数组或本地元组，不隐式转换字符串。"""
        if type(values) is not dict or values.keys() != LABELS.keys():
            raise ValueError("输入字段不完整或含未知字段")
        data = values.copy()
        heights, limit = data.pop(HEIGHTS), data.pop(LIMIT)
        if type(heights) not in (tuple, list):
            raise ValueError("候选高度须为数值列表")
        return cls(Beam(**data), tuple(heights), limit)


LENGTH = "length_mm"
WIDTH = "width_mm"
HEIGHTS = "heights_mm"
FORCE = "force_n"
MODULUS = "e_mpa"
DENSITY = "density_kg_m3"
LIMIT = "max_deflection_mm"
LABELS = {
    LENGTH: "伸出长度（mm）", WIDTH: "水平宽度（mm）", HEIGHTS: "竖直候选高度（mm）",
    FORCE: "向下集中力（N）", MODULUS: "弹性模量（MPa）",
    DENSITY: "密度（kg/m³）", LIMIT: "挠度上限（mm）",
}


def read_number(number, shift=0):
    """避免在进入筛选前把不同的十进制输入悄悄合并成同一浮点数。"""
    if len(number) > 64:
        raise ValueError("数字过长，请缩短到 64 个字符以内")
    try:
        exact = Decimal(number)
        if shift:
            with localcontext() as ctx:
                ctx.prec = max(ctx.prec, len(number))
                exact = exact.scaleb(shift)
        value = float(exact)
    except ArithmeticError as exc:
        raise ValueError("数值超出范围") from exc
    if value > 0 and value != float("inf") and Decimal(str(value)) != exact:
        raise ValueError(f"输入精度超出可保留范围，按表单单位会读为 {value}，请核对后明确填写")
    return value


MANUAL_KEYS = str.maketrans("０１２３４５６７８９．Ｅｅ＋－−，", "0123456789.Ee+--,")


def manual_value(key, text):
    """表单里的数值已按标签指定单位。只解析单个字段，不进行力学计算。"""
    if len(text) > 4096:
        raise ValueError("单项输入过长，请缩短到 4096 个字符以内")
    # 限定为全角数字键和常见负号，不能用 NFKC 将 5²、① 等折叠成数值。
    text = text.translate(MANUAL_KEYS)
    parts = re.split(r"[,、]", text) if key == HEIGHTS else [text]
    if any(not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?", part.strip(), re.I) for part in parts):
        hint = "，多个高度用逗号分隔" if key == HEIGHTS else ""
        raise ValueError(f"请按标注单位填写数字{hint}，不带单位符号")
    values = tuple(read_number(part.strip()) for part in parts)
    if key == HEIGHTS:
        validate_heights(values)
        return values
    positive(LABELS[key], values[0])
    return values[0]


def missing_prompt(key):
    return f"请补充{LABELS[key]}。"


@dataclass
class Draft:
    values: dict[str, float | tuple[float, ...]] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)
    issues: dict[str, str] = field(default_factory=dict)
    questions: list[str] = field(default_factory=list)
    blocked: str = ""
    assisted: set[str] = field(default_factory=set)
    examples: dict[str, str] = field(default_factory=dict)

    def origin(self, key):
        if key in self.examples:
            return f"近邻建议（参考「{self.examples[key]}」） · 原文 · {self.sources[key]}"
        prefix = "模型标注 · 原文" if key in self.assisted else "原文"
        return f"{prefix} · {self.sources[key]}"

    def complete(self):
        """供非网页调用者使用。仍需人工核对后才能调用 compare。"""
        if self.blocked or self.questions or self.issues or self.values.keys() != LABELS.keys():
            raise ValueError("工况不支持或仍有待确认的问题")
        return Inputs.from_values(self.values)


# 换算系数均为十的整数次幂。先用十进制换算，避免 0.0004 m 的边界误差。
DISTANCE = {"mm": 0, "毫米": 0, "cm": 1, "厘米": 1, "公分": 1, "m": 3, "米": 3,
            "μm": -3, "um": -3, "微米": -3}
UNITS = {
    LENGTH: DISTANCE, WIDTH: DISTANCE, HEIGHTS: DISTANCE, LIMIT: DISTANCE,
    FORCE: {"n": 0, "牛": 0, "牛顿": 0, "kn": 3, "千牛": 3, "千牛顿": 3},
    MODULUS: {"mpa": 0, "兆帕": 0, "gpa": 3, "吉帕": 3, "pa": -6, "n/mm2": 0},
    DENSITY: {"kg/m3": 0, "千克/立方米": 0, "公斤/立方米": 0,
              "g/cm3": 3, "克/立方厘米": 3},
}
MASS = {"kg", "千克", "公斤", "克", "g"}
UNIT = "|".join(map(re.escape, sorted(MASS.union(*UNITS.values()), key=len, reverse=True)))
NUMBER = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?"
# 长单位一旦匹配就不能回退成短前缀，例如不能从“牛顿/平方米”截取“牛”。
QUANTITY = re.compile(
    rf"(?P<number>{NUMBER})\s*(?P<unit>(?>{UNIT})(?![a-z0-9^·⋅*]|/(?!\d)|每|平方|立方))?", re.I
)
FIELDS = {
    LIMIT: (r"下挠|挠度|挠曲量|允许位移|最大位移|位移上限|δ|"
            r"(?:下垂|下沉|下移)量?的?(?:容许值|允许值|上限|限值)|"
            r"(?:向下|往下)(?:至多|最多)(?:移动|位移)"),
    MODULUS: r"弹性模量|杨氏模量|弹性模数|(?<![a-z])e",
    DENSITY: r"密度|ρ|rho",
    FORCE: r"载荷|荷载|集中力|点力|受力|向下|力值|(?<![a-z])f",
    LENGTH: r"伸出|悬伸|长(?:度)?|跨度|(?<![a-z])l",
    WIDTH: r"宽(?:度)?|(?<![a-z])b",
    HEIGHTS: r"高(?!于)(?:度)?|(?<![a-z])h",
}
FIELD = re.compile("|".join(f"(?P<{key}>{pattern})" for key, pattern in FIELDS.items()))
# 只认完整分句。“沿轴向”可以说明量测方向，“载荷方向”可以说明截面尺寸。
FREE_MEASURE = r"(?:(?:悬臂)?梁的?)?自由段沿着?(?:梁)?轴向(?:测得|量得|测量为)"
SECTION_MEASURE = re.compile(
    r"(?:(?:悬臂)?梁的?)?(?:横)?截面(?:顺着|沿着?)(?:载荷|荷载|集中力)的?方向"
    r"(?:的?尺寸)?(?:为|是|取|量得|测得|=|:)"
)
AXIAL_DISTANCE = re.compile(
    rf"(?:^|(?<=[,。;!?])){FREE_MEASURE}(?={NUMBER}(?:{'|'.join(DISTANCE)})(?:[,。;!?]|$))", re.I
)
# 只消去含义明确的排除语。保留分隔符，避免两侧文字连成新的工况。
OMITTED = r"(?:梁的?)?(?:自重|均布(?:载荷|荷载)|分布力|扭矩|力矩|其他载荷|剪力|剪切变形)"
EXCLUSIONS = re.compile(
    rf"(?:^|(?<=[,。;!?]))(?:这里|本题|本例|梁上)?(?:没有|不采用){OMITTED}(?=[,。;!?]|$)|"
    rf"(?<![不未非能应得可要当需许])(?<![不未]要求)(?:不(?:需要|用)?考虑|不含|不计入?|忽略|无){OMITTED}"
    rf"(?:[和及、]{OMITTED})*(?=[,。;!?]|$)|"
    rf"{OMITTED}(?:忽略不计|不计|不考虑)(?=[,。;!?]|$)"
)
# 按原因分组，便于提示具体问题。显式矛盾优先于任何肯定描述。
_PATTERNS = {
    # 不能仅凭句尾的“宽度”“长度”把其他零件的尺寸套到梁上。
    "尺寸归属": (
        r"(?:加载头|压头|吊具|底座|支架|夹具|夹持段|夹紧段|嵌入段|埋入段|垫块|垫片)"
        r"(?:本身|自身)?的?(?:插入|埋入|水平|竖直|截面|总|有效|装配|外形)*"
        r"(?:长|宽|高|厚|尺寸|间距|直径)|"
        r"(?:装配间隙|初始下沉量|初始挠度|测量误差|预留净空|剩余空间|地面的?距离)"
    ),
    "支承方式": (
        r"(?:另(?:外)?一[端头侧]|右[侧端边]|自由端|[两双][端头侧边])(?:也|还|再|同样|均|都)?"
        r"(?:被|用(?:虎钳|台钳|夹具))?(?:夹死|夹住|固结|锁死|焊死|焊牢|夹紧|固定|固支)|"
        r"(?:左端|固定端|根部)(?:处)?(?:还|也)?(?:允许|可(?:以)?|能|存在|具有|有)(?:自由)?(?:转动|旋转|滑动|移动|柔度)|"
        r"(?:右端|自由端)(?:还|也|另)?(?:要|需要|应当|必须)(?:加|设置)?(?:支撑|支承|固定|约束|夹紧)|"
        r"(?:右端|自由端)(?:放在|搁在|架在)(?:支架|支点|台面)|(?:右端|自由端)(?:用螺(?:丝|栓))?锁死|"
        r"(?:右端|自由端)(?:另有|接有|设有|安装|连接)(?:一个)?弹簧|"
        r"(?:右[端侧边]|自由端)(?:还|再|另|额外)?(?:需|需再|加|增设|设有?|设置|加装|添加)(?:一个)?(?:固|支|夹|约束)|"
        r"左[端侧边](?:并)?(?:不|未|没有|并非)(?:夹紧|夹持|约束)|"
        r"弹簧支[承撑]|弹性支[承撑]|支[承撑]在中部|简支|铰接|铰支|滚支|滚轮|(?<!固定)支座|外伸梁|悬臂板|非悬臂|不是悬臂|"
        r"(?:右[端侧边]|自由端|(?:两|双)[端头侧边])(?:也|均|都|同时)?(?:为|是|采用|必须|需要|要|应当|应)?(?:被)?(?:固|支|夹紧|夹持|约束)|"
        r"左[端侧边](?:并)?没(?:有)?固|固定端(?:并)?(?:不是|不在|并非)左|不允许(?:右端|右侧)自由|"
        r"固定(?:端)?(?:在|位于|为|是)右|右固左自由|左[端侧边](?:是|为)?自由|(?:不|未|非|没有|不是|不采用)(?:左[端侧边])?固"
    ),
    "受力位置": (
        r"(?:施力点|受力点|作用点|加载点|加载位置|受力位置)(?:并)?(?:不在|不是|并非|偏离|离开)(?:梁的?)?(?:端头|端部|末端|自由端|右端|梁端)|"
        r"(?:右端|自由端)(?:并)?(?:不|未|没有)(?:再)?(?:施加|加载|施力|加力|承受)|"
        r"(?:施力点|加力点)(?:改到|改为|在|位于)(?:梁的?)?(?:根部|根端|左端|固定端)|"
        r"(?:靠近|接近|临近)(?:自由端|右端)|梁端(?:以内|以外)|"
        r"中间|中点|跨中|梁中|梁中央|腰部|"
        r"(?:左端|固定端)(?:处)?(?:竖直|垂直)?(?:朝下|向下|往下)?(?:也)?(?:受|加载|施加|承受|作用|加力)|"
        r"(?:受力位置|作用点|加载点|作用|加载|施加)(?:于|在|为|是)(?:左端|固定端)|"
        r"(?:距|距离|离)(?:左端|固定端|右端|自由端)(?:一?半|[\d.])|梁长的一半|自由端附近|(?:自由端|右端)(?:以内|内侧|以外|外侧)|"
        r"(?:自由端|右端)(?:并)?(?:无|不受|没有)(?:力|载荷|荷载)|"
        r"(?:加载点|作用点|受力点|加载位置|受力位置)(?:移到|改到|改为|在|位于)(?:梁的?)?(?:根部|根端|左端|固定端)|"
        r"(?:距离?|离)(?:左[端边侧]|右[端边侧]|自由端|固定端)(?:梁长的?)?[二三四五六七八九十]分之"
    ),
    "方向": (
        r"(?:不一定|未必|不再|不保证|可能不)(?:是|为)?(?:竖直|垂直)?(?:向下|朝下|往下)|偏斜|"
        r"(?:不|并非|非|没有|未)(?:是|再|要|按|应|能|可)?(?:沿着?|朝向?|指向|为|按)(?:[-负]z|z轴?负|竖直向下|向下)|"
        r"(?:[-负]z轴?|z轴?负|向下|朝下|往下)(?:方?向)?(?:的)?(?:反向|相反|偏|正向|正方向)|"
        r"(?:力|荷载|载荷)(?:的)?(?:方向)?(?:改为|为|是|沿着?|指向|朝向|[:=])?"
        r"(?:水平|反向|相反|垂直于?纸面|(?:截面)?宽度方向|梁长方向|[正负+\-]?[xy](?:轴|方向|向|正|负|$)|[+正]z|z轴?正)|"
        r"(?:沿着?|朝|指向|(?<!宽度)(?<!长度)方向(?:为|是|改为|[:=])?)(?:[正负+\-]?[xy](?![a-z])|[正+]z|z轴?正|梁长方向|(?:截面)?宽度方向)|"
        r"(?:[正负+\-]?[xy]|[正+]z|z轴?正)轴?(?:正|负)?(?:方?向)?(?:施力|施加|受力|加载|集中力)|"
        r"(?:反向|相反方向)(?:加载|施力|集中力|受力)|(?:竖直|水平)(?:面|方向)?(?:的)?(?:夹角|成角|成[0-9])|"
        r"[↑↗↖→←↘↙]|(?:向|朝|往)(?:正)?[上左右外内]|(?:由|从|自)下(?:往|向|到|而)上|向下偏|"
        r"上翘|上抬|斜(?:着|向|力|载|下|上)|倾斜|侧向|横向(?:力|集中力|载荷|荷载)|轴向|轴线|"
        r"(?:力|载荷|荷载)(?:方向)?(?:是|为|沿)?水平|水平(?:方向)?(?:受|集中|载荷|力|施力|加载|向下|朝下|往下)|"
        r"(?:水平(?:方向)?(?:为|是)?高度|竖直(?:方向)?(?:为|是)?宽度)|"
        r"高(?:度)?(?:方向)?(?:是|为|沿|沿着)?水平|宽(?:度)?(?:方向)?(?:是|为|沿|沿着)?竖直|截面旋转"
    ),
    "截面": (
        r"(?:截面|梁宽|梁高|宽度|高度)(?:沿(?:着)?(?:梁轴|长度|梁长)(?:方向)?)?(?:逐渐|逐步|线性|渐)?(?:变大|变小|收窄|减小|增大|渐变)|"
        r"实心圆(?:形|杆|柱)?|倒角|打孔|钻孔|通孔|贯穿孔|盲孔|开槽|"
        r"方钢管|矩形钢管|(?:三角|梯|椭圆|多边)形?截面|截面(?:为|是|采用)(?:三角|梯形|椭圆)|"
        r"(?:并非|不是|不采用)(?:一[个根])?(?:实心|矩形)|"
        r"空心|中空|空腹|槽钢|槽形|角钢|[ith][型形]截面|圆柱|薄壁|矩形管|方管|箱[形型]|圆截面|圆形截面|圆杆|圆管|圆钢|工字|"
        r"开孔|挖孔|(?:梁|截面)(?:上)?(?:有孔|带孔)|变截面|变厚度|变宽度|非矩形|不是矩形"
    ),
    "超出梁模型假设": (
        r"(?:材料|梁体|梁)(?:沿(?:梁长|长度)(?:方向)?)?(?:分为|分成|由)[^,。;!?]{0,10}(?:[两二三四五六七八九十多]|[2-9])段|"
        r"剪切(?:引起|产生|造成|导致)的?(?:变形|位移|挠度)|"
        r"(?:材料|密度|弹性模量)(?:沿(?:梁长|长度|高度)(?:方向)?)?(?:分段|不均匀|非均匀|(?:逐渐)?变化)|变密度|"
        r"剪切变形|剪切挠度|非线性|(?<!最)大(?:挠度|变形|转角)|塑性变形|热膨胀|温度载荷|热应力|屈曲"
    ),
    "载荷类型或数量": (
        r"力偶|(?:吊具|挂件|吊钩|附件|配重|夹具|端部设备)的?重量|"
        r"(?:外力|力|载荷|荷载|受力点|加载点)(?:并)?不止一(?:处|个|股|种)|偏心|"
        r"(?:另有|还有|再加|额外施加)(?:一[个股道])?(?:竖直|垂直|向下)?的?外力|"
        r"(?:集中力|向下的力|外力)(?:已|被|要)?(?:取消|撤销|去掉)|"
        r"水平分力|各有一股力|另(?:一股|一道)(?:向下的?)?力|载荷沿梁长(?:度)?均匀|"
        r"(?:另有|还要加|增加|再加)(?:一[个股])?(?:相同|同等|同样)(?:大小)?的?(?:集中)?(?:荷载|载荷|力)|"
        r"(?:再加上?|另加|还有|另有|额外施加)(?:一[股个道])?(?:同样|同等|相同)(?:大小)?的?(?:力|载荷|荷载)|"
        r"(?:两|多)支(?:集中|点)?力|"
        r"动态(?:载荷|荷载|力)|脉冲|峰值|随时间|反复变化|逐渐变化|往复加载|"
        r"(?:另一个|再加|加上|增加|另施加|另外施加|再施加|还有|叠加)(?:另?一[个股处道])?(?:竖直|垂直)?"
        r"(?:向下的?|朝下的?)?(?:集中|点)?(?:力|载荷|荷载)|"
        r"均布|均匀分布|三角分布|分布[的式]?(?:力|载荷|荷载)|线(?:荷载|载荷)|三角形载荷|力矩|扭矩|弯矩|扭转|纯弯|偶矩|"
        r"压力|剪力|多点|(?:多个|两个|两处|两股|两道|两种|双|第二个)(?:向下的?)?(?:集中|点)?(?:力|载荷|荷载)|"
        r"(?:再施加|再加|还要加|还有|另有|另加|额外|叠加)(?:一个|一股)?(?:同样的|相同的|向下的?)?(?:集中力|点力|点载荷|力|(?:集中)?(?:载荷|荷载))|"
        r"自重|(?:自身|本身)的?重量|重力|动载|冲击|振动|交变|疲劳|周期性|循环(?:加载|载荷|荷载|受力)|受扭|推力|拉力|扭力"
    ),
    "单位": (
        r"(?:k?n|千?牛顿?)(?:毫米|厘米|微米|米|秒|千克|公斤)|"
        r"(?:kn|n|千?牛顿?)(?:乘以?|\.)(?:mm|m|米|毫米)|"
        r"公斤力|千克力|kgf|(?:毫|厘)?米平方|(?:毫米|厘米|米)立方|"
        r"(?:kn|n|千?牛顿?)[·⋅*×](?:mm|m|米|毫米)|"
        r"(?:kn|n|千?牛顿?)(?:/|每)(?:mm(?!2)|cm|m(?!m)|米|厘米|毫米)"
    ),
    "严格不等式": (
        r"(?:上限|限值)(?:必须|应)?严格满足|等于(?:上限)?也?不(?:达标|合格)|不允许出现等于|"
        r"达到(?:上限|限值)(?:也)?算不合格|"
        r"(?:低于|小于)(?:上限|限值)(?:才|方)|(?:必须|务必|严格)(?:低于|小于)(?:上限|限值)|"
        r"达到(?:上限|限值)(?:就|也)?(?:不算|不合格|不允许)|不得达到(?:限制|限值)|"
        r"不(?:含|包含|包括)(?:等号|等于|本数|边界|端点|上限|临界值)|\(不(?:含|包含|包括)\)|"
        r"(?:以下|以内)(?:且)?不含|开区间|"
        r"不(?:能|可以?|允许|得|应)(?:取等|相等|等于|取到上限|达到上限)|"
        r"(?:等号|边界值|上限值)(?:不算|不允许|不能取|不包含|不计入)"
    ),
    "选择目标": (
        r"只(?:比较|校核|检查|考虑|看)(?:最大)?(?:弯曲)?(?:正)?应力|"
        r"不(?:再|用|需要)?(?:检查|校核|限制|考核|比较)(?:端部|自由端)?(?:下挠|挠度)|"
        r"(?:质量|重量)最(?:大|重)|(?:选|取|找|推荐|要|用)(?:出)?最重|"
        r"(?:下挠|挠度|应力|造价|成本|价格)(?:为)?最(?:小|低)|"
        r"最小(?:化)?(?:自由端)?(?:下挠|挠度|应力|成本)|"
        r"最便宜|最省钱|刚度最(?:大|高)|最大(?:化)?刚度|优先(?:考虑)?(?:成本|价格|刚度|强度)"
    ),
    "附加约束": (
        r"(?:验算|验证|检查)强度|强度(?:验算|验证|检查|约束|判据|双重约束)|"
        r"安全系数|屈服极限|屈服强度|(?:刚度和强度|强度和刚度)(?:共同|一起)|"
        r"(?:应力|质量)(?:也|还)?(?:必须|不能|不可|不许|不得|需要|应当|应|要)(?:再)?"
        r"(?:超|满足|控制|限制|达标|合格|低于|小于|不超过|不大于)|"
        r"(?:限制|约束|控制)(?:最大)?(?:弯曲)?(?:正)?(?:应力|质量)|"
        r"按强度(?:来)?筛选|"
        r"强度要求|校核强度|强度校核|强度也要满足|许用应力|应力(?:要求|限制|上限|不得|不能|不应|不超过|[≤<])|"
        r"质量(?:也|还)?(?:要|需|必须|应)?(?:低于|小于|不超过|上限|[≤<])"
    ),
    "未确定或相对修改的参数": (
        r"对半|的(?:一半|[一二两三四五六七八九十百]+倍|[一二两三四五六七八九十百]+分之[一二两三四五六七八九十百]+)|"
        r"(?:候选)?高度(?:不只|不止|不限于)|(?:上限|限值)(?:还|也)?(?:可(?:以)?|允许)(?:适当)?放宽|"
        r"(?:长度|宽度|高度|密度|模量|挠度(?:上限)?|力值|载荷|受力点|方向|位置)"
        r"(?:不要了?|取消|撤销|待确认|还没定|取零|改成连续)|参数仅供参考|材料换(?:铝|钢|铜)|"
        r"(?:减去|加上)(?:原值的?)?一半|(?:再)?(?:降|减|增|加|调高|调低)(?:一?点|一些)|"
        r"(?:不要|别)(?:按|用)(?:这个|上述|该)(?:数字|值|数值)|"
        r"(?:更改|更换|换用|换成|改用)(?:另一种|其他|其它)?材料|材料(?:请)?(?:改为|改成|换成|更换为)|"
        r"(?:不要|不能|不应|不再)(?:采用|使用|沿用|取|用)?(?:原值|原来(?:的)?值|上述值)|"
        r"(?:不得|不能|不应|不允许)?超过(?:上面|前面|上述|前述)的?(?:数值|值)|加倍|翻[一两二三]番|"
        r"(?:方向|位置|长度|宽度|高度|密度|模量|载荷|力值|挠度上限)(?:尚未确定|未定|待定|不确定|未知)|"
        r"(?:增加|减少|上升|下降|降低|提高|改成|改为|调到|变为)(?:一半|百分之|[一二两三四五六七八九十]+倍)|除以|"
        r"(?:改成|改为|调到)?(?:原来|上面|之前)的(?:一半|两倍)|翻倍|减半|[乘增减加放缩](?:以|为|到|大|小)?[一二两三四五六七八九十]+倍"
    ),
    "否定条件": (
        r"(?:不(?:需要)?考虑|无需考虑|不限|没有)(?:挠度|下挠|集中力)|"
        r"(?<!不)(?:可以|允许)(?:略微|稍微)?超过上限|超过上限也可以|"
        r"力按(?:支架)?重量计算|向下方向只是坐标约定|"
        r"(?:非|不是|不为|不在|不按|不采用|没有|未|不)(?:作用在|作用于|施加在|受|在|为)?"
        r"(?:右端|自由端|实心|竖直|垂直|向下|朝下|往下|由上往下|自上而下|↓|集中力)"
    ),
}
OUTSIDE_MODEL = {reason: re.compile(pattern, re.I) for reason, pattern in _PATTERNS.items()}


def incompatible(text):
    compact = EXCLUSIONS.sub(",", re.sub(r"\s+", "", text))
    compact = AXIAL_DISTANCE.sub("自由段量得", compact)
    # 仅消去完整的均匀性说明，保留同句其他分句中的力方向。
    compact = re.sub(
        r"(?:^|(?<=[,。;!?]))(?:材料|密度|弹性模量|截面|宽度|高度)沿梁长方向(?:保持)?(?:不变|均匀|一致)(?=[,。;!?]|$)",
        ",", compact,
    )
    # 不把后来补充的中文数值静默当作说明文字。质量载荷另走追问流程。
    if re.search(r"[零〇一二三四五六七八九十百两半](?:千|万)?(?:毫米|厘米|公分|微米|米|千?牛|兆帕|吉帕|mm|cm|μm|k?n|[mg]?pa)", compact, re.I):
        return "请用阿拉伯数字明确每项数值和单位，不能混用中文数词。"
    if re.search(r"±|正负|(?:毫米|厘米|mm|cm)×", compact, re.I):
        return "暂不支持公差或尺寸连写，请分别填写明确的数值与单位。"
    # 不能把带运算、比例或未写完的区间截成单个有效量。
    if re.search(rf"\d(?:{UNIT})(?:[+~～至×÷%‰]|-(?![zZ]))", compact, re.I):
        return "数值后含运算符、比例或范围，请直接填写最终值和单位。"
    # N mm 中的空格是乘积符号，不能在检查前合并。
    if re.search(r"(?:\d|\.)\s*(?:kn|n|千?牛顿?)\s+(?:mm|m|米|毫米)(?![a-z])", text, re.I):
        return "不支持力矩单位，请用 N 或 kN 指定单个集中力。"
    # 例如 60 m m 会被当作 60 米，50 N kN 会漏掉第二个单位。
    if re.search(rf"\d\s*(?:{UNIT})\s+(?:{UNIT})(?![a-z0-9])", text, re.I):
        return "单位被拆开或重复，请将单位连写，每个数值仅附一个单位。"
    for reason, pattern in OUTSIDE_MODEL.items():
        match = pattern.search(compact)
        if match:
            if reason == "尺寸归属":
                return (f"「{match.group()}」不能作为梁的尺寸。请单独写明梁从固定端到自由端的长度、"
                        "梁截面的水平宽度与竖直高度，将其他零件尺寸留在需求之外。")
            if reason == "选择目标":
                return (f"不支持「{match.group()}」这一选择目标。当前仅在下挠达标的候选中选质量最小的一项。"
                        "如接受这个目标，请修改需求后重新解析。")
            if reason == "附加约束":
                return (f"不支持「{match.group()}」这一附加约束。当前只按挠度上限筛选，再比较质量。"
                        "应力仅供查看，未做强度校核。")
            return (f"不支持「{match.group()}」（{reason}）。仅支持实心矩形悬臂梁，"
                    "左端固定、右端竖直向下集中力，只按挠度上限筛选。")
    return ""


HISTORY = r"上一组|上组|上一次|上次|前一组|之前那组"
UPDATE = re.compile(
    rf"(?:请)?(?:把|将)?(?:{HISTORY})(?:的)?(?:自由端)?(?:挠度|下挠)(?:上限|限制|限值)"
    rf"(?:修改为|改为|改成|设为|调到|调整为|=)\s*({NUMBER})\s*({UNIT})\s*[。.!?]?", re.I
)


def converted(number, unit, key):
    # 大小写可能让 SI 前缀的量级发生改变，先检查原符号再查表。
    if unit and (unit.startswith("m") and unit.lower() == "mpa"
                 or "M" in unit and unit.lower() not in {"mpa", "gpa"}):
        raise ValueError("请核对单位大小写，毫米写 mm，兆帕写 MPa，密度写 kg/m³ 或 g/cm³")
    unit = (unit or "").lower()
    if unit not in UNITS[key]:
        raise ValueError("缺少单位或单位不匹配")
    value = read_number(number, UNITS[key][unit])
    positive(LABELS[key], value)
    return value


def _update(text, previous):
    # 只压缩指令里的空格，避免把「1 e 2」自动拼成 100。
    command = re.sub(r"(?<=[一-龥])\s+(?=[一-龥=])", "", text.strip())
    match = UPDATE.fullmatch(command)
    if not isinstance(previous, Inputs):
        return Draft(blocked="没有已确认的上一组参数，请先输入完整需求并确认计算。")
    if not match:
        return Draft(blocked="仅支持单独修改上一组的挠度上限，请写「把上一组的挠度上限改为 0.2 mm」或重新输入完整需求。")
    try:
        limit = converted(*match.groups(), LIMIT)
    except ValueError as exc:
        return Draft(blocked=f"请核对挠度上限。{exc}")
    draft = Draft(previous.values(), dict.fromkeys(LABELS, "上一组"))
    draft.values[LIMIT] = limit
    draft.sources[LIMIT] = re.sub(r"\s+", "", match.group())
    return draft


TIP = r"(?:右端|自由端|末端|端部)"
DOWN = r"(?:向下|朝下|往下|自上而下|由上往下|↓)"
RESPONSE = r"(?:的)?(?:允许|最大|最小)?(?:挠|下挠|位移|变形|偏移|弯曲|移动|沉降)"
LOAD = re.compile(r"集中力|点力|受力|受载|荷载|载荷|加载|施力|施加|\d(?:k?n(?!/)|千?牛)", re.I)


def _conditions(text, draft):
    text = re.sub(r"\s+", "", text)
    if not re.search(r"(?:左[端侧边]|一端)(?:为|是|采用)?固|悬臂", text):
        draft.questions.append("支承方式是什么？是否为左端固定、右端自由的悬臂梁？")
    # 先消去描述位移和截面方向的短语，避免“自由端向下挠度”同时证明位置、方向。
    context = re.sub(rf"(?:{TIP}的?)?(?:竖直|垂直)?{DOWN}{RESPONSE}|{TIP}{RESPONSE}", ",", text)
    context = re.sub(rf"(?:高度|宽度|截面)(?:方向)?(?:为|是)?{DOWN}", ",", context)
    clauses = re.split(r"[,。;!?]", context)
    explicit_position = any(re.match(
        rf"(?:位置|受力位置|载荷位置|作用点|加载点|作用)(?:在|位于|为|是|于){TIP}", c
    ) for c in clauses)
    if not explicit_position and not any(re.search(TIP, c) and LOAD.search(c) for c in clauses):
        draft.questions.append("受力位置在哪里？请确认集中力作用在右侧自由端。")
    # 只接受与加载信息关联的 −Z，避免把坐标标注当成力的方向。
    negative_z = r"(?:[-负]z(?:轴)?|z轴?负(?:方向|向))"
    axis_load = any(LOAD.search(c) and re.search(
        rf"(?:沿着?|朝向?|指向|方向(?:是|为|[:=])?){negative_z}", c, re.I
    ) for c in clauses)
    # 孤立的坐标或测量说明不能证明力向下。允许将“方向竖直向下”单独成句。
    downward_load = any(
        re.search(DOWN, c) and (LOAD.search(c) or re.fullmatch(
            rf"(?:力的?)?(?:方向(?:是|为|[:=])?)?(?:竖直|垂直)?{DOWN}(?:方?向)?", c
        )) for c in clauses
    )
    if not downward_load and not axis_load:
        draft.questions.append("载荷方向是否为竖直向下？")
    if not re.search(r"实心的?(?:矩形|长方形)|(?:矩形|长方形)的?实心", text):
        draft.questions.append("截面是否为实心矩形，宽度水平、高度竖直？")


def _constraint_error(key, gap, suffix):
    if re.search(r"(?:增加|增大|减少|减小|减去|降低|提高|加上|再加|再减|比原(?:来|先)(?:多|少)|"
                 r"原来是|之前为|不建议(?:采用|用|取))[:=]?$", gap):
        return f"{LABELS[key]}需要最终值，请勿用增减量、旧值或排除项。"
    if (re.search(r"(?:并非|不对|不等于|≠|排除|舍弃|取消|不用|不要|"
                  r"不(?:能|可|该|应|再|要|得|允许)?(?:是|为|采用|使用|用|取|选))(?:取|为|=|:)?$", gap)
            or re.match(r"\s*(?:不对|有误|是错误的|作废|不采用|不要了|不合适)", suffix)):
        return f"{LABELS[key]}存在否定，请只写采用的数值。"
    if key != LIMIT:
        if (re.search(r"[<>≤≥]|至少|至多|超过|小于|大于|高于|低于|上限|下限|最多|不少于|不多于", gap)
                or re.match(r"\s*(?:[及或]?以[上下内外]|之间|或更[大小多少]|至)", suffix)):
            return f"{LABELS[key]}需要明确取值，暂不支持用范围或不等式指定。"
    else:
        condition = re.sub(
            r"<=|小于或?等于|不(?:得|能|允许|应|可)?(?:大于|高于|超过|超出)", "≤", gap
        )
        if (re.search(r"小于|低于|[<>≥≠]|大于|至少|下限|高于|以上|超过|少于|不小|不≤|不低|"
                      r"起码|起步|达到|必须等于|应等于|严格|恰好|正好|恰为|一定等于|只能是|"
                      r"要比|≤或等于|(?:挠度|下挠|位移|δ)等于$", condition)
                or re.match(r"\s*(?:[及或]?以上|或更大|起|以外|(?:作?为|是)?(?:下限|最小值)|且必须更小)", suffix)):
            return "仅支持含等号的挠度上限（≤），请明确筛选条件。"
    return ""


EQUIVALENT = re.compile(
    r"[,、(]?(?:也就是|即|等于|相当于|也即|换算[成为]|折合|等价于|=)(?:集中力|力值|f=?)?|\("
)


def _check_assisted_dimension(key, gap):
    """只核对当前数值所在分句，避免把前文的加载方向当成截面方向。"""
    clause = re.split(r"[,。;!?]", gap)[-1]
    if re.search(r"实际|实测|测量结果|偏差|误差|公差|间隙|净空", clause):
        raise ValueError("请区分梁的设计尺寸、挠度上限与实测结果或其他尺寸。")
    if key == LIMIT and not re.search(r"限|允许|容许|至多|最多|不.{0,2}(?:大于|超过)|≤|<=", clause):
        raise ValueError("请明确允许的最大下挠，不能把其他距离或实测值当作挠度上限。")
    if re.search(r"截面|尺寸|两侧|两表面|上下缘|顶面|底面", clause):
        horizontal = re.search(r"水平|横向|左右|从左到右", clause)
        vertical = re.search(r"竖直|竖向|上下|顶面|底面", clause)
        if (horizontal and key != WIDTH) or (vertical and key != HEIGHTS):
            raise ValueError("模型标注与截面方向冲突，请明确水平宽度和竖直高度。")


def _collect(text, draft, model=None, suggest=False):
    """按相邻数字之间的文字定位字段，允许一组高度共用末尾单位。"""
    groups = []
    last = 0
    seen_force = False
    matches = list(QUANTITY.finditer(text))
    tags = None
    if model is not None and matches:
        tags = annotate(model, text, [m.group().strip() for m in matches], LABELS)
    for index, match in enumerate(matches):
        gap = re.sub(r"\s+", "", text[last:match.start()]).lower()
        last = match.end()
        unit = (match["unit"] or "").lower()
        tag = tags[index] if tags is not None else None
        if unit in MASS:
            if tag is not None:
                raise ValueError("模型不能将质量标为梁参数，请明确集中力（N）。")
            draft.questions.append("这是悬挂质量还是指定力值？请明确给出集中力（N），不会自动把质量当作力。")
            continue
        # “50 N 的集中力，横向尺寸 20 mm” 中的力描述属于上一项。
        # 仅剥离前一项确定的后置修饰，不跳过下一个分句里的显式标签。
        field_gap = gap
        if groups and groups[-1][0] == FORCE:
            field_gap = re.sub(
                rf"^的?(?:竖直|垂直)?(?:{DOWN})?的?(?:集中力|点力|载荷|荷载)"
                rf"(?:竖直|垂直)?(?:{DOWN})?(?:作用[在于]{TIP})?[,。;!?]", "", gap)
        fields = list(FIELD.finditer(field_gap))
        equivalent = EQUIVALENT.fullmatch(gap)
        if gap.endswith(("-", "+")):
            draft.blocked = "正负号与数字之间请勿留空，请核对输入。"
        continuation = False
        clause = re.split(r"[,。;!?]", field_gap)[-1]
        if re.fullmatch(FREE_MEASURE, clause) and unit in DISTANCE:
            key = LENGTH
        elif SECTION_MEASURE.search(clause):
            if not SECTION_MEASURE.fullmatch(clause):
                raise ValueError("请单独写明梁截面沿载荷方向的尺寸，不能使用其他零件的尺寸。")
            if unit and unit not in DISTANCE:
                raise ValueError("沿载荷方向的截面尺寸应使用长度单位，请另写集中力。")
            key = HEIGHTS
        elif fields:
            key = fields[-1].lastgroup
        elif groups and equivalent:
            key = groups[-1][0]
        elif (groups and groups[-1][0] == HEIGHTS and (not unit or unit in DISTANCE)
              and re.fullmatch(r"[,、/]|[,、]?(?:或是?|和|以及|及|与)", gap)):
            key = HEIGHTS
            continuation = True
        elif unit in UNITS[FORCE]:
            key = FORCE
        elif unit in UNITS[MODULUS]:
            key = MODULUS
        elif unit in UNITS[DENSITY]:
            key = DENSITY
        elif (suggest and (unit in DISTANCE or not unit) and (prediction := nearest(field_gap))):
            key, example = prediction
            draft.examples[key] = example
            draft.assisted.add(key)
        elif (tag in {LENGTH, WIDTH, HEIGHTS, LIMIT}
              and (unit in DISTANCE or (tag == HEIGHTS and not unit))
              and re.search(r"[一-龥]", field_gap)):
            # 高度可以共用列表末尾单位，后续按原文逐组换算。不能把额外尺寸并入已有字段。
            key = tag
            _check_assisted_dimension(key, field_gap)
            draft.assisted.add(key)
        else:
            draft.blocked = f"无法确定「{match.group().strip()}」的含义，请逐项标明参数名和单位。"
            continue
        if tags is not None and tag != key:
            if tag is None:
                raise ValueError(f"模型无法确定第 {index + 1} 项，请明确参数名或改用离线规则。")
            raise ValueError(f"模型第 {index + 1} 项与本地识别的{LABELS[key]}冲突，请核对原文。")
        if (key in draft.assisted and not continuation and not equivalent
                and any(group_key == key for group_key, _ in groups)):
            raise ValueError(f"模型标注的{LABELS[key]}与另一处描述重复，请明确采用哪一项。")
        if key == FORCE:
            if seen_force and not (equivalent and groups[-1][0] == FORCE):
                draft.blocked = "出现多个力值。只支持一个自由端集中力，请确认唯一的力值。"
            seen_force = True
        problem = _constraint_error(key, gap, text[last:])
        if problem:
            draft.blocked = problem
        if (re.search(r"(约|大概|左右|大致|差不多|暂定|估计|预计)(为|是)?$", gap)
                or re.match(r"\s*(?:左右|上下|[多少]一点)", text[last:])):
            draft.questions.append(f"{LABELS[key]}为近似值，请核对表单中的计算取值。")
        if continuation:
            groups[-1][1].append(match)
        else:
            groups.append((key, [match]))
    return groups


def normalize_request(raw):
    if not isinstance(raw, str):
        raise ValueError("需求须为文本。")
    if len(raw) > 3000:
        raise ValueError("请将需求精简到 3000 字以内。")
    if any(unicodedata.category(c) in {"Cf", "Cs"} or
           (unicodedata.category(c) == "Cc" and c not in "\r\n\t") for c in raw):
        raise ValueError("需求含不可见格式字符，请清除后重新输入。")
    if any(unicodedata.category(c) in {"Nl", "No"} and c not in "²³" for c in raw):
        raise ValueError("请用普通阿拉伯数字，避免罗马数字、圈号或上下标改变数值。")
    # NFKC 会把数值里的上标直接拼接，如 5² → 52。仅保留单位幂。
    if re.search(r"(?<![mMｍＭ])[²³]|[⁰¹⁴⁵⁶⁷⁸⁹⁺⁻₀-₉]", raw):
        raise ValueError("不支持数值上下标，请使用普通数字或科学计数法，如 5e1 N。")
    text = unicodedata.normalize("NFKC", raw.strip()).replace("−", "-")
    text = re.sub(r"\s*/\s*", "/", text)
    text = re.sub(r"(?<=[mM])\^([23])", r"\1", text)
    problem = incompatible(text)
    if problem:
        raise ValueError(problem)
    return text


def model_request(raw: str) -> str:
    """预览发送给可选本地适配器的完整请求，不读取历史。"""
    text = normalize_request(raw)
    if re.search(HISTORY, re.sub(r"\s+", "", text)):
        raise ValueError("上组修改仅由本地规则处理。")
    return request_json(text, [m.group().strip() for m in QUANTITY.finditer(text)], LABELS)


def _parse(raw, previous, *, check_conditions, model=None, suggest=False):
    try:
        text = normalize_request(raw)
    except ValueError as exc:
        return Draft(blocked=str(exc))
    if re.search(HISTORY, re.sub(r"\s+", "", text)):
        return _update(text, previous)

    draft = Draft()
    if re.search(r"[一二三四五六七八九十百两]\s*(?:公斤|千克|克)", text):
        draft.questions.append("这是悬挂质量还是指定力值？请用阿拉伯数字明确集中力（N）。")
    try:
        groups = _collect(text, draft, model, suggest)
    except ValueError as exc:
        return Draft(blocked=str(exc))
    if check_conditions:
        _conditions(text, draft)
    for key, matches in groups:
        source = text[matches[0].start():matches[-1].end()].strip()
        try:
            common = matches[-1]["unit"]
            if key == HEIGHTS and any(not m["unit"] for m in matches):
                scales = {DISTANCE.get(m["unit"].lower()) for m in matches if m["unit"]}
                if len(scales) > 1:
                    raise ValueError("混用单位时请为每个高度注明单位")
            values = tuple(converted(m["number"], m["unit"] or common, key) for m in matches)
            if key == HEIGHTS:
                validate_heights(values)
            value = values if key == HEIGHTS else values[0]
            if key in draft.values and draft.values[key] != value:
                raise ValueError(f"数值冲突，{draft.sources[key]} 与 {source}，请确认采用哪一个")
            if key not in draft.issues:
                draft.values[key] = value
                draft.sources[key] = source
        except ValueError as exc:
            draft.values.pop(key, None)
            draft.sources.pop(key, None)
            draft.issues.setdefault(key, f"{LABELS[key]}：{exc}。")
    return draft


def parse_requirement(raw: str, previous: Inputs | None = None, *, model: Model | None = None,
                      suggest: bool = False) -> Draft:
    """默认仅用规则。显式注入的本地适配器负责自己的推理时限。"""
    if suggest and model is not None:
        raise ValueError("近邻建议和模型回放只能选择一种。")
    draft = _parse(raw, previous, check_conditions=True, model=model, suggest=suggest)
    if not draft.blocked:
        for key in LABELS:
            if key not in draft.values:
                draft.issues.setdefault(key, missing_prompt(key))
    return draft


def parse_fields(raw, *, model=None):
    """复用原文与单位检查，单轮补充无需重复描述完整工况。"""
    return _parse(raw, None, check_conditions=False, model=model)


def parse_supplement(raw: str, current: dict[str, str]):
    """追问只补空白数值。整句校验通过才交给网页写入，原工况仍需核对。"""
    draft = parse_fields(raw)
    if draft.blocked:
        raise ValueError(draft.blocked)
    if draft.questions:
        raise ValueError(draft.questions[0])
    if draft.issues:
        raise ValueError(next(iter(draft.issues.values())))
    updates = {}
    for key, value in draft.values.items():
        if current[key].strip():
            if manual_value(key, current[key]) != value:
                raise ValueError(f"{LABELS[key]}与已有值冲突。请在侧栏修改，本次未补入任何字段。")
        else:
            updates[key] = value, draft.sources[key]
    if not updates:
        raise ValueError("没有识别到可补入的空白字段，请写出参数名、数值和单位。")
    return updates
