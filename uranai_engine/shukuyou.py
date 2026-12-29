"""宿曜占星術エンジン

旧暦変換→27宿の算出、相性判定を行う。
"""

import datetime
import json
import os

from uranai_engine.config import SHUKU_27

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")


def _to_lunar_date(birth_date):
    """新暦→旧暦変換

    lunarcalendarを使って旧暦の月・日を返す。
    """
    from lunarcalendar import Converter, Solar

    if isinstance(birth_date, datetime.datetime):
        d = birth_date.date()
    else:
        d = birth_date

    solar = Solar(d.year, d.month, d.day)
    lunar = Converter.Solar2Lunar(solar)
    return {"year": lunar.year, "month": lunar.month, "day": lunar.day, "isleap": lunar.isleap}


# 旧暦各月1日（朔日）の基準宿インデックス（0=昴宿）
# 八雲院・こよみのページで確認済みの伝統テーブル
# 旧暦1月=室宿(22), 2月=奎宿(24), 3月=胃宿(26), 4月=畢宿(1),
# 5月=参宿(3), 6月=鬼宿(5), 7月=張宿(8), 8月=角宿(11),
# 9月=氐宿(13), 10月=心宿(15), 11月=斗宿(18), 12月=虚宿(20)
#
# 【閏月の扱い】lunarcalendarはleap月もisleap=Trueのまま同じ月番号を返す
# （例: 閏5月はmonth=5, isleap=True）。本テーブルは月番号のみを見るため、
# 閏月は直前の通常月と同じ基準宿を使う近似になっている。閏月の朔は
# 本来その瞬間の実際の朔（月齢0）の黄経で27宿を割り出すべきだが、
# このテーブルはそこまで精密ではない。閏月生まれの宿は数日〜1宿分
# ずれる可能性がある既知の限界事項として明記しておく。
MONTH_BASE = {
    1: 22,  # 室宿
    2: 24,  # 奎宿
    3: 26,  # 胃宿
    4: 1,   # 畢宿
    5: 3,   # 参宿
    6: 5,   # 鬼宿
    7: 8,   # 張宿
    8: 11,  # 角宿
    9: 13,  # 氐宿
    10: 15, # 心宿
    11: 18, # 斗宿
    12: 20, # 虚宿
}


def get_shuku(birth_date):
    """生年月日から27宿を算出する

    旧暦日付を使ったルックアップテーブル方式:
    旧暦の月日から宿を算出する。

    算出式: (旧暦月の基準宿インデックス + 旧暦日 - 1) % 27
    """
    lunar = _to_lunar_date(birth_date)

    base = MONTH_BASE.get(lunar["month"], 0)
    idx = (base + lunar["day"] - 1) % 27

    return {"index": idx, "name": SHUKU_27[idx], "lunar": lunar}


SYNODIC_MONTH_DAYS = 29.530588


def _moon_age_days(birth_date):
    """指定日の月齢（直前の朔からの経過日数）を返す（検算・デバッグ用）

    「旧暦日 ≒ 月齢 + 1」が成り立つはずなので、get_shuku_debug()の
    内部整合性チェックに使う。ephemの朔（新月）計算を利用する。
    """
    import ephem

    if isinstance(birth_date, datetime.datetime):
        d = birth_date.date()
    else:
        d = birth_date

    # 正午JST基準で計算する（日付境界付近での朔判定のブレを避けるため）
    dt = datetime.datetime(d.year, d.month, d.day, 12, 0)
    dt_utc = dt - datetime.timedelta(hours=9)
    prev_new_moon = ephem.previous_new_moon(ephem.Date(dt_utc))
    return float(ephem.Date(dt_utc) - prev_new_moon)


def get_shuku_debug(birth_date, strict=False):
    """宿算出の内部値をすべて出力するデバッグモード

    旧暦年・旧暦月・旧暦日・朔日宿・加算オフセット・最終添字に加え、
    「旧暦日 ≒ 月齢 + 1」の内部整合性チェック結果も含める
    （閏月やlunarcalendarのズレを検出する目的。ズレが大きい場合は
    is_consistentがFalseになるが、これは異常終了ではなく参考情報）。

    Returns:
        dict: {
            "lunar_year", "lunar_month", "lunar_day", "isleap",
            "sakujitsu_shuku_index", "sakujitsu_shuku_name",
            "offset", "final_index", "final_name",
            "moon_age_days", "expected_lunar_day", "is_consistent",
        }
    """
    lunar = _to_lunar_date(birth_date)
    base = MONTH_BASE.get(lunar["month"], 0)
    offset = lunar["day"] - 1
    idx = (base + offset) % 27

    moon_age = _moon_age_days(birth_date)
    expected_lunar_day = moon_age + 1
    # 朔の瞬間や日界付近では±1日程度のズレが出うるため、許容差を設ける
    # 朔（新月）の瞬間がその日の正午より後だと、月齢は前の周期の末尾（29日台）で
    # 数えられる。朔望月（約29.53日）で1周する量なので、周期をまたぐ差は同じ日とみなす。
    diff = abs(lunar["day"] - expected_lunar_day)
    is_consistent = min(diff, abs(diff - SYNODIC_MONTH_DAYS)) <= 1.5
    if strict:
        # 内部アサーション: 旧暦日 ≒ 月齢 + 1。崩れていれば旧暦変換か朔の計算が誤っている。
        assert is_consistent, (
            f"旧暦日と月齢が不整合: {birth_date} 旧暦{lunar['month']}月{lunar['day']}日 "
            f"月齢{moon_age:.2f}（期待旧暦日≒{expected_lunar_day:.2f}）"
        )

    return {
        "lunar_year": lunar["year"],
        "lunar_month": lunar["month"],
        "lunar_day": lunar["day"],
        "isleap": lunar["isleap"],
        "sakujitsu_shuku_index": base,
        "sakujitsu_shuku_name": SHUKU_27[base],
        "offset": offset,
        "final_index": idx,
        "final_name": SHUKU_27[idx],
        "moon_age_days": moon_age,
        "expected_lunar_day": expected_lunar_day,
        "is_consistent": is_consistent,
    }


def get_aishou(shuku1_idx, shuku2_idx):
    """2宿の相性パターンを判定する

    距離 = (shuku2 - shuku1) % 27 で7パターンに分類。

    Returns:
        dict: {"pattern": str, "distance": int, "range": str}
    """
    dist = (shuku2_idx - shuku1_idx) % 27

    if dist == 0:
        pattern = "命"
        range_type = "同宿"
    elif dist == 9:
        pattern = "業"
        range_type = "中距離"
    elif dist == 18:
        pattern = "胎"
        range_type = "中距離"
    elif dist in (1, 2, 3):
        pattern = "栄親"
        range_type = "近距離"
    elif dist in (24, 25, 26):
        pattern = "親栄"
        range_type = "近距離"
    elif dist in (4, 5, 6):
        pattern = "友衰"
        range_type = "中距離"
    elif dist in (21, 22, 23):
        pattern = "衰友"
        range_type = "中距離"
    elif dist in (7, 8):
        pattern = "安壊"
        range_type = "遠距離"
    elif dist in (19, 20):
        pattern = "壊安"
        range_type = "遠距離"
    elif dist in (10, 11, 12, 13, 14, 15, 16, 17):
        pattern = "危成"
        if dist in (10, 11, 12, 13):
            range_type = "遠距離"
        else:
            range_type = "遠距離"
    else:
        pattern = "不明"
        range_type = "不明"

    return {"pattern": pattern, "distance": dist, "range": range_type}


def calculate(birth_date, partner_birth_date=None):
    """宿曜占星術の鑑定結果を返す

    Args:
        birth_date: 生年月日
        partner_birth_date: 相手の生年月日（相性判定時）

    Returns:
        dict: 宿の情報と解釈テキスト
    """
    shuku = get_shuku(birth_date)
    # 本質・恋愛・天職の解説は data/shukuyo.json（外部データ）から読み込む。
    # {"honshitsu": "...", "renai": "...", "tenshoku": "..."}
    shuku_interp = _load_interpretation("shukuyo.json", shuku["name"])

    result = {
        "shuku": shuku,
        "shuku_interpretation": shuku_interp,
    }

    if partner_birth_date:
        partner_shuku = get_shuku(partner_birth_date)
        partner_interp = _load_interpretation("shukuyo.json", partner_shuku["name"])
        aishou = get_aishou(shuku["index"], partner_shuku["index"])
        aishou_interp = _load_aishou_interpretation(aishou["pattern"], aishou["range"])

        result["partner_shuku"] = partner_shuku
        result["partner_interpretation"] = partner_interp
        result["aishou"] = aishou
        result["aishou_interpretation"] = aishou_interp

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


def _load_aishou_interpretation(pattern, range_type):
    """相性解釈テキストを読み込む"""
    path = os.path.join(DATA_DIR, "shukuyou_aishou.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}

    pattern_data = data.get(pattern, {})
    if "distances" in pattern_data:
        return pattern_data["distances"].get(range_type, {})
    return pattern_data.get("general", {})
