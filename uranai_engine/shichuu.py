"""四柱推命エンジン

年柱・月柱・日柱・時柱を算出し、命式を返す。
"""

import calendar
import datetime
import json
import math
import os

from uranai_engine.config import (
    TENKAN, CHISHI, KANSHI_60, GOKODUN, GOSODUN, TENKAN_GOGYO, TENKAN_INYO,
    MONTH_CHISHI,
)
from uranai_engine import jisa
from uranai_engine.jisa import longitude_correction_minutes, is_summer_time  # 後方互換の再エクスポート
from uranai_engine.sekki import get_kanshi_year, get_kanshi_month, get_kanshi_month_info, get_setsu_dates
from uranai_engine import meishiki

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")

# ========== 子の刻（23:00〜翌0:59）の扱い ==========
# 日柱は0:00で切り替わるが、23:00〜23:59（子の刻の前半。早子時）の日柱を当日とみるか
# 翌日とみるかは流派で分かれる。どちらも、この時間帯の時柱の時干は「翌日の日干」から出す。
# 判定は日柱・時柱の算出と同じ「補正後の時刻」で行う。年柱・月柱（節入りとの前後）、
# 九星、宿曜には影響しない。
ZI_MODE_SHOSHI = "子初換日"   # 23時で日を切り替える（日柱は翌日の干支）。既定
ZI_MODE_YASHI = "夜子時"      # 23時台も日柱は当日のまま
DEFAULT_ZI_MODE = ZI_MODE_SHOSHI
ZI_MODE_LABELS = {
    ZI_MODE_SHOSHI: "子初換日（23時で日を切り替え）",
    ZI_MODE_YASHI: "夜子時（23時台も日柱は当日のまま、時干は翌日の日干から）",
}


def normalize_zi_mode(value):
    """フォームの値などを 子初換日／夜子時 のどちらかにそろえる（不明なら既定の子初換日）"""
    return value if value in ZI_MODE_LABELS else DEFAULT_ZI_MODE

# 日干支のアンカー: 1987-05-14 (JDN=2446930) が癸亥（干支番号59, 甲子=0）
# → 干支index = (JDN + 49) % 60
DAY_KANSHI_OFFSET = 49

# ========== 相性判定（日干・日支） ==========
# 五行相生（生む方向）: 木→火→土→金→水→木
GOGYO_GENERATES = {"木": "火", "火": "土", "土": "金", "金": "水", "水": "木"}
# 五行相剋（剋す方向）: 木→土→水→火→金→木
GOGYO_OVERCOMES = {"木": "土", "土": "水", "水": "火", "火": "金", "金": "木"}

# 支合（六合）
CHISHI_GOU_PAIRS = {
    frozenset(p) for p in [("子", "丑"), ("寅", "亥"), ("卯", "戌"),
                            ("辰", "酉"), ("巳", "申"), ("午", "未")]
}
# 三合局（同じグループなら三合）
CHISHI_SANGOU_GROUPS = [
    {"申", "子", "辰"},  # 水局
    {"亥", "卯", "未"},  # 木局
    {"寅", "午", "戌"},  # 火局
    {"巳", "酉", "丑"},  # 金局
]
# 冲（対冲）
CHISHI_CHUU_PAIRS = {
    frozenset(p) for p in [("子", "午"), ("丑", "未"), ("寅", "申"),
                            ("卯", "酉"), ("辰", "戌"), ("巳", "亥")]
}
# 刑（三刑・子卯の刑）
CHISHI_KEI_PAIRS = {
    frozenset(p) for p in [
        ("寅", "巳"), ("巳", "申"), ("寅", "申"),  # 寅巳申（無恩の刑）
        ("丑", "戌"), ("戌", "未"), ("丑", "未"),  # 丑戌未（持勢の刑）
        ("子", "卯"),  # 子卯（無礼の刑）
    ]
}
# 害
CHISHI_GAI_PAIRS = {
    frozenset(p) for p in [("子", "未"), ("丑", "午"), ("寅", "巳"),
                            ("卯", "辰"), ("申", "亥"), ("酉", "戌")]
}
# 破
CHISHI_HA_PAIRS = {
    frozenset(p) for p in [("子", "酉"), ("丑", "辰"), ("寅", "亥"),
                            ("卯", "午"), ("巳", "申"), ("未", "戌")]
}


def get_nikkan_aishou(nikkan1, nikkan2):
    """2人の日干から相性パターンを判定する

    五行の比和・相生・相剋で分類する。

    Returns:
        dict: {"type": "比和"|"相生"|"相剋", "direction": None|"順"|"逆", "pattern": str}
    """
    g1 = TENKAN_GOGYO[nikkan1]
    g2 = TENKAN_GOGYO[nikkan2]

    if g1 == g2:
        return {"type": "比和", "direction": None, "pattern": "比和"}
    if GOGYO_GENERATES[g1] == g2:
        return {"type": "相生", "direction": "順", "pattern": "相生（あなたが生む）"}
    if GOGYO_GENERATES[g2] == g1:
        return {"type": "相生", "direction": "逆", "pattern": "相生（相手が生む）"}
    if GOGYO_OVERCOMES[g1] == g2:
        return {"type": "相剋", "direction": "順", "pattern": "相剋（あなたが剋す）"}
    return {"type": "相剋", "direction": "逆", "pattern": "相剋（相手が剋す）"}


def get_nisshi_aishou(nisshi1, nisshi2):
    """2人の日支から相性パターンを判定する

    同支・三合・支合・冲・刑・害・破の優先順位で分類する
    （複数該当しうる組み合わせは、この順で最初に一致したものを採用）。

    Returns:
        dict: {"pattern": str}
    """
    if nisshi1 == nisshi2:
        return {"pattern": "同支"}

    pair = frozenset((nisshi1, nisshi2))

    for group in CHISHI_SANGOU_GROUPS:
        if nisshi1 in group and nisshi2 in group:
            return {"pattern": "三合"}
    if pair in CHISHI_GOU_PAIRS:
        return {"pattern": "支合"}
    if pair in CHISHI_CHUU_PAIRS:
        return {"pattern": "冲"}
    if pair in CHISHI_KEI_PAIRS:
        return {"pattern": "刑"}
    if pair in CHISHI_GAI_PAIRS:
        return {"pattern": "害"}
    if pair in CHISHI_HA_PAIRS:
        return {"pattern": "破"}
    return {"pattern": "無関係"}


def _kanshi_index(tenkan, chishi):
    """天干と地支から六十干支番号(0-59)を返す"""
    ti = TENKAN.index(tenkan)
    ci = CHISHI.index(chishi)
    for i in range(60):
        if i % 10 == ti and i % 12 == ci:
            return i
    raise ValueError(f"Invalid kanshi: {tenkan}{chishi}")


# ========== 十神判定（大運・流年の解釈に使う） ==========
# (五行関係, 日干と陰陽が同じか) → 十神名
_JUNISHIN_NAMES = {
    ("比", True): "比肩", ("比", False): "劫財",
    ("生", True): "食神", ("生", False): "傷官",     # 日主が生む
    ("剋", True): "偏財", ("剋", False): "正財",     # 日主が剋す
    ("被剋", True): "七殺", ("被剋", False): "正官",  # 日主を剋す
    ("被生", True): "偏印", ("被生", False): "印綬",  # 日主を生む
}


def get_junishin(day_tenkan, target_tenkan):
    """日干から見た対象天干の十神を返す（比肩・劫財・食神・傷官・偏財・正財・七殺・正官・偏印・印綬）"""
    day_gogyo = TENKAN_GOGYO[day_tenkan]
    day_inyo = TENKAN_INYO[day_tenkan]
    t_gogyo = TENKAN_GOGYO[target_tenkan]
    same_inyo = (TENKAN_INYO[target_tenkan] == day_inyo)

    if t_gogyo == day_gogyo:
        key = "比"
    elif GOGYO_GENERATES[day_gogyo] == t_gogyo:
        key = "生"
    elif GOGYO_OVERCOMES[day_gogyo] == t_gogyo:
        key = "剋"
    elif GOGYO_OVERCOMES[t_gogyo] == day_gogyo:
        key = "被剋"
    else:
        key = "被生"

    return _JUNISHIN_NAMES[(key, same_inyo)]


# ========== 大運・流年（運勢の流れ） ==========

def get_daiun_direction(year_tenkan, gender):
    """大運の順行・逆行を判定する

    陽干の年（甲丙戊庚壬）に生まれた男性、陰干の年（乙丁己辛癸）に生まれた
    女性は順行（月柱から60干支を先へ進む）。それ以外は逆行。

    Returns:
        bool: True=順行, False=逆行
    """
    is_yang_year = TENKAN_INYO[year_tenkan] == "陽"
    is_male = gender == "男性"
    return is_yang_year == is_male


def _get_next_setsu(birth_dt):
    """出生日時より後で最初に訪れる節入りの(名前, 日時)を返す"""
    kanshi_y = get_kanshi_year(birth_dt)
    candidates = sorted(
        (dt, name) for name, dt in get_setsu_dates(kanshi_y).items() if dt > birth_dt
    )
    if not candidates:
        # 立春基準年の12節（小寒まで）の範囲を出生日時が超えている場合のフォールバック
        candidates = sorted(
            (dt, name) for name, dt in get_setsu_dates(kanshi_y + 1).items() if dt > birth_dt
        )
    dt, name = candidates[0]
    return name, dt


def get_daiun_start(birth_dt, forward):
    """大運の起算（何歳何か月から最初の大運期に入るか）を算出する

    節入りとの日数差を「三日一年法」（3日＝1年、1日＝4か月）で年数に換算する。
    順行なら次の節入りまで、逆行なら直前の節入りからの日数を使う
    （中気ではなく必ず「節」を使う。例: 丑月の直前の節は小寒、寅月の直前の
    節は立春——啓蟄・雨水などの中気は使わない）。

    Args:
        birth_dt: 生年月日時（datetime）。時刻不明の場合は当日0時。
        forward: 順行ならTrue

    Returns:
        dict: {"years": int, "months": int, "total_days": float,
               "setsu_name": str, "setsu_datetime": datetime}
            setsu_name/setsu_datetimeは起算の基準にした節（デバッグ用）。
    """
    if forward:
        setsu_name, target = _get_next_setsu(birth_dt)
        delta_days = (target - birth_dt).total_seconds() / 86400
    else:
        info = get_kanshi_month_info(birth_dt)
        setsu_name, target = info["setsu_name"], info["setsu_datetime"]
        delta_days = (birth_dt - target).total_seconds() / 86400

    # 四捨五入（ちょうど半分は切り上げ）。Pythonのround()は偶数丸めで、
    # 36.5→36になりJS版（Math.round: 36.5→37）と食い違うため、明示的に切り上げる。
    total_months = math.floor(delta_days * 4 + 0.5)
    years, months = divmod(total_months, 12)
    return {
        "years": years, "months": months, "total_days": delta_days,
        "setsu_name": setsu_name, "setsu_datetime": target,
    }


def _add_years_months(dt, years, months):
    """日時に年・月を加算する（月末超過はその月の末日に丸める）"""
    total_month_index = dt.month - 1 + months
    new_year = dt.year + years + total_month_index // 12
    new_month = total_month_index % 12 + 1
    max_day = calendar.monthrange(new_year, new_month)[1]
    new_day = min(dt.day, max_day)
    return dt.replace(year=new_year, month=new_month, day=new_day)


def _format_daiun_age_label(years, months):
    """大運の年齢ラベルを整形する（端数の月を切り捨てず表示する）"""
    if months == 0:
        return f"{years}歳"
    return f"{years}歳{months}か月"


def get_daiun_age_offset(birth_dt, birth_kanshi_year, start):
    """最初の大運期が始まる年齢を、立春基準暦年の差として返す

    get_daiun_start()の"years"（三日一年法で出した継続的な年齢の年部分だけを
    切り捨てた値）をそのまま年齢バケットの境界に使うと、その端数の月数が
    立春をまたぐケースで大運期と流年（立春基準暦年）の対応がずれてしまう。
    そこで実際に大運が始まる暦日（出生日時＋起算年数・か月）を求め、
    その日が属する立春基準暦年と出生暦年の差を「年齢」として使う。
    current_age（同じく立春基準暦年の差）と単位を揃えることで、
    大運期の判定と流年の判定が常に整合する。

    Args:
        birth_dt: 生年月日時（datetime）。get_daiun_start()に渡したものと同じ。
        birth_kanshi_year: 出生の立春基準暦年
        start: get_daiun_start()の返り値

    Returns:
        int: 最初の大運期が始まる年齢（立春基準暦年の差）
    """
    first_daiun_start_dt = _add_years_months(birth_dt, start["years"], start["months"])
    return get_kanshi_year(first_daiun_start_dt) - birth_kanshi_year


def get_daiun_pillars(month_kanshi_index, forward, count=9):
    """月柱から60干支を順行・逆行にたどり、大運の干支列を生成する

    Returns:
        list[dict]: [{"tenkan","chishi","kanshi","kanshi_index"}, ...]
    """
    pillars = []
    for i in range(1, count + 1):
        idx = (month_kanshi_index + i) % 60 if forward else (month_kanshi_index - i) % 60
        tenkan = TENKAN[idx % 10]
        chishi = CHISHI[idx % 12]
        pillars.append({"tenkan": tenkan, "chishi": chishi, "kanshi": tenkan + chishi, "kanshi_index": idx})
    return pillars


def get_ryuunen_pillar(kanshi_year):
    """指定した立春基準年（暦年）の年柱（流年）を返す（year_pillar()と同じ式）"""
    idx = (kanshi_year - 4) % 60
    tenkan = TENKAN[idx % 10]
    chishi = CHISHI[idx % 12]
    return {"tenkan": tenkan, "chishi": chishi, "kanshi": tenkan + chishi, "kanshi_index": idx}


def get_getsuun_pillar(kanshi_year, month_num):
    """指定した立春基準年・節気基準の暦月（1=寅月〜12=丑月）の月柱（月運）を返す

    その年の年柱（流年）の天干から五虎遁で月干を出す（month_pillar()と同じ式）。

    Returns:
        dict: {"tenkan","chishi","kanshi","month_num"}
    """
    yp = get_ryuunen_pillar(kanshi_year)
    chishi = MONTH_CHISHI[month_num]
    start_tenkan = GOKODUN[yp["tenkan"]]
    start_idx = TENKAN.index(start_tenkan)
    tenkan = TENKAN[(start_idx + month_num - 1) % 10]
    return {"tenkan": tenkan, "chishi": chishi, "kanshi": tenkan + chishi, "month_num": month_num}


def get_getsuun_list(kanshi_year, nikkan):
    """指定した立春基準年の12か月分の月運（十神付き）を返す"""
    result = []
    for month_num in range(1, 13):
        p = get_getsuun_pillar(kanshi_year, month_num)
        result.append({**p, "junishin": get_junishin(nikkan, p["tenkan"])})
    return result


def year_pillar(birth_date):
    """年柱を算出する

    Args:
        birth_date: 生年月日(date)または生年月日時(datetime)。
                    立春の判定は日時で行うため、時刻がわかる場合はdatetimeを渡す。

    Returns:
        dict: {"tenkan": str, "chishi": str, "kanshi": str}
    """
    ky = get_kanshi_year(birth_date)
    idx = (ky - 4) % 60
    tenkan = TENKAN[idx % 10]
    chishi = CHISHI[idx % 12]
    return {"tenkan": tenkan, "chishi": chishi, "kanshi": tenkan + chishi}


def month_pillar(birth_date):
    """月柱を算出する

    節入りは日付ではなく日時で判定する。節入り時刻以降が当月、それ以前は前月。

    Args:
        birth_date: 生年月日(date)または生年月日時(datetime)。
                    dateを渡した場合は0時として扱う（＝節入り当日は前月）。

    Returns:
        dict: {"tenkan": str, "chishi": str, "kanshi": str, "month_num": int,
               "setsu_name": str, "setsu_datetime": datetime}
    """
    info = get_kanshi_month_info(birth_date)
    km = info["month"]
    yp = year_pillar(birth_date)

    # 地支: 暦月に対応（1月=寅, 2月=卯, ...）
    chishi = MONTH_CHISHI[km]

    # 天干: 五虎遁で年干から導出
    year_tenkan = yp["tenkan"]
    start_tenkan = GOKODUN[year_tenkan]
    start_idx = TENKAN.index(start_tenkan)
    month_tenkan_idx = (start_idx + km - 1) % 10
    tenkan = TENKAN[month_tenkan_idx]

    setsu_dt = info["setsu_datetime"]
    return {
        "tenkan": tenkan,
        "chishi": chishi,
        "kanshi": tenkan + chishi,
        "month_num": km,
        "setsu_name": info["setsu_name"],
        "setsu_datetime": setsu_dt,
        # 検算用の表示文字列（例: "清明 4月5日 06:05"）
        "setsu_text": f"{info['setsu_name']} {setsu_dt.month}月{setsu_dt.day}日 {setsu_dt:%H:%M}",
        "month_label": f"{chishi}月",
    }


def _julian_day_number(d):
    """グレゴリオ暦の日付からユリウス通日(JDN)を返す

    date.toordinal()（先発グレゴリオ暦の通日）を利用するため、
    閏年判定（100年/400年ルールを含む）は標準ライブラリに委ねる。
    月別日数テーブルを自前で持たないので閏年バグが再発しない。
    """
    # date(1,1,1).toordinal() == 1 で、その日のJDNは1721426
    return d.toordinal() + 1721425


def day_pillar(birth_date):
    """日柱を算出する

    日干支は60日周期。ユリウス通日から直接
        干支index = (JDN + DAY_KANSHI_OFFSET) % 60
    で求める。

    アンカー: 1987-05-14 (JDN=2446930) = 癸亥（干支番号59, 甲子=0）
    以下の既知日で検証済み:
        1900-01-01 = 甲戌 / 1949-10-01 = 甲子
        1987-05-14 = 癸亥 / 2000-01-01 = 戊午

    Returns:
        dict: {"tenkan": str, "chishi": str, "kanshi": str, "kanshi_index": int}
    """
    if isinstance(birth_date, datetime.datetime):
        d = birth_date.date()
    else:
        d = birth_date

    idx = (_julian_day_number(d) + DAY_KANSHI_OFFSET) % 60

    tenkan = TENKAN[idx % 10]
    chishi = CHISHI[idx % 12]
    return {
        "tenkan": tenkan,
        "chishi": chishi,
        "kanshi": tenkan + chishi,
        "kanshi_index": idx,
    }


def hour_pillar(birth_date, hour=None, minute=0):
    """時柱を算出する

    時干は、渡された birth_date の日干から五鼠遁で導く。したがって、23:00-23:59
    （子の刻の前半）の時柱を出すときは、翌日の日付を渡すこと（calculate() がそうする。
    子初換日・夜子時のどちらでも、この時間帯の時干は翌日の日干から出す）。

    なお calculate() から呼ばれる場合、ここに渡る birth_date / hour は
    経度補正「後」の日時である（補正で日をまたいだ場合は繰り越し済み）。

    Args:
        birth_date: 生年月日（経度補正後の日付）
        hour: 時刻（0-23）。Noneの場合は時柱なし。
        minute: 分（0-59）。地支は2時間刻みのため判定には使用しない。

    Returns:
        dict or None: {"tenkan": str, "chishi": str, "kanshi": str} or None
    """
    if hour is None:
        return None

    # 時刻→地支（2時間刻み）
    # 子時=23:00-00:59, 丑時=01:00-02:59, ...
    hour_branches = [
        (23, 1, 0),   # 子
        (1, 3, 1),    # 丑
        (3, 5, 2),    # 寅
        (5, 7, 3),    # 卯
        (7, 9, 4),    # 辰
        (9, 11, 5),   # 巳
        (11, 13, 6),  # 午
        (13, 15, 7),  # 未
        (15, 17, 8),  # 申
        (17, 19, 9),  # 酉
        (19, 21, 10), # 戌
        (21, 23, 11), # 亥
    ]

    chishi_idx = 0
    for start, end, idx in hour_branches:
        if start == 23:
            if hour >= 23 or hour < 1:
                chishi_idx = idx
                break
        elif start <= hour < end:
            chishi_idx = idx
            break

    chishi = CHISHI[chishi_idx]

    # 天干: 五鼠遁で日干から導出
    dp = day_pillar(birth_date)
    day_tenkan = dp["tenkan"]
    start_tenkan = GOSODUN[day_tenkan]
    start_idx = TENKAN.index(start_tenkan)
    tenkan_idx = (start_idx + chishi_idx) % 10
    tenkan = TENKAN[tenkan_idx]

    return {"tenkan": tenkan, "chishi": chishi, "kanshi": tenkan + chishi}


def calculate(birth_date, hour=None, minute=0, prefecture=None, partner_birth_date=None,
              gender=None, reference_date=None, zi_mode=DEFAULT_ZI_MODE):
    """四柱推命の命式を計算する

    Args:
        birth_date: datetime.date or datetime.datetime
        hour: 出生時刻（時）。Noneの場合は時柱なし。
        minute: 出生時刻（分）
        prefecture: 出生地名。指定かつ時刻がある場合、経度差から
                    地方平均時に補正した日時で命式を算出する。
        partner_birth_date: 相手の生年月日（相性判定時）。時刻・出生地は
                    問わず、日柱（暦日）のみで日干・日支の相性を判定する。
        gender: "男性" または "女性"。指定時のみ大運・流年を算出する
                    （順行・逆行の判定に性別が必要なため）。
        reference_date: 「現在」とみなす日付（省略時は実行日）。
                    どの大運期・流年が現在に当たるかの判定に使う。
        zi_mode: 子の刻（補正後の23:00〜23:59）の扱い。子初換日（既定。日柱は翌日の干支）
                    または夜子時（日柱は当日のまま）。時干はどちらも翌日の日干から出す。
                    年柱・月柱・九星・宿曜には影響しない。

    時刻がある場合、以下の順で補正する:
        1. 夏時刻（1948-1951年）に該当すれば60分戻して日本標準時に直す
        2. 出生地の経度差から地方平均時に補正する

    【日付の扱い】
    時刻系は用途で分ける。
    - 年柱・月柱: 立春・節入りとの前後判定なので、経度補正・均時差補正を加えない
      JST（夏時刻期間のみ1時間戻した時刻）で判定する。節気は世界中どこでも同時刻に
      起こる天文現象で、節入り時刻もJSTのため、同じ時刻系で比べる必要がある。
    - 日柱・時柱: 経度補正と均時差補正を加えた地方真太陽時で算出する。
    ※宿曜二十七宿だけは暦日（補正前の日付）で算出するため、この関数は通らない。

    Returns:
        dict: 命式情報
    """
    if zi_mode not in ZI_MODE_LABELS:
        raise ValueError(f"zi_mode は {tuple(ZI_MODE_LABELS)} のどちらか: {zi_mode!r}")
    corrected_dt, jst_dt, time_correction = jisa.apply(birth_date, hour, minute, prefecture)

    if hour is None:
        # 時刻不詳。日付のみで判定し、時柱は立てない。
        calc_target = jst_dt.date()
        calc_hour = None
        calc_minute = 0
    else:
        # 節気（立春・節入り）との比較はJST（経度補正前）で行う。節気は
        # 世界中どこでも同時刻に起こる天文現象なので、出生地による地方
        # 平均時（経度補正）を混ぜて比較すると出生地によって判定がぶれる。
        # 経度補正は時柱の算出にのみ使う（下のday_pillar/hour_pillarを参照）。
        calc_target = jst_dt
        calc_hour = corrected_dt.hour
        calc_minute = corrected_dt.minute

    yp = year_pillar(calc_target)
    mp = month_pillar(calc_target)
    # 日柱・時柱は補正後の日時で出す。補正後が23:00以降（子の刻の前半）のときだけ、
    # 時干を翌日の日干から出し、日柱は zi_mode で決める（子初換日なら翌日の干支）。
    base_date = corrected_dt.date()
    zi_early = hour is not None and corrected_dt.hour >= 23
    if zi_early:
        next_date = base_date + datetime.timedelta(days=1)
        dp = day_pillar(next_date if zi_mode == ZI_MODE_SHOSHI else base_date)
        hp = hour_pillar(next_date, calc_hour, calc_minute)
    else:
        dp = day_pillar(base_date)
        hp = hour_pillar(base_date, calc_hour, calc_minute)

    # 日干（日柱の天干）が命式の中心
    nikkan = dp["tenkan"]
    nikkan_gogyo = TENKAN_GOGYO[nikkan]
    nikkan_inyo = TENKAN_INYO[nikkan]

    # 解釈テキスト読み込み
    interpretation = _load_nikkanshi_interpretation(nikkan)

    # 追加1: 身強・身弱 / 追加2: 用神 / 追加3: 十二運 / 追加4: 空亡
    # （engines/meishiki.py。既存の四柱算出結果を読むだけで、算出そのものには手を入れない）
    shinkyoujaku = meishiki.get_shinkyoujaku(
        nikkan, yp["chishi"], mp["chishi"], dp["chishi"],
        hour_chishi=hp["chishi"] if hp else None,
        year_tenkan=yp["tenkan"], hour_tenkan=hp["tenkan"] if hp else None,
    )
    youjin = meishiki.get_youjin(nikkan, shinkyoujaku["level"])
    kuubou = meishiki.get_kuubou(dp["kanshi_index"])
    kuubou_hits = {
        "year": meishiki.is_kuubou(kuubou, yp["chishi"]),
        "month": meishiki.is_kuubou(kuubou, mp["chishi"]),
        "day": meishiki.is_kuubou(kuubou, dp["chishi"]),
        "hour": meishiki.is_kuubou(kuubou, hp["chishi"]) if hp else None,
    }
    junii = {
        "year": meishiki.get_junii(nikkan, yp["chishi"]),
        "month": meishiki.get_junii(nikkan, mp["chishi"]),
        "day": meishiki.get_junii(nikkan, dp["chishi"]),
        "hour": meishiki.get_junii(nikkan, hp["chishi"]) if hp else None,
    }

    # 追加9: 神殺 / 追加10: 格局 / 追加11: 命式内の干合・支合・半合・三合・冲・刑 / 追加12: 蔵干の十神
    _chishi_pillars = [("年支", yp["chishi"]), ("月支", mp["chishi"]), ("日支", dp["chishi"])]
    _tenkan_pillars = [("年干", yp["tenkan"]), ("月干", mp["tenkan"]), ("日干", dp["tenkan"])]
    if hp:
        _chishi_pillars.append(("時支", hp["chishi"]))
        _tenkan_pillars.append(("時干", hp["tenkan"]))

    shinsatsu = meishiki.get_shinsatsu(nikkan, dp["chishi"], _chishi_pillars)
    # 格局の透干は、年干・月干・時干（日干は自分自身なので数えない。時刻不明なら時干なし）
    gekkyoku = meishiki.get_gekkyoku(
        nikkan, mp["chishi"],
        visible_tenkan=[t for label, t in _tenkan_pillars if label != "日干"])
    own_kankei = {
        "tenkan": meishiki.get_own_tenkan_kankei(_tenkan_pillars),
        "chishi": meishiki.get_own_chishi_kankei(_chishi_pillars),
    }
    zoukan = {
        "year": meishiki.get_zoukan_with_junishin(nikkan, yp["chishi"]),
        "month": meishiki.get_zoukan_with_junishin(nikkan, mp["chishi"]),
        "day": meishiki.get_zoukan_with_junishin(nikkan, dp["chishi"]),
        "hour": meishiki.get_zoukan_with_junishin(nikkan, hp["chishi"]) if hp else None,
    }

    result = {
        "year_pillar": yp,
        "month_pillar": mp,
        "day_pillar": dp,
        "hour_pillar": hp,
        "nikkan": nikkan,
        "nikkan_gogyo": nikkan_gogyo,
        "nikkan_inyo": nikkan_inyo,
        "interpretation": interpretation,
        "time_correction": time_correction,
        # 節入り判定に使った出生時刻（JST、経度・均時差補正なし）。時刻不詳ならNone。
        "judged_time_text": (
            f"{jst_dt.month}月{jst_dt.day}日 {jst_dt:%H:%M}" if hour is not None else None
        ),
        "shinkyoujaku": shinkyoujaku,
        "youjin": youjin,
        "kuubou": kuubou,
        "kuubou_hits": kuubou_hits,
        "junii": junii,
        "zi_mode": {"mode": zi_mode, "label": ZI_MODE_LABELS[zi_mode],
                    "applied": zi_early, "hour_known": hour is not None},
        "shinsatsu": shinsatsu,
        "shinsatsu_interpretation": _load_shinsatsu_interpretation(),
        "gekkyoku": gekkyoku,
        "own_kankei": own_kankei,
        "zoukan": zoukan,
    }

    if partner_birth_date:
        partner_dp = day_pillar(partner_birth_date)
        nikkan_aishou = get_nikkan_aishou(nikkan, partner_dp["tenkan"])
        nisshi_aishou = get_nisshi_aishou(dp["chishi"], partner_dp["chishi"])

        result["partner_day_pillar"] = partner_dp
        result["nikkan_aishou"] = nikkan_aishou
        result["nisshi_aishou"] = nisshi_aishou
        result["nikkan_aishou_interpretation"] = _load_nikkan_aishou_interpretation(
            nikkan_aishou["type"], nikkan_aishou["direction"]
        )
        result["nisshi_aishou_interpretation"] = _load_nisshi_aishou_interpretation(
            nisshi_aishou["pattern"]
        )

    # 日運（今日の日柱が、本人の日干から見て何の十神にあたるか）。月運・流年と同じ考え方。
    # 日柱の切り替えは0時（出生時の日柱と同じ基準）。性別は関係しないので常に出す。
    today = reference_date or datetime.date.today()
    day_p = day_pillar(today)
    nichiun_junishin = get_junishin(nikkan, day_p["tenkan"])
    result["current_nichiun"] = {
        "tenkan": day_p["tenkan"], "chishi": day_p["chishi"], "kanshi": day_p["kanshi"],
        "junishin": nichiun_junishin,
        "date_text": f"{today.month}月{today.day}日",
        "junishin_interpretation": _load_junishin_interpretation(nichiun_junishin),
        "junishin_strength_note": meishiki.get_junishin_strength_note(
            nichiun_junishin, shinkyoujaku["level"]
        ),
    }

    if gender:
        mp_index = _kanshi_index(mp["tenkan"], mp["chishi"])
        forward = get_daiun_direction(yp["tenkan"], gender)

        if isinstance(calc_target, datetime.datetime):
            daiun_birth_dt = calc_target
        else:
            daiun_birth_dt = datetime.datetime(calc_target.year, calc_target.month, calc_target.day)
        start = get_daiun_start(daiun_birth_dt, forward)

        ref = reference_date or datetime.date.today()
        ref_dt = datetime.datetime.combine(ref, datetime.time.min)
        # 立春基準の生年（命式用。立春前生まれなら実際の生年の前年になる）。
        # 流年の対象年（どの年の流年を並べるか）と「今年」の判定にだけ使う。
        birth_kanshi_year = get_kanshi_year(calc_target)
        # 実際の生年（入力した生年月日の暦年）。年齢ラベルはこちらで数える。
        # 命式用の年を年齢計算に使うと、立春前（1月〜立春前）生まれで年齢が
        # 1歳大きく出て、実際の生年で数えている大運の年齢ラベルと食い違う。
        # 年齢ラベルは「流年の暦年 − 実際の生年」＝その年に迎える年齢
        # （満年齢。数え年ではない）で、大運・流年で同じ基準にそろえる。
        birth_calendar_year = birth_date.year
        kanshi_year_shift = birth_calendar_year - birth_kanshi_year  # 0（通常）か1（立春前生まれ）
        current_kanshi_year = get_kanshi_year(ref)
        current_age = current_kanshi_year - birth_calendar_year

        # 大運期の年齢ラベルは、起算年数・か月（three-day-one-year法）に
        # 単純に10年刻みを足すだけの継続的な値をそのまま表示する（端数の
        # 月を切り捨てない）。各大運期の実際の開始日時（出生日時＋この
        # 継続年数）を計算し、「今」がどの区間に入るかを日時で直接比較する
        # ことで、「現在の大運」判定も同じ継続的な基準に揃える。
        raw_pillars = get_daiun_pillars(mp_index, forward, count=9)
        boundary_dates = [
            _add_years_months(daiun_birth_dt, start["years"] + i * 10, start["months"])
            for i in range(len(raw_pillars) + 1)
        ]

        daiun_list = []
        for i, p in enumerate(raw_pillars):
            label_years = start["years"] + i * 10
            label_months = start["months"]
            daiun_list.append({
                **p,
                "junishin": get_junishin(nikkan, p["tenkan"]),
                "age_start_label": _format_daiun_age_label(label_years, label_months),
                "age_end_label": _format_daiun_age_label(label_years + 10, label_months),
                "is_current": boundary_dates[i] <= ref_dt < boundary_dates[i + 1],
            })

        # 追加3・追加2: 大運各段の十二運と、用神から見た喜神・忌神
        for d in daiun_list:
            d["junii"] = meishiki.get_junii(nikkan, d["chishi"])
            d["kikijin"] = meishiki.classify_kikijin(youjin, d["tenkan"])
            d["kuubou"] = meishiki.is_kuubou(kuubou, d["chishi"])
            d["shinsatsu"] = meishiki.get_shinsatsu_for_chishi(nikkan, dp["chishi"], d["chishi"])

        daiun_not_started = ref_dt < boundary_dates[0]
        current_index = next(
            (i for i, d in enumerate(daiun_list) if d["is_current"]), 0
        )
        current_daiun_base = daiun_list[current_index]
        # 流年（1年ごとの表）を組み立てるため、現在の大運期だけ「立春基準
        # 暦年の差」に変換する（get_daiun_age_offset。current_ageと単位を
        # 揃えることで、"今年"の流年が正しい暦年に一致する）。
        current_daiun_kanshi_offset = get_daiun_age_offset(
            daiun_birth_dt, birth_kanshi_year,
            {"years": start["years"] + current_index * 10, "months": start["months"]},
        )
        # current_daiun_kanshi_offset は「立春基準の生年からの差」。表示・公開する
        # age_start/age_end は実際の生年基準（流年の年齢ラベルと同じ）に直す。
        current_daiun = {
            **current_daiun_base,
            "age_start": current_daiun_kanshi_offset - kanshi_year_shift,
            "age_end": current_daiun_kanshi_offset - kanshi_year_shift + 10,
            "junishin_interpretation": _load_junishin_interpretation(current_daiun_base["junishin"]),
            "junishin_strength_note": meishiki.get_junishin_strength_note(
                current_daiun_base["junishin"], shinkyoujaku["level"]
            ),
        }

        ryuunen_list = []
        for kanshi_offset in range(current_daiun_kanshi_offset, current_daiun_kanshi_offset + 10):
            ky = birth_kanshi_year + kanshi_offset
            rp = get_ryuunen_pillar(ky)
            ryuunen_list.append({
                **rp,
                "junishin": get_junishin(nikkan, rp["tenkan"]),
                "age": ky - birth_calendar_year,
                "kanshi_year": ky,
                "is_current": ky == current_kanshi_year,
            })

        # 追加3・追加2: 流年各年の十二運と、用神から見た喜神・忌神
        for r in ryuunen_list:
            r["junii"] = meishiki.get_junii(nikkan, r["chishi"])
            r["kikijin"] = meishiki.classify_kikijin(youjin, r["tenkan"])
            r["kuubou"] = meishiki.is_kuubou(kuubou, r["chishi"])
            r["shinsatsu"] = meishiki.get_shinsatsu_for_chishi(nikkan, dp["chishi"], r["chishi"])

        current_ryuunen = next((r for r in ryuunen_list if r["is_current"]), None)
        getsuun_list = None
        current_getsuun = None
        if current_ryuunen:
            current_month = get_kanshi_month(ref)
            getsuun_list = get_getsuun_list(current_ryuunen["kanshi_year"], nikkan)
            for g in getsuun_list:
                g["is_current"] = g["month_num"] == current_month
            current_getsuun = next(g for g in getsuun_list if g["is_current"])
            current_getsuun = {
                **current_getsuun,
                "junishin_interpretation": _load_junishin_interpretation(current_getsuun["junishin"]),
                "junishin_strength_note": meishiki.get_junishin_strength_note(
                    current_getsuun["junishin"], shinkyoujaku["level"]
                ),
            }

            current_ryuunen = {
                **current_ryuunen,
                "junishin_interpretation": _load_junishin_interpretation(current_ryuunen["junishin"]),
                "junishin_strength_note": meishiki.get_junishin_strength_note(
                    current_ryuunen["junishin"], shinkyoujaku["level"]
                ),
            }

        result["gender"] = gender
        result["current_age"] = current_age
        result["daiun_direction"] = "順行" if forward else "逆行"
        result["daiun_start"] = start
        result["daiun_not_started"] = daiun_not_started
        result["daiun_list"] = daiun_list
        result["current_daiun"] = current_daiun
        result["ryuunen_list"] = ryuunen_list
        result["current_ryuunen"] = current_ryuunen
        result["getsuun_list"] = getsuun_list
        result["current_getsuun"] = current_getsuun

    return result


def _load_nikkan_aishou_interpretation(aishou_type, direction):
    """日干相性の解釈テキストを読み込む"""
    path = os.path.join(DATA_DIR, "shichuu_nikkan_aishou.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}

    type_data = data.get(aishou_type, {})
    if direction is None:
        return type_data
    return type_data.get(direction, {})


def _load_nisshi_aishou_interpretation(pattern):
    """日支相性の解釈テキストを読み込む"""
    path = os.path.join(DATA_DIR, "shichuu_nisshi_aishou.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    return data.get(pattern, {})


def _load_junishin_interpretation(junishin_name):
    """十神（大運・流年）の解釈テキストを読み込む"""
    path = os.path.join(DATA_DIR, "shichuu_junishin.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    return data.get(junishin_name, {})


def _load_nikkanshi_interpretation(nikkan):
    """日干の解釈テキストをJSONから読み込む（日柱の天干に対応するもの）

    data/nikkan.json（外部データ）から {"text": "..."} を読み込む。
    後日 data/nisshi.json（日支12種）も揃った際は、こちらと合わせて
    日柱全体の解釈として組み立てる想定。
    """
    path = os.path.join(DATA_DIR, "nikkan.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get(nikkan, {})
    except FileNotFoundError:
        return {}


def _load_shinsatsu_interpretation():
    """神殺（桃花殺・駅馬殺・華蓋殺・天乙貴人・羊刃）の解釈テキストを読み込む"""
    path = os.path.join(DATA_DIR, "shichuu_shinsatsu.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
