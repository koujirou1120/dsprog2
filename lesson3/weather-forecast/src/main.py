"""気象庁の天気予報ビューア (Flet 0.70+)

pip install "flet>=0.70" requests
python weather_app.py
"""

import asyncio
from datetime import datetime
from functools import lru_cache

import flet as ft
import requests

AREA_URL = "https://www.jma.go.jp/bosai/common/const/area.json"
FORECAST_URL = "https://www.jma.go.jp/bosai/forecast/data/forecast/{code}.json"
WEEKDAYS = "月火水木金土日"
TIMEOUT = 10

session = requests.Session()


# ---------------------------------------------------------------- データ取得
@lru_cache(maxsize=1)
def fetch_offices() -> tuple[tuple[str, str, str], ...]:
    """予報区の一覧 (コード, 名前, 地方名)。起動中は1回だけ取得してキャッシュする。"""
    res = session.get(AREA_URL, timeout=TIMEOUT)
    res.raise_for_status()
    data = res.json()
    centers = data.get("centers", {})
    rows = []
    for code, info in data["offices"].items():
        parent = info.get("parent", "")
        group = centers.get(parent, {}).get("name", "その他")
        rows.append((parent or "~", code, info["name"], group))  # 地方不明は最後
    rows.sort()  # 地方コード順 -> 予報区コード順
    return tuple((code, name, group) for _, code, name, group in rows)


def _fmt_date(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    return f"{d.month}/{d.day}({WEEKDAYS[d.weekday()]})"


def _num(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _at(items: list, i: int):
    return items[i] if i < len(items) else ""


def _parse_daily(block: dict) -> list[dict]:
    """今日〜明後日の予報。区域ごとに、日別の天気・降水確率(最大)・気温。"""
    series = block["timeSeries"]
    weather_ts = series[0]
    pop_ts = series[1] if len(series) > 1 else None
    temp_ts = series[2] if len(series) > 2 else None

    # 降水確率: 区域コード -> {日付: その日の最大値}
    pops: dict[str, dict[str, int]] = {}
    if pop_ts:
        for area in pop_ts["areas"]:
            per_day: dict[str, int] = {}
            for t, p in zip(pop_ts["timeDefines"], area.get("pops", [])):
                v = _num(p)
                if v is not None:
                    day = t[:10]
                    per_day[day] = max(per_day.get(day, 0), v)
            pops[area["area"]["code"]] = per_day

    # 気温: 代表地点(先頭)の 日付 -> [最低, 最高]
    # 同じ日に2つ値があれば、小さい方を最低・大きい方を最高とする。
    # 1つだけの日は時刻で判断する(00時=朝の最低、09時=日中の最高)。
    temps: dict[str, list[int | None]] = {}
    temp_point = ""
    if temp_ts and temp_ts["areas"]:
        point = temp_ts["areas"][0]
        temp_point = point["area"]["name"]
        raw: dict[str, list[tuple[str, int]]] = {}
        for t, v in zip(temp_ts["timeDefines"], point.get("temps", [])):
            n = _num(v)
            if n is not None:
                raw.setdefault(t[:10], []).append((t[11:13], n))
        for day, vals in raw.items():
            nums = [n for _, n in vals]
            if len(nums) >= 2:
                temps[day] = [min(nums), max(nums)]
            elif vals[0][0] == "00":
                temps[day] = [nums[0], None]
            else:
                temps[day] = [None, nums[0]]

    result = []
    for area in weather_ts["areas"]:
        days = []
        for t, w in zip(weather_ts["timeDefines"], area.get("weathers", [])):
            day = t[:10]
            tmin, tmax = temps.get(day, [None, None])
            days.append(
                {
                    "date": _fmt_date(t),
                    "weather": w.replace("　", " "),  # 全角スペースを整える
                    "pop": pops.get(area["area"]["code"], {}).get(day),
                    "tmin": tmin,
                    "tmax": tmax,
                }
            )
        result.append({"area": area["area"]["name"], "days": days, "point": temp_point})
    return result


# 週間予報の天気は文章ではなく天気コード(100番台=晴れ, 200=くもり, 300=雨, 400=雪)
CODE_ICONS = {"1": "☀️", "2": "☁️", "3": "☔️", "4": "⛄️"}


def code_icon(code) -> str:
    return CODE_ICONS.get(str(code)[:1], "")


def _parse_weekly(block: dict) -> list[dict]:
    """週間予報。区域ごとに、日別の天気アイコン・降水確率・最低/最高気温。"""
    series = block["timeSeries"]
    weather_ts = series[0]
    temp_ts = series[1] if len(series) > 1 else None

    # 気温: 代表地点(先頭)の 日付 -> (最低, 最高)
    temps: dict[str, tuple[int | None, int | None]] = {}
    temp_point = ""
    if temp_ts and temp_ts["areas"]:
        point = temp_ts["areas"][0]
        temp_point = point["area"]["name"]
        for i, t in enumerate(temp_ts["timeDefines"]):
            temps[t[:10]] = (
                _num(_at(point.get("tempsMin", []), i)),
                _num(_at(point.get("tempsMax", []), i)),
            )

    result = []
    for area in weather_ts["areas"]:
        codes = area.get("weatherCodes", [])
        pops = area.get("pops", [])
        days = []
        for i, t in enumerate(weather_ts["timeDefines"]):
            code = _at(codes, i)
            if not code:
                continue
            tmin, tmax = temps.get(t[:10], (None, None))
            days.append(
                {
                    "date": _fmt_date(t),
                    "icon": code_icon(code),
                    "pop": _num(_at(pops, i)),
                    "tmin": tmin,
                    "tmax": tmax,
                }
            )
        result.append({"area": area["area"]["name"], "days": days, "point": temp_point})
    return result


def fetch_forecast(code: str) -> dict:
    """{"daily": 今日〜明後日, "weekly": 週間予報} を返す。"""
    res = session.get(FORECAST_URL.format(code=code), timeout=TIMEOUT)
    res.raise_for_status()
    data = res.json()

    daily = _parse_daily(data[0])
    try:
        weekly = _parse_weekly(data[1])
    except (IndexError, KeyError, TypeError):
        weekly = []  # 週間予報が無い・形式が違う予報区でも、日別は表示する
    return {"daily": daily, "weekly": weekly}


# ---------------------------------------------------------------------- UI
# 気象庁の文言は「くもり」とひらがなで来ることが多いので、両方の表記を見る
ICONS = (
    ("晴", "☀️"),
    ("曇", "☁️"),
    ("くもり", "☁️"),
    ("雨", "☔️"),
    ("雪", "⛄️"),
    ("雷", "⚡"),
)


def weather_icons(text: str) -> str:
    """天気の文言に含まれる語から絵文字を作る。出てくる順に並べ、同じ絵文字は1回だけ。
    例: "くもり 時々 晴れ" -> "☁️☀️"、"雨 で 雷 を 伴う" -> "☔️⚡"
    """
    first: dict[str, int] = {}
    for key, icon in ICONS:
        i = text.find(key)
        if i >= 0:
            first[icon] = min(i, first.get(icon, i))
    return "".join(sorted(first, key=first.get))


def temp_row(day: dict, size: int) -> ft.Control | None:
    """最高気温(赤)・最低気温(青)。どちらも無ければ None。"""
    if day["tmin"] is None and day["tmax"] is None:
        return None
    lo = "--" if day["tmin"] is None else day["tmin"]
    hi = "--" if day["tmax"] is None else day["tmax"]
    return ft.Row(
        [
            ft.Text(
                f"最高 {hi}℃",
                size=size,
                weight=ft.FontWeight.BOLD,
                color=ft.Colors.RED_400,
            ),
            ft.Text(
                f"最低 {lo}℃",
                size=size,
                weight=ft.FontWeight.BOLD,
                color=ft.Colors.BLUE_400,
            ),
        ],
        spacing=12,
    )


def forecast_card(day: dict) -> ft.Card:
    lines: list[ft.Control] = [ft.Text(day["date"], weight=ft.FontWeight.BOLD)]
    icons = weather_icons(day["weather"])
    if icons:
        lines.append(ft.Text(icons, size=32))
    lines.append(ft.Text(day["weather"], size=14))
    if day["pop"] is not None:
        lines.append(ft.Text(f"降水確率 {day['pop']}%", size=12))
    row = temp_row(day, 13)
    if row:
        lines.append(row)
    return ft.Card(
        content=ft.Container(
            content=ft.Column(lines, spacing=4), padding=12, width=240
        ),
    )


def weekly_card(day: dict) -> ft.Card:
    lines: list[ft.Control] = [
        ft.Text(day["date"], weight=ft.FontWeight.BOLD, size=13)
    ]
    if day["icon"]:
        lines.append(ft.Text(day["icon"], size=28))
    if day["pop"] is not None:
        lines.append(ft.Text(f"降水 {day['pop']}%", size=12))
    # 週間予報は幅が狭いので、最高と最低を縦に並べる
    if day["tmax"] is not None:
        lines.append(
            ft.Text(
                f"最高 {day['tmax']}℃",
                size=12,
                weight=ft.FontWeight.BOLD,
                color=ft.Colors.RED_400,
            )
        )
    if day["tmin"] is not None:
        lines.append(
            ft.Text(
                f"最低 {day['tmin']}℃",
                size=12,
                weight=ft.FontWeight.BOLD,
                color=ft.Colors.BLUE_400,
            )
        )
    return ft.Card(
        content=ft.Container(
            content=ft.Column(lines, spacing=4), padding=12, width=120
        ),
    )


def section_title(text: str) -> ft.Text:
    return ft.Text(text, size=14, weight=ft.FontWeight.BOLD, color=ft.Colors.PRIMARY)


async def main(page: ft.Page):
    page.title = "天気予報"
    page.appbar = ft.AppBar(title=ft.Text("天気予報(気象庁)"))

    loading = ft.ProgressRing(visible=False, width=24, height=24)
    status = ft.Text("左の一覧から地域を選んでください", size=14)
    forecast_view = ft.ListView(spacing=8, expand=True)

    area_list = ft.ListView(expand=True)
    search = ft.TextField(
        hint_text="地域を検索",
        prefix_icon=ft.Icons.SEARCH,
        dense=True,
    )

    offices: tuple[tuple[str, str, str], ...] = ()
    tiles: dict[str, ft.ListTile] = {}
    selected: dict[str, str | None] = {"code": None}

    def render_forecast(result: dict, name: str):
        status.value = name
        controls = forecast_view.controls

        controls.append(section_title("今日〜明後日"))
        for area in result["daily"]:
            controls.append(ft.Text(area["area"], size=18, weight=ft.FontWeight.BOLD))
            controls.append(
                ft.Row(
                    [forecast_card(d) for d in area["days"]],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                )
            )
            if area["point"]:
                controls.append(ft.Text(f"気温は {area['point']} の値", size=11))

        if result["weekly"]:
            controls.append(ft.Divider())
            controls.append(section_title("週間予報"))
            for area in result["weekly"]:
                controls.append(
                    ft.Text(area["area"], size=18, weight=ft.FontWeight.BOLD)
                )
                controls.append(
                    ft.Row(
                        [weekly_card(d) for d in area["days"]],
                        wrap=True,
                        spacing=8,
                        run_spacing=8,
                    )
                )
                if area["point"]:
                    controls.append(ft.Text(f"気温は {area['point']} の値", size=11))

    async def show_forecast(code: str, name: str):
        selected["code"] = code
        for c, tile in tiles.items():
            tile.selected = c == code
        forecast_view.controls.clear()
        status.value = f"{name} を取得中…"
        loading.visible = True
        page.update()

        try:
            result = await asyncio.to_thread(fetch_forecast, code)
            # 連打で別の地域に切り替わっていたら古い結果は捨てる
            if selected["code"] != code:
                return
            render_forecast(result, name)
        except Exception as err:
            if selected["code"] == code:
                status.value = f"取得エラー: {err}"
                forecast_view.controls.append(
                    ft.TextButton(
                        "再試行",
                        icon=ft.Icons.REFRESH,
                        on_click=lambda e: page.run_task(show_forecast, code, name),
                    )
                )
        finally:
            if selected["code"] == code:
                loading.visible = False
            page.update()

    def make_tile(code: str, name: str) -> ft.ListTile:
        async def on_click(e):
            await show_forecast(code, name)

        tile = ft.ListTile(
            title=ft.Text(name),
            selected=selected["code"] == code,
            on_click=on_click,
        )
        tiles[code] = tile
        return tile

    def render_list(keyword: str = ""):
        keyword = keyword.strip()
        tiles.clear()
        controls: list[ft.Control] = []
        current_group = None
        for code, name, group in offices:
            if keyword not in name and keyword not in group:
                continue
            if group != current_group:  # 地方が変わったら見出しを入れる
                current_group = group
                controls.append(
                    ft.Container(
                        content=ft.Text(
                            group,
                            size=12,
                            weight=ft.FontWeight.BOLD,
                            color=ft.Colors.PRIMARY,
                        ),
                        padding=ft.Padding(left=16, top=12, right=8, bottom=2),
                    )
                )
            controls.append(make_tile(code, name))
        area_list.controls = controls
        page.update()

    def on_search(e):
        render_list(search.value or "")

    search.on_change = on_search

    page.add(
        ft.Row(
            [
                ft.Container(
                    content=ft.Column([search, area_list], expand=True),
                    width=260,
                ),
                ft.VerticalDivider(width=1),
                ft.Container(
                    content=ft.Column(
                        [ft.Row([status, loading]), forecast_view], expand=True
                    ),
                    expand=True,
                    padding=10,
                ),
            ],
            expand=True,
        )
    )

    # 地域一覧は画面表示後に非同期で取得
    loading.visible = True
    page.update()
    try:
        offices = await asyncio.to_thread(fetch_offices)
        render_list()
    except Exception as err:
        status.value = f"地域一覧エラー: {err}"
    finally:
        loading.visible = False
        page.update()


if __name__ == "__main__":
    # Flet 0.70 未満なら ft.app(target=main) に置き換えてください
    ft.run(main)