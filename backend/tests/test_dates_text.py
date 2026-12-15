from datetime import date

import pytest

from sidedoor.pipeline import dates
from sidedoor.pipeline.text import career_sentences, core_name, name_key, parse_money, strip_html

REF = dates.now_ist  # frozen at 2026-12-14 12:00 IST by conftest


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-12-20T23:53:13+05:30", "2026-12-20T23:53+05:30"),          # Unstop
        ("2027-01-15T18:30Z", "2027-01-16T00:00+05:30"),                    # UTC to IST
        ("Starts 16/12/26", "2026-12-16T00:00+05:30"),                      # Devfolio card, DD/MM/YY
        ("15 December 2026, 11:59 PM IST", "2026-12-15T23:59+05:30"),       # college page
        ("31st Dec 2026", "2026-12-31T00:00+05:30"),                        # ordinal
        ("2027-01-30", "2027-01-30T00:00+05:30"),                           # Reskilll
    ],
)
def test_parse_datetime_formats(text, expected):
    assert dates.iso_datetime(dates.parse_datetime(text)) == expected


def test_year_rolls_forward_for_upcoming_dates_without_year():
    # On 14 Dec 2026, "Jan 10" means January 2027.
    assert dates.parse_datetime("Jan 10").date() == date(2027, 1, 10)


@pytest.mark.parametrize(
    ("text", "start", "end"),
    [
        ("Jan 22 - 24, 2027", date(2027, 1, 22), date(2027, 1, 24)),        # Devfolio page
        ("Oct 27 - Dec 22, 2026", date(2026, 10, 27), date(2026, 12, 22)),  # Devpost
        ("Nov 11, 2026 - Jan 11, 2027", date(2026, 11, 11), date(2027, 1, 11)),
        ("Dec 28 - Jan 3, 2027", date(2026, 12, 28), date(2027, 1, 3)),     # crosses the year
    ],
)
def test_parse_range(text, start, end):
    assert dates.parse_range(text) == (start, end)


def test_mlh_range_uses_season_year():
    assert dates.parse_range("Jan 08 - 10", default_year=2027) == (date(2027, 1, 8), date(2027, 1, 10))


def test_countdown_and_days_until():
    dl = dates.parse_countdown("16d:11h:35m")
    assert dates.days_until(dl) == 16
    assert dates.parse_countdown("no countdown here") is None


def test_garbage_is_none_not_a_guess():
    assert dates.parse_datetime("coming soon") is None
    assert dates.parse_datetime("") is None
    assert dates.parse_range("TBA") == (None, None)


def test_strip_html_and_career_sentences():
    html = "<p>Win <strong>&#8377;50,000</strong>.</p><p>Top 3 teams get PPIs at Acme.</p><p>Food provided.</p>"
    text = strip_html(html)
    assert "₹50,000" in text
    assert career_sentences(text) == ["Top 3 teams get PPIs at Acme."]


@pytest.mark.parametrize(
    ("text", "inr"),
    [
        ("an extraordinary ₹12,00,000+ prize pool", 1_200_000),
        ("Prizes: $120,000", 120_000 * 85),
        ("₹4,500 Prize Pool", 4_500),
        ("Rs 2 lakh in prizes", 200_000),
        ("no money", None),
    ],
)
def test_parse_money(text, inr):
    assert parse_money(text, 85.0)[0] == inr


def test_name_keys_for_dedupe():
    assert name_key("Techacks 5.0") == "techacks-5-0".replace("-", " ")
    assert core_name("HackTU 8.0") == "hacktu"
