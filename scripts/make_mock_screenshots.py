"""Generate mock payout screenshots plus a ground-truth JSON for each.

The screens are generic phone-style layouts (platform name as text, no logos).
Each one plants a known issue so later days can check the Evidence agent's
accuracy and the Auditor's findings against the ground truth.

Run: uv run python scripts/make_mock_screenshots.py
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parent.parent / "data" / "mock_screens"
FONT = "/System/Library/Fonts/HelveticaNeue.ttc"  # has the ₹ glyph (Arial Unicode doesn't)
W, H = 720, 1440
BG, TEXT, MUTED, LINE, RED = "#F4F4F6", "#1C1C1E", "#6E6E73", "#DADADF", "#C62828"


@dataclass
class Row:
    label: str
    value: str
    muted: bool = False
    bold: bool = False
    red: bool = False


@dataclass
class Screen:
    name: str
    platform: str
    accent: str
    title: str
    subtitle: str
    sections: list[tuple[str, list[Row]]]
    total_label: str
    total_value: str
    truth: dict
    planted_issue: str
    footer: list[str] = field(default_factory=list)


def font(size, bold=False):
    return ImageFont.truetype(FONT, size, index=1 if bold else 0)


def draw_text(d, xy, text, size, fill=TEXT, bold=False, anchor="la"):
    d.text(xy, text, font=font(size, bold), fill=fill, anchor=anchor)


def render(screen: Screen) -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    # status bar + header
    d.rectangle([0, 0, W, 190], fill=screen.accent)
    draw_text(d, (32, 18), "9:41", 22, fill="white")
    draw_text(d, (W - 32, 18), "4G  82%", 22, fill="white", anchor="ra")
    draw_text(d, (32, 70), screen.platform.upper() + "  PARTNER", 26, fill="white", bold=True)
    draw_text(d, (32, 112), screen.title, 38, fill="white", bold=True)
    draw_text(d, (32, 158), screen.subtitle, 22, fill="white")

    y = 220
    for heading, rows in screen.sections:
        card_h = 70 + 58 * len(rows)
        d.rounded_rectangle([24, y, W - 24, y + card_h], radius=18, fill="white")
        draw_text(d, (48, y + 22), heading, 24, fill=MUTED, bold=True)
        ry = y + 70
        for r in rows:
            color = RED if r.red else (MUTED if r.muted else TEXT)
            draw_text(d, (48, ry), r.label, 26, fill=color, bold=r.bold)
            draw_text(d, (W - 48, ry), r.value, 26, fill=color, bold=r.bold, anchor="ra")
            ry += 58
        y += card_h + 24

    if screen.total_label:  # a rate card has no total
        d.rounded_rectangle([24, y, W - 24, y + 110], radius=18, fill=screen.accent)
        draw_text(d, (48, y + 38), screen.total_label, 30, fill="white", bold=True)
        draw_text(d, (W - 48, y + 34), screen.total_value, 40, fill="white", bold=True, anchor="ra")
        y += 140
    for line in screen.footer:
        draw_text(d, (32, y), line, 20, fill=MUTED)
        y += 32
    return img


SCREENS = [
    Screen(
        name="swiggy_weekly_missing_bonus",
        platform="Swiggy",
        accent="#E8710A",
        title="Weekly Payout",
        subtitle="14 Sep – 20 Sep 2026  ·  Settled 22 Sep",
        sections=[
            ("EARNINGS", [
                Row("Orders completed", "41"),
                Row("Order pay", "₹4,120.00"),
                Row("Weekend bonus (40 orders)", "₹0.00"),
            ]),
            ("DEDUCTIONS", [Row("Partner ID fee", "- ₹10.00")]),
            ("WEEKLY TARGET", [Row("Weekend milestone: 41 / 40 orders", "Achieved", muted=True),
                               Row("Promised reward", "₹600.00", muted=True)]),
        ],
        total_label="Net payout",
        total_value="₹4,110.00",
        planted_issue="Incentive target met (41/40) but the ₹600 bonus was paid as ₹0.",
        truth=dict(
            platform="swiggy", period_start="2026-09-14", period_end="2026-09-20",
            order_count=41, order_earnings="4120.00",
            deductions=[dict(type="platform_fee", amount="10.00", reason="Partner ID fee")],
            incentives=[dict(name="Weekend bonus (40 orders)", target_orders=40, completed_orders=41,
                             promised_amount="600.00", paid_amount="0.00")],
            reported_net="4110.00",
        ),
    ),
    Screen(
        name="zomato_weekly_unexplained_deduction",
        platform="Zomato",
        accent="#CB202D",
        title="Weekly Earnings",
        subtitle="07 Sep – 13 Sep 2026  ·  Paid 15 Sep",
        sections=[
            ("EARNINGS", [
                Row("Orders", "52"),
                Row("Trip earnings", "₹5,380.00"),
                Row("Rain surge", "₹240.00"),
            ]),
            ("DEDUCTIONS", [
                Row("Cash collected (COD)", "- ₹1,150.00"),
                Row("Adjustment", "- ₹150.00"),
            ]),
        ],
        total_label="Total paid",
        total_value="₹4,320.00",
        planted_issue="₹150 'Adjustment' deduction with no reason (Karnataka Act requires deductions be explained).",
        truth=dict(
            platform="zomato", period_start="2026-09-07", period_end="2026-09-13",
            order_count=52, order_earnings="5620.00",
            deductions=[dict(type="cash_collected", amount="1150.00", reason="Cash collected (COD)"),
                        dict(type="other", amount="150.00", reason=None)],
            incentives=[], reported_net="4320.00",
        ),
    ),
    Screen(
        name="blinkit_weekly_rate_cut",
        platform="Blinkit",
        accent="#1E8E3E",
        title="Weekly Payout",
        subtitle="14 Sep – 20 Sep 2026  ·  Settled 21 Sep",
        sections=[
            ("EARNINGS", [
                Row("Orders delivered", "96"),
                Row("Per-order pay (₹15 × 96)", "₹1,440.00"),
                Row("Distance pay", "₹312.00"),
                Row("Peak-hour incentive", "₹0.00", muted=True),
            ]),
            ("DEDUCTIONS", [Row("None", "₹0.00", muted=True)]),
        ],
        total_label="Net payout",
        total_value="₹1,752.00",
        footer=["Rate card updated 01 Sep: minimum per order ₹15 (was ₹25)."],
        planted_issue="Paid correctly per the new rules, but the rate was cut ₹25→₹15 (rule_change → Collective, not an appeal).",
        truth=dict(
            platform="blinkit", period_start="2026-09-14", period_end="2026-09-20",
            order_count=96, order_earnings="1752.00",
            deductions=[], incentives=[], reported_net="1752.00",
        ),
    ),
    Screen(
        name="zepto_weekly_clean",
        platform="Zepto",
        accent="#5B2A86",
        title="Weekly Payout",
        subtitle="14 Sep – 20 Sep 2026  ·  Settled 22 Sep",
        sections=[
            ("EARNINGS", [
                Row("Orders", "64"),
                Row("Order earnings", "₹2,944.00"),
                Row("Tips", "₹120.00"),
                Row("Streak bonus (60 orders)", "₹400.00"),
            ]),
            ("DEDUCTIONS", [Row("Bag & T-shirt EMI", "- ₹50.00")]),
            ("WEEKLY TARGET", [Row("Streak: 64 / 60 orders", "Paid", muted=True)]),
        ],
        total_label="Net payout",
        total_value="₹3,414.00",
        planted_issue="None — control case. Everything adds up.",
        truth=dict(
            platform="zepto", period_start="2026-09-14", period_end="2026-09-20",
            order_count=64, order_earnings="3064.00",
            deductions=[dict(type="other", amount="50.00", reason="Bag & T-shirt EMI")],
            incentives=[dict(name="Streak bonus (60 orders)", target_orders=60, completed_orders=64,
                             promised_amount="400.00", paid_amount="400.00")],
            reported_net="3414.00",
        ),
    ),
    Screen(
        name="instamart_weekly_net_mismatch",
        platform="Instamart",
        accent="#D9480F",
        title="Weekly Payout",
        subtitle="07 Sep – 13 Sep 2026  ·  Settled 15 Sep",
        sections=[
            ("EARNINGS", [
                Row("Orders", "70"),
                Row("Order pay", "₹2,450.00"),
                Row("Long-distance pay", "₹180.00"),
            ]),
            ("DEDUCTIONS", [Row("Platform fee", "- ₹20.00")]),
        ],
        total_label="Net payout",
        total_value="₹2,530.00",
        planted_issue="Line items add to ₹2,610 but net paid is ₹2,530 — ₹80 missing.",
        truth=dict(
            platform="instamart", period_start="2026-09-07", period_end="2026-09-13",
            order_count=70, order_earnings="2630.00",
            deductions=[dict(type="platform_fee", amount="20.00", reason="Platform fee")],
            incentives=[], reported_net="2530.00",
        ),
    ),
]

ORDER_SCREENS = [
    Screen(
        name="swiggy_order_wait_unpaid",
        platform="Swiggy",
        accent="#E8710A",
        title="Order #SWG-88214",
        subtitle="19 Sep 2026, 1:42 PM  ·  Delivered",
        sections=[
            ("TRIP", [
                Row("Pickup distance", "1.8 km"),
                Row("Drop distance", "4.6 km"),
                Row("Wait at restaurant", "27 min"),
            ]),
            ("EARNINGS", [
                Row("Base pay", "₹25.00"),
                Row("Distance pay", "₹32.00"),
                Row("Waiting time pay", "₹0.00"),
                Row("Tip", "₹0.00", muted=True),
            ]),
        ],
        total_label="Order earnings",
        total_value="₹57.00",
        planted_issue="27-minute restaurant wait but ₹0 waiting-time pay.",
        truth=dict(
            order_id="SWG-88214", platform="swiggy", completed_at="2026-09-19T13:42:00",
            pickup_distance_km="1.8", drop_distance_km="4.6", wait_minutes=27,
            base_pay="25.00", distance_pay="32.00", wait_pay="0.00", surge_pay="0.00", tip="0.00",
        ),
    ),
    Screen(
        name="zomato_order_long_distance",
        platform="Zomato",
        accent="#CB202D",
        title="Order #ZMT-50317",
        subtitle="18 Sep 2026, 10:15 PM  ·  Delivered",
        sections=[
            ("TRIP", [
                Row("Pickup distance", "0.6 km"),
                Row("Drop distance", "9.2 km"),
                Row("Wait at restaurant", "6 min"),
            ]),
            ("EARNINGS", [
                Row("Base pay", "₹20.00"),
                Row("Distance pay", "₹46.00"),
                Row("Late-night surge", "₹15.00"),
                Row("Tip", "₹20.00"),
            ]),
        ],
        total_label="Order earnings",
        total_value="₹101.00",
        planted_issue="9.2 km drop with no long-distance return pay (depends on rate card — Auditor decides on Day 4).",
        truth=dict(
            order_id="ZMT-50317", platform="zomato", completed_at="2026-09-18T22:15:00",
            pickup_distance_km="0.6", drop_distance_km="9.2", wait_minutes=6,
            base_pay="20.00", distance_pay="46.00", wait_pay="0.00", surge_pay="15.00", tip="20.00",
        ),
    ),
]

# Day 10: the app's own rate card. Its rules differ from the illustrative Swiggy card in
# data/rate_cards.json (5 free waiting minutes, not 10; ₹1.50/min, not ₹1), so a test can see
# that the worker's card, not the built-in one, is what the order gets checked against.
RATE_CARD_SCREENS = [
    Screen(
        name="swiggy_rate_card",
        platform="Swiggy",
        accent="#E8710A",
        title="Rate Card",
        subtitle="Bengaluru  ·  Effective from 01 Sep 2026",
        sections=[
            ("PER ORDER", [Row("Minimum pay per order", "₹25.00")]),
            ("DISTANCE", [Row("Pickup + drop distance", "₹5.00 / km")]),
            ("WAITING AT RESTAURANT", [Row("First 5 minutes", "Free"),
                                       Row("After 5 minutes", "₹1.50 / min")]),
        ],
        total_label="",
        total_value="",
        footer=["Rates apply to orders delivered in Bengaluru."],
        planted_issue="None: a rate card, not a payout. With it, swiggy_order_wait_unpaid is owed "
                      "₹33 (22 min × ₹1.50) instead of ₹17 under the illustrative card.",
        truth=dict(
            platform="swiggy", effective_from="2026-09-01", min_per_order="25.00", per_km="5.00",
            paid_km="pickup_and_drop", free_wait_minutes=5, wait_pay_per_minute="1.50",
        ),
    ),
]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = []
    for kind, screens in (("payout_statement", SCREENS), ("order", ORDER_SCREENS), ("rate_card", RATE_CARD_SCREENS)):
        for s in screens:
            render(s).save(OUT / f"{s.name}.png")
            (OUT / f"{s.name}.json").write_text(json.dumps(s.truth, indent=2, ensure_ascii=False))
            manifest.append(dict(name=s.name, kind=kind, planted_issue=s.planted_issue))

    # A degraded copy for Day 3's bad-image handling.
    blurry = render(SCREENS[0]).resize((240, 480)).filter(ImageFilter.GaussianBlur(2)).resize((W, H))
    blurry.save(OUT / "swiggy_weekly_blurry.png")
    manifest.append(dict(name="swiggy_weekly_blurry", kind="unreadable",
                         planted_issue="Too blurry to read reliably — agent should ask for a clearer photo."))

    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    print(f"Wrote {len(manifest)} screens to {OUT}")


if __name__ == "__main__":
    main()
