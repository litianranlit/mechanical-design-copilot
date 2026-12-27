"""用于联合选型的独立静载工况编辑和逐项校核。"""
import streamlit as st

from advisor import num
from intake import manual_value, WIDTH
from load_cases import POINT, UNIFORM, MAX_EXTRA, MAX_COMBOS, Checks, Load, Combination, summary, explain_combination
from load_request import weights
from decimal import Decimal
from portfolio import BY_NAME, OWN
from portfolio_report import CASE_FIELDS, case_rows


def _yield_key(name):
    return f"lc_yield_{(*BY_NAME, OWN).index(name)}"


def populate(checks):
    s = st.session_state
    s.lc_count = len(checks.extra)
    s.lc_mix = len(checks.combinations)
    for i,c in enumerate(checks.combinations,1):
        s[f"lc_weight_{i}"] = "、".join(format(Decimal(str(k)),"f") for k in c.weights)
        s[f"lc_cap_{i}"] = num(c.limit)
    s.lc_strength = checks.factor is not None
    s.lc_required = num(checks.factor) if s.lc_strength else ""
    values = dict(checks.yields)
    for name in (*BY_NAME, OWN):
        s[_yield_key(name)] = num(values[name]) if name in values else ""
    for i, load in enumerate(checks.extra, 2):
        s[f"lc_kind_{i}"] = load.kind
        s[f"lc_value_{i}"] = num(load.value)
        s[f"lc_at_{i}"] = "" if load.position is None else num(load.position)
        s[f"lc_limit_{i}"] = num(load.limit)


def _kind_changed(i, change):
    change()
    # 改变载荷类型时数值的量纲会变，不能把牛直接当成牛每毫米。
    for key in ("lc_value_", "lc_at_"):
        st.session_state[key+str(i)] = ""


def controls(change):
    s = st.session_state
    st.markdown("**强度与多工况**")
    left,mid,right = st.columns([1,1,1.6], vertical_alignment="bottom")
    left.number_input("附加工况数", 0, MAX_EXTRA, key="lc_count", on_change=change)
    mid.number_input("同时加载组合数", 0, MAX_COMBOS, key="lc_mix", on_change=change)
    right.checkbox("按屈服强度校核弯曲安全系数", key="lc_strength", on_change=change)
    if not s.lc_count and not s.lc_strength and not s.lc_mix:
        st.caption("当前只检查原工况。可以发送「新增工况，距固定端300 mm，集中力180 N，下挠上限1 mm」。")
        return
    st.caption("工况 1 始终为原题自由端载荷。每个基础工况单独校核。仅在指定的组合内同时施加向下载荷。")
    for i in range(2,2+s.lc_count):
        kind, amount, position, limit = st.columns([1.1,1,1,1])
        typ = kind.selectbox(f"工况 {i} · 类型",(POINT,UNIFORM),key=f"lc_kind_{i}",
                             on_change=_kind_changed,args=(i,change))
        amount.text_input("向下力（N）" if typ == POINT else "均布强度（N/mm）",
                          key=f"lc_value_{i}",on_change=change)
        if typ == POINT:
            position.text_input("距固定端（mm）",key=f"lc_at_{i}",placeholder="留空为自由端",on_change=change)
        else:
            position.caption("沿整根梁均匀分布")
        limit.text_input("下挠上限（mm）",key=f"lc_limit_{i}",on_change=change)
    if s.lc_mix:
        st.caption(f"按工况 1 到 {s.lc_count+1} 的顺序，每组填写 {s.lc_count+1} 个非负系数。"
                   "0 表示本组不施加该载荷。每项上限分别应用余量和本轮上限。")
        for i in range(1,s.lc_mix+1):
            factors,cap = st.columns([2,1])
            factors.text_input(f"组合 {i} · 各工况系数",key=f"lc_weight_{i}",on_change=change,
                               placeholder="、".join(["1"]*(s.lc_count+1)),max_chars=400)
            cap.text_input(f"组合 {i} · 下挠上限（mm）",key=f"lc_cap_{i}",on_change=change)
    if s.lc_strength:
        st.caption("请按所用牌号、状态、厚度和设计依据填写。内置卡仅提供模量和密度，不能推断屈服强度。")
        names = s.j_materials
        columns = st.columns(1+len(names))
        columns[0].text_input("要求的安全系数", key="lc_required",on_change=change,placeholder="至少 1")
        for col,name in zip(columns[1:],names):
            col.text_input(f"{name}屈服强度（MPa）",key=_yield_key(name),on_change=change)


def read():
    s = st.session_state

    def number(key, label):
        try:
            return manual_value(WIDTH,s.get(key,""))
        except ValueError:
            raise ValueError(f"请填写{label}，数值须为有限正数。") from None

    extra = []
    for i in range(2,2+s.lc_count):
        kind = s[f"lc_kind_{i}"]
        position = None
        if kind == POINT and s.get(f"lc_at_{i}", "").strip():
            position = number(f"lc_at_{i}", f"工况 {i} 的集中力位置")
        extra.append(Load(kind,number(f"lc_value_{i}", f"工况 {i} 的载荷"),
                          number(f"lc_limit_{i}", f"工况 {i} 的下挠上限"),position))
    combos = tuple(Combination(weights(s[f"lc_weight_{i}"]),number(f"lc_cap_{i}",f"组合 {i} 的下挠上限"))
                   for i in range(1,s.lc_mix+1))
    if not s.lc_strength:
        return Checks(tuple(extra),combinations=combos)
    required = number("lc_required","要求的安全系数")
    strengths = tuple((name,number(_yield_key(name),f"{name}的屈服强度（MPa）"))
                      for name in s.j_materials)
    return Checks(tuple(extra),required,strengths,combos)


def result(p, d):
    if not d.responses:
        return
    st.markdown("**查看项 · 逐工况校核**")
    st.write(summary(d.responses))
    st.dataframe([dict(zip(CASE_FIELDS,row,strict=True)) for row in case_rows(p,d)],
                 hide_index=True, width="stretch")
    checks = p.space.checks
    if checks.combinations:
        with st.expander("查看各载荷对组合结果的贡献"):
            for n in range(1,len(checks.combinations)+1):
                st.write(explain_combination(checks,d.responses,n))
    if checks.factor is not None:
        strength = dict(checks.yields)[d.stock.name]
        st.caption(f"按输入的屈服强度 {num(strength)} MPa 和要求系数 {num(checks.factor)}，"
                   f"许用名义弯曲正应力约 {strength/checks.factor:.8g} MPa。")
    st.caption("利用率为下挠除以该工况的筛选上限。列表中的质量只计一次，下挠和应力分别取各工况最大值。")
