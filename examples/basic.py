"""使用例: python -m examples.basic"""
import datetime

from uranai_engine import kyusei, shichuu, shukuyou

birth = datetime.date(2000, 1, 1)

s = shichuu.calculate(birth, hour=12, minute=0, prefecture="東京都（23区）")
for label, key in (("年柱", "year_pillar"), ("月柱", "month_pillar"),
                   ("日柱", "day_pillar"), ("時柱", "hour_pillar")):
    print(label, s[key]["kanshi"])

k = kyusei.calculate(birth)
print("本命星", k["honmeisei"]["name"], "/ 月命星", k["getsumeisei"]["name"])

print("宿", shukuyou.calculate(birth)["shuku"]["name"])
