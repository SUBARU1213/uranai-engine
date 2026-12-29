"""時差補正モジュール — 出生時刻を鑑定用の時刻に直す

出生届に書かれた時刻には、次の2つのズレが含まれる。

1. 夏時刻（1948-1951年のサマータイム）… 時計が1時間進められていた
2. 標準時と地方時のズレ … 日本標準時は東経135度基準のため、
   出生地の経度に応じて実際の太陽の位置とズレる

この2つを補正した「地方平均時」を求め、四柱推命の日柱・月柱・時柱、
および九星気学の判定に使う。宿曜二十七宿は暦日（補正前の日付）で算出するため
この補正を通さない。
"""

import datetime
import math

from uranai_engine.config import (
    PREFECTURE_LONGITUDE, STANDARD_MERIDIAN,
    SUMMER_TIME_PERIODS, SUMMER_TIME_OFFSET_MINUTES,
)


def equation_of_time_minutes(d):
    """指定日の均時差（分）を返す近似式（誤差はおおむね±1分程度）

    均時差は「平均太陽時と視太陽時（実際の太陽の位置）のズレ」で、
    地球の公転軌道が楕円であることと地軸の傾きから生じる。年間を通じて
    -14分から+16分程度の範囲で変動する。経度補正（地方標準時と地方平均時
    のズレ）とは別の要因なので、両方を足して初めて「視太陽時」になる。

    Args:
        d: date（うるう年を考慮した通日で近似するため年は問わない）

    Returns:
        float: 均時差（分）。正なら日時計が進む（視太陽時が平均太陽時より進む）。
    """
    day_of_year = d.timetuple().tm_yday
    b = math.radians((360 / 365) * (day_of_year - 81))
    return 9.87 * math.sin(2 * b) - 7.53 * math.cos(b) - 1.5 * math.sin(b)


def longitude_correction_minutes(prefecture):
    """出生地の代表経度と標準時子午線（東経135度）との差から、地方平均時への補正分を算出する

    Args:
        prefecture: 出生地名（例: "東京都（23区）"）

    Returns:
        int or None: 補正分（正=時刻を進める、負=時刻を遅らせる）。
                      出生地が未指定/不明な場合はNone。
    """
    longitude = PREFECTURE_LONGITUDE.get(prefecture)
    if longitude is None:
        return None
    # 経度1度につき4分（360度=24時間）。JSのMath.round()と挙動を揃えるため
    # 四捨五入は「0.5を常に正の方向へ」丸める。
    return int(math.floor((longitude - STANDARD_MERIDIAN) * 4 + 0.5))


def is_summer_time(birth_datetime):
    """出生日時が夏時刻（1948-1951年のサマータイム）期間内かを返す

    Args:
        birth_datetime: 出生届に書かれた壁時計の日時（datetime）

    Returns:
        bool
    """
    return any(
        start <= birth_datetime < end for start, end in SUMMER_TIME_PERIODS
    )


def apply(birth_date, hour=None, minute=0, prefecture=None):
    """出生日時に時差補正をかける

    補正は 1.夏時刻 → 2.経度 の順に適用する。

    夏時刻補正と経度補正は性質が異なる。夏時刻補正は「狂った時計を直して
    本当のJSTを求める」補正なので、節気（節入り・立春など）との比較にも
    使ってよい絶対時刻になる。一方、経度補正（地方平均時）は出生地の
    太陽の位置に合わせるためのものであり、時柱の算出にのみ意味を持つ。
    節気は天文現象（世界中どこでも同時刻に起こる）なので、経度補正後の
    時刻と比較すると出生地によって判定がぶれてしまう。
    そのため、経度補正前のJST（夏時刻補正のみ済み）も別途返す。

    【タイムゾーンの扱い】birth_dateはJSTの壁時計の日付として扱われる。
    datetimeのtzinfoが付いていても無視され、時刻はhour/minute引数で
    別途JSTとして渡す設計（birth_date自身の時刻成分も使わない）。
    UTC等のタイムゾーン付きdatetimeを渡しても変換やエラーは起きず、
    日付部分だけがそのままJSTの日付として扱われるので、呼び出し側で
    事前にJSTへ変換してから渡すこと。

    Args:
        birth_date: 生年月日（date or datetime）。JSTの壁時計の日付として
                    扱う。tzinfoが付いていても無視される。
        hour: 出生時刻（時）。JST。Noneなら時刻不詳。
        minute: 出生時刻（分）。JST。
        prefecture: 出生地名

    Returns:
        tuple: (補正後のdatetime, JST（夏時刻補正のみ）のdatetime, 補正内容のdict or None)
            年柱・月柱（立春・節入りとの比較）は必ずJST側を使うこと。
            日柱・時柱は補正後のdatetimeを使う。
            時刻不詳の場合は (その日の0時のdatetime, 同じ値, None)。
            補正が一切かからない場合も dict は None。
    """
    base_date = birth_date.date() if isinstance(birth_date, datetime.datetime) else birth_date

    if hour is None:
        # 時刻不詳。補正はかけず、日付だけを持つdatetimeを返す。
        midnight = datetime.datetime.combine(base_date, datetime.time(0, 0))
        return midnight, midnight, None

    base_dt = datetime.datetime.combine(base_date, datetime.time(hour, minute))

    # 1. 夏時刻補正（進んでいた時計を戻す）— ここまでが「真のJST」
    summer_minutes = -SUMMER_TIME_OFFSET_MINUTES if is_summer_time(base_dt) else 0
    jst_dt = base_dt + datetime.timedelta(minutes=summer_minutes)

    # 2. 経度補正＋均時差補正（未指定・不明な出生地なら補正なし）— 時柱専用。
    # 経度補正だけでは「地方標準時とのズレ」しか直らないため、視太陽時
    # （実際の太陽の位置に基づく時刻）を名乗るなら均時差も合わせて補正する。
    longitude_minutes = longitude_correction_minutes(prefecture) if prefecture else None
    eot_minutes = round(equation_of_time_minutes(base_date)) if longitude_minutes is not None else None
    solar_time_minutes = (longitude_minutes + eot_minutes) if longitude_minutes is not None else None

    total_minutes = summer_minutes + (solar_time_minutes or 0)
    corrected_dt = base_dt + datetime.timedelta(minutes=total_minutes)

    if not summer_minutes and longitude_minutes is None:
        # 補正材料が何もない（出生地未指定かつ夏時刻期間外）
        return corrected_dt, jst_dt, None

    info = {
        "prefecture": prefecture if longitude_minutes is not None else None,
        "longitude": PREFECTURE_LONGITUDE[prefecture] if longitude_minutes is not None else None,
        "summer_time": summer_minutes != 0,
        "summer_time_minutes": summer_minutes,
        "longitude_minutes": longitude_minutes or 0,
        "equation_of_time_minutes": eot_minutes or 0,
        "correction_minutes": total_minutes,
        "original_time": f"{hour:02d}:{minute:02d}",
        "corrected_time": corrected_dt.strftime("%H:%M"),
        "date_changed": corrected_dt.date() != base_date,
        "corrected_date": corrected_dt.strftime("%Y-%m-%d"),
    }
    return corrected_dt, jst_dt, info
