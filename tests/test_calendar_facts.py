"""暦の上で確認できる事実を使ったテスト（実在の人物の生年月日は使わない）"""
import datetime

from uranai_engine import jisa, kyusei, shichuu, shukuyou

TOKYO = "東京都（23区）"
D = datetime.date


def pillars(*args, **kwargs):
    return shichuu.calculate(*args, **kwargs)


def test_day_pillar_anchors():
    assert shichuu.day_pillar(D(1949, 10, 1))["kanshi"] == "甲子"
    assert shichuu.day_pillar(D(2000, 1, 1))["kanshi"] == "戊午"


def test_year_and_month_change_at_risshun():
    # 2024年の立春は2月4日17:27（JST）
    before = pillars(D(2024, 2, 4), hour=17, minute=0, prefecture=TOKYO)
    after = pillars(D(2024, 2, 4), hour=18, minute=0, prefecture=TOKYO)
    assert before["year_pillar"]["kanshi"] == "癸卯"
    assert after["year_pillar"]["kanshi"] == "甲辰"
    assert after["month_pillar"]["kanshi"] == "丙寅"


def test_honmeisei_2024():
    assert kyusei.calculate(D(2024, 6, 1))["honmeisei"]["name"] == "三碧木星"


def test_lunar_new_year_is_shitsushuku():
    # 旧暦1月1日（2024年は2月10日）の宿は室宿
    assert shukuyou.calculate(D(2024, 2, 10))["shuku"]["name"] == "室宿"


def test_summer_time_is_detected():
    assert jisa.is_summer_time(datetime.datetime(1950, 6, 1, 12, 0))
    assert not jisa.is_summer_time(datetime.datetime(1952, 6, 1, 12, 0))


def test_unknown_birth_time_has_no_hour_pillar():
    assert pillars(D(2000, 1, 1))["hour_pillar"] is None


def test_gender_adds_daiun():
    r = pillars(D(2000, 1, 1), gender="女性", reference_date=D(2026, 1, 1))
    assert len(r["daiun_list"]) == 9
