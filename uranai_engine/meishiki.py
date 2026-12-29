"""命式解釈エンジン（身強・身弱／用神／十二運／空亡／命式ハッシュ）

既存の四柱推命エンジン（engines/shichuu.py）が算出した命式（年柱・月柱・日柱・
時柱）を受け取り、そこから読み取れる追加の解釈要素を算出する。日柱・月柱などの
算出そのものは shichuu.py の担当のままで、ここでは一切変更しない。
"""

import hashlib

from uranai_engine.config import (
    TENKAN_GOGYO, TENKAN_INYO, CHISHI_GOGYO, CHISHI, ZOUKAN,
    JUNII_START_CHISHI, JUNII_NAMES,
)

GOGYO_GENERATES = {"木": "火", "火": "土", "土": "金", "金": "水", "水": "木"}
GOGYO_OVERCOMES = {"木": "土", "土": "水", "水": "火", "火": "金", "金": "木"}
# 生む方向の逆引き（「自分を生む五行」を求めるのに使う）
GOGYO_GENERATED_BY = {v: k for k, v in GOGYO_GENERATES.items()}
# 剋す方向の逆引き（「自分を剋す五行」を求めるのに使う）
GOGYO_OVERCOME_BY = {v: k for k, v in GOGYO_OVERCOMES.items()}

# 蔵干の重み（本気を最も重く、余気を最も軽く扱う）。均等配点ではなく傾斜配点を
# 採用した（本気が最もその地支の性質を代表するため）。
ZOUKAN_WEIGHT = {"本気": 1.0, "中気": 0.6, "余気": 0.3}


def get_zoukan(chishi):
    """地支の蔵干一覧を返す（本気→中気→余気の順）"""
    return [{"tenkan": t, "type": kind} for t, kind in ZOUKAN[chishi]]


# ========== 追加1: 身強・身弱 ==========

def _junishin_kind(day_gogyo, target_gogyo):
    """日干の五行から見た対象の五行の関係を返す（比劫／印／食傷／財／官殺）"""
    if target_gogyo == day_gogyo:
        return "比劫"
    if GOGYO_GENERATES[target_gogyo] == day_gogyo:
        return "印"
    if GOGYO_GENERATES[day_gogyo] == target_gogyo:
        return "食傷"
    if GOGYO_OVERCOMES[day_gogyo] == target_gogyo:
        return "財"
    return "官殺"


def get_shinkyoujaku(nikkan, year_chishi, month_chishi, day_chishi, hour_chishi=None,
                      year_tenkan=None, hour_tenkan=None):
    """身強・身弱を判定する（扶抑用神の前提となる、日干の強さの判定）

    【採用した基準】流派差が大きい領域のため、本ツールでは次の得点方式を採用する。

    1. 得令（月令を得ているか）: 日干の五行が月支の五行と同じなら「旺」、
       月支の五行が日干の五行を生むなら「相」。旺は+3点、相は+1.5点。
       それ以外（休・囚・死）は加点しない（減点もしない）。
    2. 得地（通根）: 年支・月支・日支・時支（時柱不明なら対象外）の蔵干のうち、
       日干と同じ五行（比劫）のものを通根とみなす。本気+1.0、中気+0.6、余気+0.3。
    3. 得勢: 年干・月干・時干（日干自身は除く。不明な柱は対象外）のうち、
       日干から見て比劫・印にあたるものを1本+1.0点。加えて、蔵干のうち
       印（日干を生む五行）にあたるものも得勢として本気+1.0、中気+0.6、余気+0.3で加点する
       （得地でカウントした比劫の通根とは別枠）。

    合計点が5.0以上なら「身強」、2.0以下なら「身弱」、その間は「中和」とする
    （しきい値は目安であり、得点の内訳を確認根拠として合わせて出力する）。

    Args:
        nikkan: 日干
        year_chishi/month_chishi/day_chishi/hour_chishi: 各柱の地支（時柱不明ならNone）
        year_tenkan/hour_tenkan: 年干・時干（月干は月柱の天干をmonth_tenkanとして
            渡す想定だが、五虎遁で年干から決まるため月柱の天干は呼び出し側で
            別途 month_tenkan として渡してもよい。互換性のため両方受け付ける）

    Returns:
        dict: {"day_gogyo", "score", "level"（身強/中和/身弱）, "tokurei"（得令の有無と種別）,
               "tsuukon"（通根した柱と蔵干の一覧）, "tousei"（得勢に数えた天干・蔵干の一覧）}
    """
    day_gogyo = TENKAN_GOGYO[nikkan]

    # 得令
    month_gogyo = CHISHI_GOGYO[month_chishi]
    if month_gogyo == day_gogyo:
        tokurei_kind, tokurei_score = "旺", 3.0
    elif GOGYO_GENERATES[month_gogyo] == day_gogyo:
        tokurei_kind, tokurei_score = "相", 1.5
    else:
        tokurei_kind, tokurei_score = "休囚死", 0.0

    # 得地（通根）: 比劫にあたる蔵干のみを対象とする
    chishi_pillars = [("年支", year_chishi), ("月支", month_chishi), ("日支", day_chishi)]
    if hour_chishi:
        chishi_pillars.append(("時支", hour_chishi))

    tsuukon = []
    tousei_zoukan = []
    tsuukon_score = 0.0
    tousei_score = 0.0
    for label, chishi in chishi_pillars:
        for t, kind in ZOUKAN[chishi]:
            relation = _junishin_kind(day_gogyo, TENKAN_GOGYO[t])
            weight = ZOUKAN_WEIGHT[kind]
            if relation == "比劫":
                tsuukon.append({"pillar": label, "chishi": chishi, "tenkan": t, "type": kind})
                tsuukon_score += weight
            elif relation == "印":
                tousei_zoukan.append({"pillar": label, "chishi": chishi, "tenkan": t, "type": kind})
                tousei_score += weight

    # 得勢（天干）: 日干自身を除いた年干・月干・時干
    tenkan_pillars = []
    if year_tenkan:
        tenkan_pillars.append(("年干", year_tenkan))
    if hour_tenkan:
        tenkan_pillars.append(("時干", hour_tenkan))

    tousei_tenkan = []
    for label, t in tenkan_pillars:
        relation = _junishin_kind(day_gogyo, TENKAN_GOGYO[t])
        if relation in ("比劫", "印"):
            tousei_tenkan.append({"pillar": label, "tenkan": t, "relation": relation})
            tousei_score += 1.0

    total_score = tokurei_score + tsuukon_score + tousei_score

    if total_score >= 5.0:
        level = "身強"
    elif total_score <= 2.0:
        level = "身弱"
    else:
        level = "中和"

    return {
        "day_gogyo": day_gogyo,
        "score": round(total_score, 2),
        "level": level,
        "tokurei": {"kind": tokurei_kind, "score": tokurei_score, "month_gogyo": month_gogyo},
        "tsuukon": tsuukon,
        "tsuukon_score": round(tsuukon_score, 2),
        "tousei": tousei_tenkan + tousei_zoukan,
        "tousei_score": round(tousei_score, 2),
    }


# 身強・身弱による十神解説の出し分け（同じ十神でも意味が反転する、という
# ユーザー指定の方針をそのまま文章化したもの。既存の運気解説文（daiun/ryuunen等）
# はそのまま残し、この一言を「身強の場合」「身弱の場合」として追加表示する）。
JUNISHIN_STRENGTH_NOTE = {
    "比肩": {"身弱": "身弱ならこの気は支えとなり、吉に働きやすい時期です。",
             "身強": "身強だとこの気が過剰になり、財を奪われるなど凶に働きやすい時期です。"},
    "劫財": {"身弱": "身弱ならこの気は支えとなり、吉に働きやすい時期です。",
             "身強": "身強だとこの気が過剰になり、財を奪われるなど凶に働きやすい時期です。"},
    "偏印": {"身弱": "身弱ならこの気は助けとなり、吉に働きやすい時期です。",
             "身強": "身強だとこの気が過多になり、停滞しやすい時期です。"},
    "印綬": {"身弱": "身弱ならこの気は助けとなり、吉に働きやすい時期です。",
             "身強": "身強だとこの気が過多になり、停滞しやすい時期です。"},
    "食神": {"身強": "身強ならこの気で力をうまく漏らせて、吉に働きやすい時期です。",
             "身弱": "身弱だとこの気に力を消耗させられやすい時期です。"},
    "傷官": {"身強": "身強ならこの気で力をうまく漏らせて、吉に働きやすい時期です。",
             "身弱": "身弱だとこの気に力を消耗させられやすい時期です。"},
    "正財": {"身強": "身強ならこの気を扱いきれて、吉に働きやすい時期です。",
             "身弱": "身弱だとこの気（財）に振り回されやすい時期です。"},
    "偏財": {"身強": "身強ならこの気を扱いきれて、吉に働きやすい時期です。",
             "身弱": "身弱だとこの気（財）に振り回されやすい時期です。"},
    "正官": {"身強": "身強ならこの気に制されて、物事が形になりやすい時期です。",
             "身弱": "身弱だとこの気が圧迫となりやすい時期です。"},
    "七殺": {"身強": "身強ならこの気に制されて、物事が形になりやすい時期です。",
             "身弱": "身弱だとこの気が圧迫となりやすい時期です。"},
}


def get_junishin_strength_note(junishin, level):
    """十神名と身強／身弱／中和の判定から、出し分け用の一言を返す（中和はNone）"""
    if level not in ("身強", "身弱"):
        return None
    return JUNISHIN_STRENGTH_NOTE.get(junishin, {}).get(level)


# ========== 追加2: 用神（喜神・忌神）==========

def get_youjin(nikkan, level):
    """扶抑用神を判定する（身強・身弱の判定結果を前提とする）

    【採用した基準】扶抑用神のみを採用する（調候用神は扱わない。季節の寒暖燥湿の
    調整まで含めると流派差がさらに大きくなるため）。
    - 身弱: 日干を助ける五行（比劫＝日干と同じ五行、印＝日干を生む五行）を喜神、
      日干の力を減らす五行（食傷・財・官殺）を忌神とする。
    - 身強: 日干の力を減じる五行（食傷・財・官殺）を喜神、
      日干を助ける五行（比劫・印）を忌神とする。
    - 中和: 得点が中間で、身強・身弱のどちらとも言い切れない状態のため、
      特定の喜神・忌神は定めない（keys="なし"、いずれの五行も突出させないことが
      望ましい状態、という扱い）。

    Returns:
        dict: {"kikijin_kijun": "身強"|"身弱"|"中和", "kishin": [五行,...], "kijin": [五行,...]}
    """
    day_gogyo = TENKAN_GOGYO[nikkan]
    hikyoku_gogyo = day_gogyo
    in_gogyo = GOGYO_GENERATED_BY[day_gogyo]
    shokushou_gogyo = GOGYO_GENERATES[day_gogyo]
    zai_gogyo = GOGYO_OVERCOMES[day_gogyo]
    kansatsu_gogyo = GOGYO_OVERCOME_BY[day_gogyo]

    if level == "身弱":
        return {"kikijin_kijun": level,
                "kishin": [hikyoku_gogyo, in_gogyo],
                "kijin": [shokushou_gogyo, zai_gogyo, kansatsu_gogyo]}
    if level == "身強":
        return {"kikijin_kijun": level,
                "kishin": [shokushou_gogyo, zai_gogyo, kansatsu_gogyo],
                "kijin": [hikyoku_gogyo, in_gogyo]}
    return {"kikijin_kijun": "中和", "kishin": [], "kijin": []}


def classify_kikijin(youjin, tenkan):
    """天干1つが、喜神・忌神・どちらでもないのいずれかを返す（用神判定を天干に適用）"""
    gogyo = TENKAN_GOGYO[tenkan]
    if gogyo in youjin["kishin"]:
        return "喜神"
    if gogyo in youjin["kijin"]:
        return "忌神"
    return "どちらでもない"


# ========== 追加3: 十二運 ==========

def get_junii(nikkan, target_chishi):
    """日干から見た対象地支の十二運を返す

    陽干は長生の地支から地支の順（子→丑→…）に、陰干は同じ地支から逆順に
    12運を配当する（config.JUNII_START_CHISHIのdocstring参照）。
    """
    start = JUNII_START_CHISHI[nikkan]
    start_idx = CHISHI.index(start)
    target_idx = CHISHI.index(target_chishi)
    forward = TENKAN_INYO[nikkan] == "陽"
    step = (target_idx - start_idx) % 12 if forward else (start_idx - target_idx) % 12
    return JUNII_NAMES[step]


# ========== 追加4: 空亡（天中殺）==========

def get_kuubou(day_kanshi_index):
    """日柱の六十干支番号(0-59)から、その旬の空亡（天中殺）にあたる2支を返す

    60干支を10個ずつ6つの「旬」に分け、その旬に含まれない2支を空亡とする。
    天干は10種、地支は12種のため、1つの旬（同じ天干の並びが一巡する10干支）には
    地支が10種類しか現れず、残り2種が空亡になる。

    Returns:
        list[str]: 空亡にあたる地支2つ（六十干支表の並び順）
    """
    junshu_start = (day_kanshi_index // 10) * 10
    chishi_start = junshu_start % 12
    return [CHISHI[(chishi_start + 10) % 12], CHISHI[(chishi_start + 11) % 12]]


def is_kuubou(kuubou_list, chishi):
    """地支が空亡に該当するか"""
    return chishi in kuubou_list


# ========== 追加8: 命式ハッシュ ==========
# 再現性確認用の簡易ハッシュ。暗号学的な用途ではないため、Python/JSで実装を
# 揃えやすいFNV-1a（32bit）を採用する。鑑定日に依存する要素（大運の現在段・
# 流年・月運・日運・方位盤・同会）は対象に含めない。

FNV_OFFSET = 0x811C9DC5
FNV_PRIME = 0x01000193
FNV_MASK = 0xFFFFFFFF


def fnv1a_hex(text):
    """文字列（UTF-8）のFNV-1a 32bitハッシュを16進文字列で返す"""
    h = FNV_OFFSET
    for byte in text.encode("utf-8"):
        h ^= byte
        h = (h * FNV_PRIME) & FNV_MASK
    return format(h, "08x")


# ========== 追加9: 神殺（桃花殺・天乙貴人・駅馬殺・華蓋殺・羊刃）==========
# 流派で採否・基準支が分かれる領域。ここでは桃花・駅馬・華蓋は「日支」を基準に
# （年支基準の流派もある）、天乙貴人・羊刃は「日干」を基準に判定する、という
# 広く使われる現代式の配当を採用する。

# 三合局ごとの咸池（桃花）・駅馬・華蓋の配当支
_SANGOU_SHINSATSU = [
    ({"申", "子", "辰"}, {"桃花殺": "酉", "駅馬殺": "寅", "華蓋殺": "辰"}),
    ({"寅", "午", "戌"}, {"桃花殺": "卯", "駅馬殺": "申", "華蓋殺": "戌"}),
    ({"巳", "酉", "丑"}, {"桃花殺": "午", "駅馬殺": "亥", "華蓋殺": "丑"}),
    ({"亥", "卯", "未"}, {"桃花殺": "子", "駅馬殺": "巳", "華蓋殺": "未"}),
]

# 天乙貴人（日干→対応する地支2つ）
TENOTSU_KIJIN = {
    "甲": ("丑", "未"), "戊": ("丑", "未"), "庚": ("丑", "未"),
    "乙": ("子", "申"), "己": ("子", "申"),
    "丙": ("亥", "酉"), "丁": ("亥", "酉"),
    "壬": ("巳", "卯"), "癸": ("巳", "卯"),
    "辛": ("寅", "午"),
}

# 羊刃（日干→対応する地支。陽干のみに立つ、という伝統的な扱いを採用する）
YOUJIN_CHISHI = {"甲": "卯", "丙": "午", "戊": "午", "庚": "酉", "壬": "子"}


def _sangou_shinsatsu_targets(reference_chishi):
    """基準支が属する三合局から、桃花殺・駅馬殺・華蓋殺にあたる地支を返す"""
    for group, targets in _SANGOU_SHINSATSU:
        if reference_chishi in group:
            return targets
    raise ValueError(f"Invalid chishi: {reference_chishi}")  # 到達しない（12支は必ずいずれかの局に属する）


def get_shinsatsu_for_chishi(nikkan, day_chishi, chishi):
    """1つの地支について、該当する神殺（桃花殺・駅馬殺・華蓋殺・天乙貴人・羊刃）を返す

    Args:
        nikkan: 日干（天乙貴人・羊刃の基準）
        day_chishi: 日支（桃花殺・駅馬殺・華蓋殺の基準）
        chishi: 判定対象の地支

    Returns:
        list[str]: 該当する神殺の名前（複数該当しうる）。なければ空リスト。
    """
    targets = _sangou_shinsatsu_targets(day_chishi)
    tenotsu = TENOTSU_KIJIN.get(nikkan, ())
    youjin_c = YOUJIN_CHISHI.get(nikkan)

    hits = []
    if chishi == targets["桃花殺"]:
        hits.append("桃花殺")
    if chishi == targets["駅馬殺"]:
        hits.append("駅馬殺")
    if chishi == targets["華蓋殺"]:
        hits.append("華蓋殺")
    if chishi in tenotsu:
        hits.append("天乙貴人")
    if youjin_c and chishi == youjin_c:
        hits.append("羊刃")
    return hits


def get_shinsatsu(nikkan, day_chishi, pillars):
    """神殺（桃花殺・駅馬殺・華蓋殺・天乙貴人・羊刃）を、複数の柱についてまとめて判定する

    Args:
        nikkan: 日干
        day_chishi: 日支（桃花殺・駅馬殺・華蓋殺の基準に使う）
        pillars: [(label, chishi), ...] 判定対象の柱（例: [("年支","子"),("月支","丑"),
                 ("日支","戌"),("時支","卯")]）。時柱不明なら含めない。

    Returns:
        dict: {label: [星名, ...]} 該当する神殺がなければ空リスト
    """
    return {label: get_shinsatsu_for_chishi(nikkan, day_chishi, chishi) for label, chishi in pillars}


# ========== 追加10: 格局（月令から見た命式の型）==========
# 月令の本気の十神で決める八格（食神・傷官・正財・偏財・正官・七殺・正印・偏印）。
# 本気が日干と同じ五行（比肩・劫財）のときは、そのまま格にならないので、次の順で決める。
#   1. 羊刃格: 陽干で、月支が日干の帝旺にあたる（甲=卯、丙=午、戊=午、庚=酉、壬=子）。
#      陰干には羊刃格を適用しない。月令の本気が何であっても、帝旺なら羊刃格にする。
#   2. 建禄格: 月支が日干の臨官にあたる。
#   3. 1・2にあたらず、本気が比肩・劫財のとき: 月支の蔵干のうち、年干・月干・時干に
#      透き出ているものを中気→余気の順に探し、最初に見つかった十神で格を決める。
#      どれも透き出ていなければ、中気の十神で決める。
GEKKYOKU_NAMES = {
    "食神": "食神格", "傷官": "傷官格", "正財": "正財格", "偏財": "偏財格",
    "正官": "正官格", "七殺": "七殺格（偏官格）", "印綬": "正印格", "偏印": "偏印格",
}
GEKKYOKU_YOUJIN = "羊刃格"
GEKKYOKU_KENROKU = "建禄格"

# 日干の臨官にあたる地支（長生十二運の臨官。config.JUNII_START_CHISHI から導く値と同じ）
LINKAN_CHISHI = {
    "甲": "寅", "乙": "卯", "丙": "巳", "丁": "午", "戊": "巳",
    "己": "午", "庚": "申", "辛": "酉", "壬": "亥", "癸": "子",
}


def get_gekkyoku(nikkan, month_chishi, visible_tenkan=()):
    """格局（月令から見た命式の型）を判定する

    判定の順序と、各規則の中身はこのセクションの冒頭コメントのとおり。
    従旺格・従弱格のような特別格は、月令だけでは判断できないため扱わない。

    Args:
        nikkan: 日干
        month_chishi: 月支
        visible_tenkan: 天干に透き出ているとみなす天干（年干・月干・時干。日干は含めない。
            時刻不明なら時干は含めない）

    Returns:
        dict: {"junishin": 格を決めた十神, "name": 格の名前, "honki_tenkan": 月支の本気,
               "basis": 判定の根拠（格局の行に「名前（根拠）」の形で表示する）,
               "method": "youjin"|"kenroku"|"toukan"|"chuuki"|"honki"}
    """
    from uranai_engine.shichuu import get_junishin  # 循環importを避けるため関数内で読む

    zoukan = ZOUKAN[month_chishi]
    honki_tenkan = zoukan[0][0]
    honki_junishin = get_junishin(nikkan, honki_tenkan)

    def result(name, junishin, basis, method):
        return {"junishin": junishin, "name": name, "honki_tenkan": honki_tenkan,
                "basis": basis, "method": method}

    if TENKAN_INYO[nikkan] == "陽" and YOUJIN_CHISHI.get(nikkan) == month_chishi:
        return result(GEKKYOKU_YOUJIN, honki_junishin,
                      f"月令{month_chishi}は日干{nikkan}の帝旺にあたるため", "youjin")
    if LINKAN_CHISHI[nikkan] == month_chishi:
        return result(GEKKYOKU_KENROKU, honki_junishin,
                      f"月令{month_chishi}は日干{nikkan}の臨官にあたるため", "kenroku")

    if honki_junishin not in ("比肩", "劫財"):
        return result(GEKKYOKU_NAMES[honki_junishin], honki_junishin,
                      f"月令の本気{honki_tenkan}＝{honki_junishin}", "honki")

    # 月令の本気が比肩・劫財: 透干した中気・余気の十神で取格する（中気→余気の順）
    lead = f"月令{month_chishi}の本気{honki_tenkan}は{honki_junishin}のため、"
    for tenkan, kind in zoukan[1:]:
        junishin = get_junishin(nikkan, tenkan)
        if tenkan in visible_tenkan and junishin not in ("比肩", "劫財"):
            return result(GEKKYOKU_NAMES[junishin], junishin,
                          f"{lead}透干した{kind}{tenkan}＝{junishin}で取格", "toukan")
    tenkan, kind = zoukan[1]  # 子・卯・酉は中気がないが、その月は上の羊刃・建禄で必ず決まる
    junishin = get_junishin(nikkan, tenkan)
    return result(GEKKYOKU_NAMES[junishin], junishin,
                  f"{lead}透干がなく{kind}{tenkan}＝{junishin}で取格", "chuuki")


# ========== 追加11: 命式内の干合・支合・半合・三合・冲・刑（自刑・自沖・自合）==========
# 二人の命式を比べる engines/aisho.py と違い、本人ひとりの命式内（年・月・日・時の
# 柱同士）で判定する。3つの地支がそろえば三合、2つだけなら半合として区別する。

# 自刑（同じ支が2つ以上並ぶと成立する刑）
CHISHI_JIKEI = ("辰", "午", "酉", "亥")

# 天干合（五合）
KANGOU_PAIRS = {
    frozenset(("甲", "己")): "土",
    frozenset(("乙", "庚")): "金",
    frozenset(("丙", "辛")): "水",
    frozenset(("丁", "壬")): "木",
    frozenset(("戊", "癸")): "火",
}


def get_kangou(tenkan1, tenkan2):
    """2つの天干が干合の組み合わせか判定する。干合ならその局の五行、なければNone"""
    return KANGOU_PAIRS.get(frozenset((tenkan1, tenkan2)))


def get_own_tenkan_kankei(tenkan_pillars):
    """命式内の天干同士（年干・月干・日干・時干）の干合を、すべての組み合わせで判定する

    Args:
        tenkan_pillars: [(label, tenkan), ...]

    Returns:
        list[dict]: [{"pillars": [labelA, labelB], "type": "干合", "detail": str}, ...]
    """
    hits = []
    for i in range(len(tenkan_pillars)):
        for j in range(i + 1, len(tenkan_pillars)):
            l1, t1 = tenkan_pillars[i]
            l2, t2 = tenkan_pillars[j]
            gogyo = get_kangou(t1, t2)
            if gogyo:
                hits.append({"pillars": [l1, l2], "type": "干合", "detail": f"{t1}と{t2}が干合（{gogyo}に化す）"})
    return hits


def get_own_chishi_kankei(chishi_pillars):
    """命式内の地支同士（年支・月支・日支・時支）の支合・半合・三合・冲・刑・自刑を判定する

    先に三合（3支すべてが揃っている）を探し、その3支に使われた柱同士のペアは
    重複して支合・冲・刑などに数えない。三合にならなかった残りのペアだけを
    支合・半合（三合局のうち2支のみ）・冲・刑で判定する。

    Args:
        chishi_pillars: [(label, chishi), ...] 時柱不明なら含めない

    Returns:
        dict: {"sangou": [{"pillars": [...], "type": "三合", "detail": str}, ...],
               "pairs": [{"pillars": [labelA, labelB], "type": str, "detail": str}, ...]}
    """
    from uranai_engine.shichuu import (  # 循環importを避けるため関数内で読む
        CHISHI_GOU_PAIRS, CHISHI_SANGOU_GROUPS, CHISHI_CHUU_PAIRS, CHISHI_KEI_PAIRS,
    )

    sangou_hits = []
    matched_labels = set()
    for group in CHISHI_SANGOU_GROUPS:
        present = [(label, c) for label, c in chishi_pillars if c in group]
        present_chishis = {c for _, c in present}
        if present_chishis == set(group):
            labels = [label for label, _ in present]
            sangou_hits.append({
                "pillars": labels, "type": "三合",
                "detail": f"{'・'.join(sorted(present_chishis))}で三合",
            })
            matched_labels.update(labels)

    pairs = []
    for i in range(len(chishi_pillars)):
        for j in range(i + 1, len(chishi_pillars)):
            l1, c1 = chishi_pillars[i]
            l2, c2 = chishi_pillars[j]
            if c1 == c2:
                # 同じ支が並ぶとき、辰・午・酉・亥だけは自刑。三合の3支と重なっても、
                # 同じ支同士のペアは別の関係なので、三合の重複除きの前に判定する
                if c1 in CHISHI_JIKEI:
                    pairs.append({"pillars": [l1, l2], "type": "自刑", "detail": f"{c1}と{c2}が自刑"})
                continue  # それ以外の同支は合冲刑のいずれにも該当しない
            if l1 in matched_labels and l2 in matched_labels:
                continue  # 三合で既に取り上げたペアは重複させない
            pair = frozenset((c1, c2))
            if pair in CHISHI_GOU_PAIRS:
                pairs.append({"pillars": [l1, l2], "type": "支合", "detail": f"{c1}と{c2}が支合"})
            elif any(c1 in g and c2 in g for g in CHISHI_SANGOU_GROUPS):
                pairs.append({"pillars": [l1, l2], "type": "半合", "detail": f"{c1}と{c2}が半合（三合局の2支）"})
            elif pair in CHISHI_CHUU_PAIRS:
                pairs.append({"pillars": [l1, l2], "type": "冲", "detail": f"{c1}と{c2}が冲"})
            elif pair in CHISHI_KEI_PAIRS:
                pairs.append({"pillars": [l1, l2], "type": "刑", "detail": f"{c1}と{c2}が刑"})

    return {"sangou": sangou_hits, "pairs": pairs}


# ========== 追加12: 蔵干の十神 ==========

def get_zoukan_with_junishin(nikkan, chishi):
    """地支の蔵干一覧に、日干から見た十神を添えて返す（本気→中気→余気の順）"""
    from uranai_engine.shichuu import get_junishin  # 循環importを避けるため関数内で読む

    return [
        {"tenkan": t, "type": kind, "junishin": get_junishin(nikkan, t)}
        for t, kind in ZOUKAN[chishi]
    ]


def get_meishiki_hash(year_kanshi, month_kanshi, day_kanshi, hour_kanshi,
                       honmeisei_name, getsumeisei_name, shuku_name,
                       keishakyuu, shinkyoujaku_level, kuubou_list):
    """命式の不変部分から再現性確認用ハッシュを生成する

    Args:
        year_kanshi/month_kanshi/day_kanshi: 各柱の干支文字列
        hour_kanshi: 時柱の干支文字列。時刻不詳なら None（"不明"として扱う）
        honmeisei_name/getsumeisei_name: 本命星・月命星の名前
        shuku_name: 本命宿の名前
        keishakyuu: 傾斜宮の名前
        shinkyoujaku_level: 身強・中和・身弱
        kuubou_list: 空亡の地支2つ（get_kuubou()の返り値。並び順をそろえて渡すこと）

    Returns:
        str: 16進8桁のハッシュ値
    """
    parts = [
        year_kanshi, month_kanshi, day_kanshi, hour_kanshi or "不明",
        honmeisei_name, getsumeisei_name, shuku_name,
        keishakyuu, shinkyoujaku_level, "".join(kuubou_list),
    ]
    return fnv1a_hex("|".join(parts))
