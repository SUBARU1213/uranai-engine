"""九星気学エンジン

本命星・月命星を算出する。
"""

import datetime
import functools
import json
import os

from uranai_engine.config import KYUSEI, CHISHI
from uranai_engine import jisa
from uranai_engine.sekki import get_kanshi_year, get_kanshi_month, get_kanshi_month_info, _find_longitude_moment

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")

# 後天定位盤（各方位の基準九星番号）。中央=5から、乾(北西)→兌(西)→艮(北東)→
# 離(南)→坎(北)→坤(南西)→震(東)→巽(南東)→中央、の順で九星が毎年（月盤なら
# 毎月）1つずつ巡る、という気学の標準的な回座順序から導いた対応表。
# 出典: 中央→乾→兌→艮→離→坎→坤→震→巽→中央の巡回順序（一般的な気学の
# 九星盤解説サイトで説明されている「九星の移動順序」）と、後天八卦の方位・
# 数の対応（坎=北=1, 坤=南西=2, 震=東=3, 巽=南東=4, 中央=5, 乾=北西=6,
# 兌=西=7, 艮=北東=8, 離=南=9）を突き合わせて確認済み。
KYUSEI_BAN_REFERENCE = {
    "中央": 5, "北西": 6, "西": 7, "北東": 8,
    "南": 9, "北": 1, "南西": 2, "東": 3, "南東": 4,
}

DIRECTIONS_8 = ["北", "北東", "東", "南東", "南", "南西", "西", "北西"]

# 十二支の方位（丑寅・辰巳・未申・戌亥は同じ方位を共有する）
BRANCH_DIRECTION = {
    "子": "北", "丑": "北東", "寅": "北東", "卯": "東", "辰": "南東", "巳": "南東",
    "午": "南", "未": "南西", "申": "南西", "酉": "西", "戌": "北西", "亥": "北西",
}
DIRECTION_OPPOSITE = {
    "北": "南", "南": "北", "東": "西", "西": "東",
    "北東": "南西", "南西": "北東", "南東": "北西", "北西": "南東",
}

# 本命星の五行（四柱推命の日干相性と同じ比和・相生・相剋の枠組みで判定する）
KYUSEI_GOGYO = {
    "一白水星": "水", "二黒土星": "土", "三碧木星": "木", "四緑木星": "木",
    "五黄土星": "土", "六白金星": "金", "七赤金星": "金", "八白土星": "土",
    "九紫火星": "火",
}
GOGYO_GENERATES = {"木": "火", "火": "土", "土": "金", "金": "水", "水": "木"}
GOGYO_OVERCOMES = {"木": "土", "土": "水", "水": "火", "火": "金", "金": "木"}


def get_honmeisei_aishou(name1, name2):
    """2人の本命星から相性パターンを判定する（五行の比和・相生・相剋）

    Returns:
        dict: {"type": "比和"|"相生"|"相剋", "direction": None|"順"|"逆", "pattern": str}
    """
    g1 = KYUSEI_GOGYO[name1]
    g2 = KYUSEI_GOGYO[name2]

    if g1 == g2:
        return {"type": "比和", "direction": None, "pattern": "比和"}
    if GOGYO_GENERATES[g1] == g2:
        return {"type": "相生", "direction": "順", "pattern": "相生（あなたが生む）"}
    if GOGYO_GENERATES[g2] == g1:
        return {"type": "相生", "direction": "逆", "pattern": "相生（相手が生む）"}
    if GOGYO_OVERCOMES[g1] == g2:
        return {"type": "相剋", "direction": "順", "pattern": "相剋（あなたが剋す）"}
    return {"type": "相剋", "direction": "逆", "pattern": "相剋（相手が剋す）"}


def honmeisei(birth_date):
    """本命星を算出する（立春基準）

    計算式: (11 - 暦年 % 9) を 1-9 に正規化
    ※暦年は立春基準

    Returns:
        dict: {"number": int, "name": str}
    """
    ky = get_kanshi_year(birth_date)
    num = (11 - ky % 9) % 9
    if num == 0:
        num = 9
    return {"number": num, "name": KYUSEI[num - 1]}


def getsumeisei(birth_date):
    """月命星を算出する（節気基準月）

    準拠する対照表: 本命星の3グループ別に、寅月（2月・立春〜）を起点として
    毎月ひとつずつ下がる標準対照表。

    - 一白・四緑・七赤グループ → 寅月(2月) = 八白土星（起点8）
    - 二黒・五黄・八白グループ → 寅月(2月) = 二黒土星（起点2）
    - 三碧・六白・九紫グループ → 寅月(2月) = 五黄土星（起点5）

    例（一白・四緑・七赤グループ）:
        寅月(2月)=八白, 卯月(3月)=七赤, 辰月(4月)=六白, 巳月(5月)=五黄,
        午月(6月)=四緑, 未月(7月)=三碧, 申月(8月)=二黒, 酉月(9月)=一白,
        戌月(10月)=九紫, 亥月(11月)=八白, 子月(12月)=七赤, 丑月(1月)=六白

    Returns:
        dict: {"number": int, "name": str}
    """
    hms = honmeisei(birth_date)
    km = get_kanshi_month(birth_date)  # 1=寅月, 2=卯月, ... 12=丑月

    hms_num = hms["number"]

    # グループ判定と起点（いずれも寅月＝暦月1 のときの値）
    if hms_num in (1, 4, 7):
        base = 8
    elif hms_num in (2, 5, 8):
        base = 2
    else:  # 3, 6, 9
        base = 5

    # 寅月からの経過月数だけ起点から下がる
    offset = km - 1
    num = (base - offset) % 9
    if num <= 0:
        num += 9

    return {"number": num, "name": KYUSEI[num - 1]}


def _day_kanshi_index(d):
    """日付の日干支の番号（甲子=0〜癸亥=59）"""
    from uranai_engine.shichuu import day_pillar  # 循環importを避けるため関数内で読む
    return day_pillar(d)["kanshi_index"]


def _solstice_date(year, kind):
    """その年の冬至（"冬"）・夏至（"夏"）の日付（JST）"""
    utc = datetime.timezone.utc
    if kind == "夏":
        moment = _find_longitude_moment(90, datetime.datetime(year, 4, 1, tzinfo=utc))
    else:
        moment = _find_longitude_moment(270, datetime.datetime(year, 10, 1, tzinfo=utc))
    return moment.date()


def _nearest_kinoene(target):
    """target（date）に最も近い甲子の日を返す（甲子は60日ごとなので、必ず前後30日以内にある）"""
    for offset in range(0, 31):
        for sign in (1, -1):
            d = target + datetime.timedelta(days=sign * offset)
            if _day_kanshi_index(d) == 0:
                return d
    raise RuntimeError("甲子の日が見つからない")  # 到達しない


@functools.lru_cache(maxsize=None)
def _nikka_switch_info(year):
    """その年の冬至・夏至それぞれに最も近い甲子の日（陽遁・陰遁の切り替え日）を返す

    Returns:
        tuple: ((切り替え日, "陽"|"陰", 基準の冬至/夏至の日付), ...) 日付順
    """
    winter = _solstice_date(year, "冬")
    summer = _solstice_date(year, "夏")
    items = [
        (_nearest_kinoene(summer), "陰", summer),  # 夏至側: 甲子日＝九紫から逆に進む
        (_nearest_kinoene(winter), "陽", winter),  # 冬至側: 甲子日＝一白から順に進む
    ]
    return tuple(sorted(items))


def get_nikka_switch_dates(year):
    """その年の陽遁・陰遁の切り替え日 [(date, "陽"|"陰"), ...]（日付順）"""
    return [(d, kind) for d, kind, _ in _nikka_switch_info(year)]


def get_nikka_kyusei(d):
    """日家九星（日盤の中宮星）を算出する

    冬至に最も近い甲子の日から陽遁（甲子日＝一白、以後1日ごとに +1）、
    夏至に最も近い甲子の日から陰遁（甲子日＝九紫、以後1日ごとに -1）。

    切り替え日は 2025-12-21（陽・一白）、2026-06-19（陰・九紫）、
    2026-12-16（陽・一白）で、公開されている暦と一致する。

    【閏の年について】冬至・夏至と甲子のずれが年々大きくなり、約11年ごとに
    閏を入れて調整する。この閏の入れ方は暦書・流派で分かれる（例: 2020年の
    陰遁始めを甲午日・三碧木星とする暦がある）。ここでは閏を入れず、常に
    「冬至・夏至に最も近い甲子の日」で切り替える。閏の期間はsolstice_offset_daysが
    大きくなるので、暦書と食い違う可能性がある日を見分ける目安になる。

    Returns:
        dict: {"number": int, "name": str, "kind": "陽"|"陰",
               "switch_date": date, "days_since_switch": int,
               "solstice_offset_days": int}
            solstice_offset_days は、切り替え日 − 基準の冬至/夏至（日）。
    """
    if isinstance(d, datetime.datetime):
        d = d.date()
    candidates = []
    for year in (d.year - 1, d.year, d.year + 1):
        candidates.extend(_nikka_switch_info(year))
    switch_date, kind, solstice = max(c for c in candidates if c[0] <= d)
    days = (d - switch_date).days
    if kind == "陽":
        number = days % 9 + 1
    else:
        number = 9 - days % 9
    return {
        "number": number, "name": KYUSEI[number - 1], "kind": kind,
        "switch_date": switch_date, "days_since_switch": days,
        "solstice_offset_days": (switch_date - solstice).days,
    }


def get_kyusei_ban(center_num):
    """中央にcenter_numの九星が来るよう、後天定位盤を回転させた方位盤を返す

    後天定位盤（中央=5）を基準に、各方位の九星番号は
        star = ((後天定位盤の基準番号 - 1 + (center_num - 5)) % 9) + 1
    で求まる（九星が「中央→北西→西→北東→南→北→南西→東→南東→中央」の順に
    毎年・毎月1つずつ巡る、という回座順序から導かれる式）。

    Returns:
        dict: {"中央": int, "北": int, "北東": int, ...} （値はいずれも1-9）
    """
    shift = center_num - 5
    return {
        direction: ((ref - 1 + shift) % 9) + 1
        for direction, ref in KYUSEI_BAN_REFERENCE.items()
    }


def classify_kippo(my_gogyo, target_gogyo):
    """自分の五行と、方位盤上のその方位にある九星の五行との関係から、
    生気・退気・比和・死気・殺気のいずれかを判定する

    - 比和: 同じ五行
    - 生気（大吉）: その方位の星の五行が自分の五行を生む（相手→自分）
    - 退気（吉）: 自分の五行がその方位の星の五行を生む（自分→相手）
    - 殺気（大凶）: その方位の星の五行が自分の五行を剋す（相手が自分を剋す）
    - 死気（凶）: 自分の五行がその方位の星の五行を剋す（自分が相手を剋す）
    """
    if my_gogyo == target_gogyo:
        return "比和"
    if GOGYO_GENERATES[target_gogyo] == my_gogyo:
        return "生気"
    if GOGYO_GENERATES[my_gogyo] == target_gogyo:
        return "退気"
    if GOGYO_OVERCOMES[target_gogyo] == my_gogyo:
        return "殺気"
    return "死気"


def get_kippo_summary(honmeisei_name, reference_date=None, getsumei_name=None):
    """指定日時点の年盤・月盤から、本命星にとっての方位吉凶をまとめて返す

    各方位について、次の2つを分けて持つ。
    - year_gogyo / month_gogyo: 五行相性だけの判定（生気・退気・比和・死気・殺気）。
      五黄殺・暗剣殺の方位でも、その方位の星との五行関係をそのまま返す。
    - year_marks / month_marks: かかっている凶殺のリスト（併記用）。
      年盤は 五黄殺・暗剣殺・本命殺・本命的殺・歳破、
      月盤は 五黄殺・暗剣殺・本命殺・本命的殺・月破。

    year_pattern / month_pattern は従来どおり、五黄殺・暗剣殺のときはそれを優先した
    単一の表示用ラベル。

    recommended は、年盤の五行が生気で、年盤・月盤のいずれの凶殺もかかっていない方位。
    該当なしなら空リスト。
    day_recommended は、日盤の五行が生気で、年盤・月盤・日盤のいずれの凶殺もかかっていない方位
    （日破＝その日の十二支の対冲を含む）。

    本命星が中宮に入っている盤では、本命殺・本命的殺の方位は存在しない（None）。
    五黄殺・暗剣殺も、五黄が中宮に入る盤では存在しない。

    歳破は年の十二支の対冲、月破は月の十二支の対冲の方位（丑寅・辰巳・未申・戌亥は
    それぞれ北東・南東・南西・北西）。

    getsumei_name を渡すと、月命殺（本人の月命星が回座する方位）・月命的殺（その対冲）も
    year_marks / month_marks に併記し、推奨方位からも除外する。月命殺は本命殺と同じ
    性質だが本命殺ほど強くないとされ、特に18歳以下で重視するなど流派で扱いが分かれるため、
    既定（None）では出さない。

    Args:
        honmeisei_name: 本命星名（例: "一白水星"）
        reference_date: 「現在」とみなす日付（省略時は実行日）
        getsumei_name: 本人の月命星名。指定したときだけ月命殺・月命的殺を判定する。
    """
    ref = reference_date or datetime.date.today()
    my_gogyo = KYUSEI_GOGYO[honmeisei_name]
    my_number = KYUSEI.index(honmeisei_name) + 1

    year_center = honmeisei(ref)["number"]
    month_center = getsumeisei(ref)["number"]
    year_ban = get_kyusei_ban(year_center)
    month_ban = get_kyusei_ban(month_center)

    def _find_direction(ban, star_num):
        # 該当の星が中宮にいるとき、8方位のどこにも現れないのでNoneを返す。
        return next((d for d, s in ban.items() if s == star_num and d != "中央"), None)

    def _opposite(direction):
        return DIRECTION_OPPOSITE[direction] if direction else None

    year_gosatsu = _find_direction(year_ban, 5)
    month_gosatsu = _find_direction(month_ban, 5)
    year_ankensatsu = _opposite(year_gosatsu)
    month_ankensatsu = _opposite(month_gosatsu)
    year_honmeisatsu = _find_direction(year_ban, my_number)
    month_honmeisatsu = _find_direction(month_ban, my_number)
    year_honmeitekisatsu = _opposite(year_honmeisatsu)
    month_honmeitekisatsu = _opposite(month_honmeisatsu)

    # 日盤（日家九星の盤）。年盤・月盤と同じ方位盤を、その日の中宮星で作る。
    nikka = get_nikka_kyusei(ref)
    day_center = nikka["number"]
    day_ban = get_kyusei_ban(day_center)
    day_gosatsu = _find_direction(day_ban, 5)
    day_ankensatsu = _opposite(day_gosatsu)
    day_honmeisatsu = _find_direction(day_ban, my_number)
    day_honmeitekisatsu = _opposite(day_honmeisatsu)
    from uranai_engine.shichuu import day_pillar as _day_pillar  # 循環importを避ける
    day_branch = _day_pillar(ref)["chishi"]
    nichiha = BRANCH_DIRECTION[CHISHI[(CHISHI.index(day_branch) + 6) % 12]]

    getsumei_number = KYUSEI.index(getsumei_name) + 1 if getsumei_name else None
    year_getsumeisatsu = _find_direction(year_ban, getsumei_number) if getsumei_number else None
    month_getsumeisatsu = _find_direction(month_ban, getsumei_number) if getsumei_number else None
    year_getsumeitekisatsu = _opposite(year_getsumeisatsu)
    month_getsumeitekisatsu = _opposite(month_getsumeisatsu)

    year_branch = CHISHI[(get_kanshi_year(ref) - 4) % 12]
    month_branch = CHISHI[(get_kanshi_month(ref) + 1) % 12]  # 寅月=1 → 寅(index 2)
    saiha = BRANCH_DIRECTION[CHISHI[(CHISHI.index(year_branch) + 6) % 12]]
    getsuha = BRANCH_DIRECTION[CHISHI[(CHISHI.index(month_branch) + 6) % 12]]

    directions = {}
    for d in DIRECTIONS_8:
        year_star_num = year_ban[d]
        month_star_num = month_ban[d]
        year_gogyo = classify_kippo(my_gogyo, KYUSEI_GOGYO[KYUSEI[year_star_num - 1]])
        month_gogyo = classify_kippo(my_gogyo, KYUSEI_GOGYO[KYUSEI[month_star_num - 1]])

        year_pattern = "五黄殺" if d == year_gosatsu else "暗剣殺" if d == year_ankensatsu else year_gogyo
        month_pattern = "五黄殺" if d == month_gosatsu else "暗剣殺" if d == month_ankensatsu else month_gogyo

        year_marks = [
            name for name, hit in (
                ("五黄殺", d == year_gosatsu), ("暗剣殺", d == year_ankensatsu),
                ("本命殺", d == year_honmeisatsu), ("本命的殺", d == year_honmeitekisatsu),
                ("月命殺", d == year_getsumeisatsu), ("月命的殺", d == year_getsumeitekisatsu),
                ("歳破", d == saiha),
            ) if hit
        ]
        month_marks = [
            name for name, hit in (
                ("五黄殺", d == month_gosatsu), ("暗剣殺", d == month_ankensatsu),
                ("本命殺", d == month_honmeisatsu), ("本命的殺", d == month_honmeitekisatsu),
                ("月命殺", d == month_getsumeisatsu), ("月命的殺", d == month_getsumeitekisatsu),
                ("月破", d == getsuha),
            ) if hit
        ]

        day_star_num = day_ban[d]
        day_gogyo = classify_kippo(my_gogyo, KYUSEI_GOGYO[KYUSEI[day_star_num - 1]])
        day_marks = [
            name for name, hit in (
                ("五黄殺", d == day_gosatsu), ("暗剣殺", d == day_ankensatsu),
                ("本命殺", d == day_honmeisatsu), ("本命的殺", d == day_honmeitekisatsu),
                ("日破", d == nichiha),
            ) if hit
        ]

        directions[d] = {
            "year_star": year_star_num, "year_pattern": year_pattern,
            "month_star": month_star_num, "month_pattern": month_pattern,
            "year_gogyo": year_gogyo, "month_gogyo": month_gogyo,
            "year_marks": year_marks, "month_marks": month_marks,
            "day_star": day_star_num, "day_gogyo": day_gogyo, "day_marks": day_marks,
        }

    recommended = [
        d for d in DIRECTIONS_8
        if directions[d]["year_gogyo"] == "生気"
        and not directions[d]["year_marks"] and not directions[d]["month_marks"]
    ]

    # 今日の推奨方位: 日盤で生気、かつ年盤・月盤・日盤のいずれの凶殺もかかっていない方位。
    # （recommended＝年・月の推奨は、検証済みの出力を変えないためそのまま残す）
    day_recommended = [
        d for d in DIRECTIONS_8
        if directions[d]["day_gogyo"] == "生気"
        and not directions[d]["year_marks"] and not directions[d]["month_marks"]
        and not directions[d]["day_marks"]
    ]

    return {
        "day_center": day_center, "day_gosatsu": day_gosatsu, "day_ankensatsu": day_ankensatsu,
        "day_honmeisatsu": day_honmeisatsu, "day_honmeitekisatsu": day_honmeitekisatsu,
        "day_branch": day_branch, "nichiha": nichiha, "day_recommended": day_recommended,
        "nikka": nikka,
        "year_center": year_center, "month_center": month_center,
        "year_gosatsu": year_gosatsu, "year_ankensatsu": year_ankensatsu,
        "month_gosatsu": month_gosatsu, "month_ankensatsu": month_ankensatsu,
        "year_honmeisatsu": year_honmeisatsu, "year_honmeitekisatsu": year_honmeitekisatsu,
        "month_honmeisatsu": month_honmeisatsu, "month_honmeitekisatsu": month_honmeitekisatsu,
        "year_getsumeisatsu": year_getsumeisatsu, "year_getsumeitekisatsu": year_getsumeitekisatsu,
        "month_getsumeisatsu": month_getsumeisatsu, "month_getsumeitekisatsu": month_getsumeitekisatsu,
        "year_branch": year_branch, "month_branch": month_branch,
        "saiha": saiha, "getsuha": getsuha,
        "directions": directions,
        "recommended": recommended,
    }


def calculate(birth_date, hour=None, minute=0, prefecture=None, partner_birth_date=None,
              reference_date=None, include_getsumei_satsu=False):
    """九星気学の鑑定結果を返す

    本命星は立春、月命星は節入りが基準のため、四柱推命の年柱・月柱と
    同じ判定になるよう、時差補正後の日時で算出する。

    Args:
        birth_date: 生年月日
        hour: 出生時刻（時）。Noneなら日付のみで判定する。
        minute: 出生時刻（分）
        prefecture: 出生地名
        partner_birth_date: 相手の生年月日（相性判定時）。本命星は生年月日
                    のみ（立春基準）で決まるため、時刻・出生地は問わない。
        reference_date: 「現在」とみなす日付（省略時は実行日）。吉方位
                    （年盤・月盤ベース）の算出に使う。
        include_getsumei_satsu: Trueなら月命殺・月命的殺も方位盤に併記する
                    （流派により扱いが分かれるため既定はFalse）。

    Returns:
        dict: 本命星・月命星の情報と解釈テキスト
    """
    # 本命星（立春）・月命星（節入り）の判定は、四柱推命と同じ理由でJST
    # （経度補正前）を使う。節気は天文現象であり出生地によらないため。
    _, jst_dt, _ = jisa.apply(birth_date, hour, minute, prefecture)
    target = jst_dt if hour is not None else jst_dt.date()

    hms = honmeisei(target)
    gms = getsumeisei(target)

    # 本命星の解釈テキスト（text/kippo/jiki）を読み込む。
    # 月命星は文章を持たず、星名のみ表示する（本命星と同じ星になることがある）。
    hms_interp = _load_interpretation("honmeisei.json", hms["name"])

    kippo = get_kippo_summary(
        hms["name"], reference_date,
        getsumei_name=gms["name"] if include_getsumei_satsu else None,
    )
    for info in kippo["directions"].values():
        info["year_interpretation"] = _load_kippo_interpretation(info["year_pattern"])
        info["month_interpretation"] = _load_kippo_interpretation(info["month_pattern"])

    # 傾斜宮（月命星中宮の盤で本命星が回座する宮）・同会（年盤・月盤で本命星が
    # 回座する宮）。同会は鑑定日に依存するため、kippoで既に求めた年盤・月盤の
    # 中宮（year_center/month_center）をそのまま使う。
    keishakyuu = get_keishakyuu(hms["number"], gms["number"])
    keishakyuu["interpretation"] = _load_kyuumei_interpretation(keishakyuu["kyuumei"])
    doukai_year = get_doukai(hms["number"], kippo["year_center"])
    doukai_year["interpretation"] = _load_kyuumei_interpretation(doukai_year["kyuumei"])
    doukai_month = get_doukai(hms["number"], kippo["month_center"])
    doukai_month["interpretation"] = _load_kyuumei_interpretation(doukai_month["kyuumei"])

    result = {
        "honmeisei": hms,
        "getsumeisei": gms,
        "honmeisei_interpretation": hms_interp,
        "kippo": kippo,
        "keishakyuu": keishakyuu,
        "doukai": {"year": doukai_year, "month": doukai_month},
    }

    if partner_birth_date:
        partner_hms = honmeisei(partner_birth_date)
        aishou = get_honmeisei_aishou(hms["name"], partner_hms["name"])
        result["partner_honmeisei"] = partner_hms
        result["honmeisei_aishou"] = aishou
        result["honmeisei_aishou_interpretation"] = _load_honmeisei_aishou_interpretation(
            aishou["type"], aishou["direction"]
        )

    return result


def _load_interpretation(filename, key):
    """解釈テキストをJSONから読み込む"""
    path = os.path.join(DATA_DIR, filename)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get(key, {})
    except FileNotFoundError:
        return {}


def _load_honmeisei_aishou_interpretation(aishou_type, direction):
    """本命星相性の解釈テキストを読み込む"""
    path = os.path.join(DATA_DIR, "kyusei_honmeisei_aishou.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}

    type_data = data.get(aishou_type, {})
    if direction is None:
        return type_data
    return type_data.get(direction, {})


def _load_kippo_interpretation(pattern):
    """吉方位（生気・退気・比和・死気・殺気・五黄殺・暗剣殺）の解釈テキストを読み込む"""
    path = os.path.join(DATA_DIR, "kyusei_kippo.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get(pattern, {})
    except FileNotFoundError:
        return {}


# ========== 追加5: 傾斜宮／追加6: 同会 ==========
# 後天定位盤の方位名から、その方位が対応する「宮」の名前への対応表。
# KYUSEI_BAN_REFERENCE のキー（後天八卦の方位）と同じ8方位＋中央。
DIRECTION_KYUUMEI = {
    "北": "坎宮", "北東": "艮宮", "東": "震宮", "南東": "巽宮",
    "南": "離宮", "南西": "坤宮", "西": "兌宮", "北西": "乾宮",
    "中央": "中宮",
}


def get_keishakyuu(honmeisei_number, getsumeisei_number):
    """傾斜宮を判定する

    月命星を中宮に置いた盤（get_kyusei_ban）で、本命星がどの宮に回座するかを
    「◯宮傾斜」として返す。本命星と月命星が同じ場合は本命星が中宮に留まるため
    「中宮傾斜」とする。

    Returns:
        dict: {"kyuumei": "◯宮傾斜"|"中宮傾斜", "direction": str|None}
    """
    if honmeisei_number == getsumeisei_number:
        return {"kyuumei": "中宮傾斜", "direction": None}
    ban = get_kyusei_ban(getsumeisei_number)
    direction = next(d for d, s in ban.items() if s == honmeisei_number and d != "中央")
    return {"kyuumei": f"{DIRECTION_KYUUMEI[direction]}傾斜", "direction": direction}


def get_doukai(honmeisei_number, center_number):
    """同会を判定する（年盤／月盤共通。center_numberに年盤・月盤それぞれの中宮を渡す）

    その盤（年盤なら年盤、月盤なら月盤）で本命星がどの宮に回座しているかを
    「◯宮同会」として返す。本命星自身が中宮に入っている年・月は「中宮同会」。

    Returns:
        dict: {"kyuumei": "◯宮同会"|"中宮同会", "direction": str|None}
    """
    if honmeisei_number == center_number:
        return {"kyuumei": "中宮同会", "direction": None}
    ban = get_kyusei_ban(center_number)
    direction = next(d for d, s in ban.items() if s == honmeisei_number and d != "中央")
    return {"kyuumei": f"{DIRECTION_KYUUMEI[direction]}同会", "direction": direction}


# 宮ごとの運気の質（傾斜宮＝内面・深層の性格傾向、同会＝その時期の運気の質、
# 両方に共通して使う簡潔な一言。詳細な解説文はdata/kyusei_kyuumei.jsonにまとめる）。
def _load_kyuumei_interpretation(kyuumei):
    """傾斜宮・同会（◯宮傾斜／◯宮同会）の解釈テキストを読み込む"""
    path = os.path.join(DATA_DIR, "kyusei_kyuumei.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get(kyuumei, {})
    except FileNotFoundError:
        return {}
