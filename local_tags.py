"""可选的单近邻分类器。只比较字段前的短语，不读取数值、文件或会话。"""
import re


# 自编标注样本。每类只描述一个尺寸，另设一类表示不属于本模型。
EXAMPLES = {
    "length_mm": ("夹具到尖端的距离", "夹持面至末端的距离", "固定面到自由端的距离",
                  "固定端到加载点的间距", "根部到末端的距离", "夹紧处至自由端的距离"),
    "width_mm": ("截面水平尺寸", "截面沿水平方向的尺寸", "截面左右两侧间距",
                 "矩形的横向尺寸", "截面左右方向的尺寸", "横截面水平边尺寸"),
    "heights_mm": ("截面竖直尺寸可选", "截面沿竖直方向的尺寸", "截面上下两侧间距",
                   "矩形的竖向尺寸", "截面上下方向的尺寸", "横截面竖直边尺寸"),
    "max_deflection_mm": ("尖端允许下沉量", "自由端下沉不得超过", "末端下沉最多",
                          "尖端下移量不超过", "末端允许下沉量", "自由端允许下移量"),
    None: ("夹具自身的尺寸", "固定面到夹具的距离", "截面尺寸", "水平位移", "竖直位移",
           "尖端到末端的距离", "自由端下沉量", "末端实际下沉量", "截面边缘间距"),
}


def pairs(phrase):
    """连续两个汉字构成一个特征。"""
    return frozenset(zip(phrase, phrase[1:]))


def normalize(phrase):
    """只统一本工况中的常用同义词，保留方向、位置、否定词和限值语义。"""
    for pattern, word in (
        ("夹持面|夹持口|夹紧处|固定面|根部|固定端", "固支"), ("尖端|末端|最右端", "自由端"),
        ("左右方向|横向", "水平"), ("上下方向|竖向", "竖直"),
        ("下移", "下沉"), ("间距(?!离)", "距离"), ("横截面", "截面"),
    ):
        phrase = re.sub(pattern, word, phrase)
    # 只改写明确的测量关系。“至多”里的“至”不是两个位置之间的连接词。
    phrase = re.sub(r"下沉量?至多", "下沉最多", phrase)
    phrase = re.sub(r"下沉量?不得大于", "下沉不得超过", phrase)
    phrase = re.sub(r"(固支|夹具)(?:量到|至)", r"\1到", phrase)
    phrase = re.sub(r"(固支到(?:自由端|加载点)的?)水平距离", r"\1距离", phrase)
    phrase = re.sub(r"截面在(水平|竖直)方向量得", r"截面沿\1方向的尺寸", phrase)
    phrase = re.sub(r"截面(左右|上下)两侧之间的?距离", r"截面\1两侧距离", phrase)
    phrase = re.sub(r"(水平|竖直)的截面尺寸", r"截面\1尺寸", phrase)
    return re.sub(r"[为是]$", "", phrase.removeprefix("从")).removesuffix("可选")


TRAINING = tuple((key, text, pairs(normalize(text))) for key, texts in EXAMPLES.items() for text in texts)


def nearest(gap, *, samples=TRAINING):
    """返回字段及最相近例句。相似度是字符对的 Dice 系数，不代表概率。"""
    phrase = re.split(r"[,。;!?]", gap)[-1].strip(":=")
    if not re.fullmatch(r"[一-龥]{4,24}", phrase):
        return None
    normalized = normalize(phrase)
    features = pairs(normalized)
    raw_pairs = pairs(phrase)
    scores = {}
    for key, text, sample in samples:
        score = 2 * len(features & sample) / (len(features) + len(sample))
        # 同类分数相同时优先展示与原文措辞最接近的样本。
        rank = score, len(raw_pairs & pairs(text))
        if key not in scores or rank > scores[key][0]:
            scores[key] = (rank, text)
    first, second = sorted(scores, key=lambda key: scores[key][0], reverse=True)[:2]
    (score, _), example = scores[first]
    runner_up = scores[second][0][0]
    if first is None or score < 0.72 or score - runner_up < 0.15:
        return None
    # 新增的实义字可能改变方向、否定原值或描述公差。只容许少量连接词变化。
    if set(normalized) - set(normalize(example)) - set("从由为取是的可选按至到"):
        return None
    if "不" in phrase and not re.search(r"不(?:得)?超过$", normalized):
        return None
    if first == "length_mm" and not re.search(r"(?:固支|夹具)到(?:自由端|加载点)", normalized):
        return None
    # 下沉量也可能是实测结果。必须出现明确的允许值语义。
    if first == "max_deflection_mm" and not re.search(r"允许|不超过|不得超过|最多", normalized):
        return None
    return first, example


def evaluate(*, grouped):
    """逐条移除参照样本。分组模式同时移除所有归一化特征相同的样本。"""
    correct = abstained = rejected = 0
    mistakes = []
    for expected, text, features in TRAINING:
        remaining = [s for s in TRAINING if s[1] != text and (not grouped or s[2] != features)]
        prediction = nearest(text, samples=remaining)
        if prediction is None:
            if expected is None:
                rejected += 1
            else:
                abstained += 1
        elif prediction[0] == expected:
            correct += 1
        else:
            mistakes.append((text, expected, prediction[0]))
    return correct, abstained, rejected, mistakes


if __name__ == "__main__":
    print("本项目自编样本的内部检查，不能据此估计真实识别率。")
    failed = False
    for grouped, title in ((False, "逐条留出"), (True, "相同特征整组留出")):
        correct, abstained, rejected, mistakes = evaluate(grouped=grouped)
        print(f"{title}　正确建议 {correct}，有效短语未建议 {abstained}，"
              f"排除项正确拒绝 {rejected}，误建议 {len(mistakes)}")
        for phrase, expected, actual in mistakes:
            print(f"「{phrase}」预期 {expected}，实际 {actual}")
            failed = True
    raise SystemExit(int(failed))
