import flet as ft
import requests

AREA_URL = "http://www.jma.go.jp/bosai/common/const/area.json"
FORECAST_URL = "https://www.jma.go.jp/bosai/forecast/data/forecast/{code}.json"


def fetch_offices() -> list[tuple[str, str]]:
    res = requests.get(AREA_URL, timeout=10)
    res.raise_for_status()
    offices = res.json()["offices"]
    return [(code, info["name"]) for code, info in offices.items()]


def fetch_forecast(code: str) -> list[dict]:
    res = requests.get(FORECAST_URL.format(code=code), timeout=10)
    res.raise_for_status()
    data = res.json()
    time_series = data[0]["timeSeries"][0]
    times = time_series["timeDefines"]
    area_name = time_series["areas"][0]["area"]["name"]
    weathers = time_series["areas"][0]["weathers"]
    return [
        {"area": area_name, "time": t[:10], "weather": w}
        for t, w in zip(times, weathers)
    ]


def main(page: ft.Page):
    page.title = "天気予報"

    forecast_view = ft.ResponsiveRow()

    def on_select_area(e, code: str):
        forecast_view.controls.clear()
        try:
            items = fetch_forecast(code)
            for item in items:
                card = ft.Card(
                    content=ft.Container(
                        content=ft.Column(
                            [
                                ft.Text(item["area"], size=12),
                                ft.Text(item["time"], weight=ft.FontWeight.BOLD),
                                ft.Text(item["weather"], size=14),
                            ]
                        ),
                        padding=12,
                    ),
                    col={"sm": 12, "md": 6, "lg": 4},
                )
                forecast_view.controls.append(card)
        except Exception as err:
            forecast_view.controls.append(ft.Text(f"取得エラー: {err}"))
        page.update()

    area_list = ft.ListView(width=240, expand=False)
    try:
        for code, name in fetch_offices():
            area_list.controls.append(
                ft.ListTile(
                    title=ft.Text(name),
                    subtitle=ft.Text(code),
                    on_click=lambda e, c=code: on_select_area(e, c),
                )
            )
    except Exception as err:
        area_list.controls.append(ft.Text(f"地域一覧エラー: {err}"))

    page.add(
        ft.Row(
            [
                area_list,
                ft.VerticalDivider(width=1),
                ft.Container(content=forecast_view, expand=True, padding=10),
            ],
            expand=True,
        )
    )


if __name__ == "__main__":
    ft.run(main)