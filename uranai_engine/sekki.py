"""節気計算モジュール — 全占術の共通基盤

ephemを使って太陽黄経から節気日時を算出し、
立春基準の暦年・節気基準の暦月を提供する。
"""

import datetime
import math
import ephem

from uranai_engine.config import SETSU_LONGITUDES, SETSU_MONTH

# JST offset
JST = datetime.timezone(datetime.timedelta(hours=9))


def _sun_longitude_at(dt_utc):
    """指定UTC日時の太陽の視黄経（度）を返す

    節気は太陽の「視黄経」（光行差・章動を含む、その時点の真の春分点基準）が
    規定の度数に達した瞬間として定義される（国立天文台 暦要項）。

    ephem.Ecliptic(sun) にBodyを直接渡すと光行差・章動を含まない幾何学的な
    黄経になり、視黄経より約36秒角大きくなる。太陽は約150秒角/時で進むため、
    そのままでは節入りが約14分早くずれる。
    そこで sun.ra / sun.dec（視位置・その時点の分点）から黄経に変換する。
    """
    d = ephem.Date(dt_utc)
    sun = ephem.Sun()
    sun.compute(d)
    apparent = ephem.Equatorial(sun.ra, sun.dec, epoch=d)
    ecl = ephem.Ecliptic(apparent)
    return math.degrees(float(ecl.lon))


def _find_longitude_moment(target_deg, search_start):
    """search_start(UTC datetime)以降で太陽黄経がtarget_degになる瞬間(JST naive datetime)を返す"""
    start = search_start
    end = start + datetime.timedelta(days=120)

    # 粗いスキャンで大まかな位置を特定
    step = datetime.timedelta(days=1)
    prev_lon = None
    cursor = start

    while cursor < end:
        lon = _sun_longitude_at(cursor)

        if prev_lon is not None:
            if _crosses_target(prev_lon, lon, target_deg):
                end = cursor
                start = cursor - step
                break
        prev_lon = lon
        cursor += step
    else:
        raise ValueError(
            f"Could not find solar longitude {target_deg}° after {search_start}"
        )

    # 二分探索で精度を上げる
    for _ in range(50):
        mid = start + (end - start) / 2
        lon = _sun_longitude_at(mid)

        diff = (lon - target_deg) % 360
        if diff > 180:
            diff -= 360

        if abs(diff) < 0.0001:
            break

        if diff < 0:
            start = mid
        else:
            end = mid

    # UTCからJSTに変換
    result_jst = mid.replace(tzinfo=datetime.timezone.utc).astimezone(JST)
    result_jst = result_jst.replace(tzinfo=None)

    # 分単位に四捨五入する。
    # 暦要項の公表も分単位であり、JS版に渡す節入りテーブルも分精度のため、
    # ここで丸めておくことで両実装の判定結果を完全に一致させる。
    return _round_to_minute(result_jst)


def _round_to_minute(dt):
    """秒を四捨五入して分単位のdatetimeにする"""
    rounded = dt.replace(second=0, microsecond=0)
    if dt.second >= 30 or (dt.second == 29 and dt.microsecond >= 500000):
        rounded += datetime.timedelta(minutes=1)
    return rounded


def _crosses_target(lon1, lon2, target):
    """lon1からlon2に進む間にtargetを通過したか"""
    d1 = (target - lon1) % 360
    d2 = (lon2 - lon1) % 360

    if d2 < 5 and d1 <= d2 and d1 >= 0:
        return True
    return False


def get_risshun(year):
    """指定年の立春日時(JST, naive datetime)を返す"""
    # 立春(315°)は毎年2月上旬。1月1日UTCから探索すれば十分。
    search_start = datetime.datetime(year, 1, 1, tzinfo=datetime.timezone.utc)
    return _find_longitude_moment(315, search_start)


def get_setsu_dates(year):
    """指定年（立春基準年）の12節の日時をdict形式で返す

    Returns:
        dict: {"立春": datetime, "啓蟄": datetime, ...}
        立春〜小寒の1年分。
    """
    result = {}

    # 各節気の大まかな時期（月）を使って探索開始点を決める
    # yearは立春基準年なので、立春はyear年2月頃、小寒はyear+1年1月頃
    approx_months = {
        "立春": (year, 1),
        "啓蟄": (year, 2),
        "清明": (year, 3),
        "立夏": (year, 4),
        "芒種": (year, 5),
        "小暑": (year, 6),
        "立秋": (year, 7),
        "白露": (year, 8),
        "寒露": (year, 9),
        "立冬": (year, 10),
        "大雪": (year, 11),
        "小寒": (year, 12),
    }

    for name, longitude in SETSU_LONGITUDES.items():
        y, m = approx_months[name]
        search_start = datetime.datetime(y, m, 1, tzinfo=datetime.timezone.utc)
        result[name] = _find_longitude_moment(longitude, search_start)

    return result


def get_kanshi_year(birth_date):
    """立春基準の暦年を返す"""
    year = birth_date.year
    risshun = get_risshun(year)

    if isinstance(birth_date, datetime.datetime):
        birth_dt = birth_date
    else:
        birth_dt = datetime.datetime(birth_date.year, birth_date.month, birth_date.day)

    if birth_dt < risshun:
        return year - 1
    return year


def get_kanshi_month(birth_date):
    """節気基準の暦月（1〜12）を返す

    Returns:
        int: 暦月（1=寅月〜12=丑月）
    """
    return get_kanshi_month_info(birth_date)["month"]


def get_kanshi_month_info(birth_date):
    """節気基準の暦月と、その根拠になった節入りを返す

    節入りは日付ではなく日時（分単位）で比較する。
    節入り時刻以降は当月、それ以前は前月。

    Args:
        birth_date: 生年月日（date）または生年月日時（datetime）。
                    dateを渡した場合は0時として扱う（＝節入り当日は前月）。

    Returns:
        dict: {
            "month": int,          # 暦月（1=寅月〜12=丑月）
            "setsu_name": str,     # その暦月を始めた節気名（例: "清明"）
            "setsu_datetime": datetime,  # その節入り日時（JST）
        }
    """
    if isinstance(birth_date, datetime.datetime):
        birth_dt = birth_date
    else:
        birth_dt = datetime.datetime(birth_date.year, birth_date.month, birth_date.day)

    # 立春基準年の節気を取得
    kanshi_y = get_kanshi_year(birth_date)
    setsu = get_setsu_dates(kanshi_y)

    # 節気を日付順にソート
    ordered = sorted(
        [(name, dt) for name, dt in setsu.items()],
        key=lambda x: x[1]
    )

    # 出生日時がどの節気区間に属するかを判定（節入り時刻以降が当月）
    for i, (name, dt) in enumerate(ordered):
        if birth_dt < dt:
            if i == 0:
                # 立春より前。前年の小寒以降＝丑月。
                prev_setsu = get_setsu_dates(kanshi_y - 1)["小寒"]
                return {
                    "month": 12,
                    "setsu_name": "小寒",
                    "setsu_datetime": prev_setsu,
                }
            prev_name, prev_dt = ordered[i - 1]
            return {
                "month": SETSU_MONTH[prev_name],
                "setsu_name": prev_name,
                "setsu_datetime": prev_dt,
            }

    # どの節入りよりも後＝最後の節（小寒）以降
    last_name, last_dt = ordered[-1]
    return {
        "month": SETSU_MONTH[last_name],
        "setsu_name": last_name,
        "setsu_datetime": last_dt,
    }
