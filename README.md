# uranai-engine

四柱推命・九星気学・宿曜占星術の「暦の計算」を行う Python ライブラリです。
A Python library for Japanese divination calendar calculations: Four Pillars of Destiny (BaZi / Shichu Suimei), Nine Star Ki (Kyusei Kigaku) and Sukuyo (27 lunar mansions).

## 特徴 / Features

- 節入りを太陽黄経から分単位で算出 / Solar terms computed from the Sun's ecliptic longitude
- 出生地の経度と均時差による時刻補正 / True solar time correction by birthplace (Japanese prefectures)
- 1948〜1951年の日本の夏時刻に対応 / Handles Japan's 1948-1951 daylight saving time
- 子の刻の扱いを選択可能 / Selectable day-boundary convention for the Zi hour
- 大運・流年・月運・日運、身強弱、用神、神殺、格局 / Luck cycles and chart analysis
- 九星の本命星・月命星・方位吉凶、宿曜の宿と相性 / Nine Star directions and Sukuyo compatibility

鑑定の解説文は含みません。計算結果の解釈欄は空になります。
No interpretation texts are included; the interpretation fields are empty.

## インストール / Install

```
pip install .
```

## 使い方 / Usage

```python
import datetime
from uranai_engine import shichuu

r = shichuu.calculate(datetime.date(2000, 1, 1), hour=12, prefecture="東京都（23区）")
print(r["day_pillar"]["kanshi"])
```

## テスト / Tests

```
pip install .[test]
pytest
```

## 注意 / Notes

流派によって扱いが分かれる項目があります。
Conventions differ between schools; verify results against your own standard.

## License

MIT
