"""EDGAR-Parser: Quartalsfilter (~90 Tage) und Q4-Berechnung an einem kleinen JSON-Ausschnitt."""
import pytest

from app.sources import edgar


def e(start, end, val, form="10-Q", filed="2025-01-01"):
    return {"start": start, "end": end, "val": val, "form": form, "filed": filed}


# Geschäftsjahr 01.10.2023 – 28.09.2024 (wie bei Apple), Q1–Q3 gemeldet, Q4 nur über das GJ.
REVENUE = [
    e("2023-10-01", "2023-12-30", 100, filed="2024-02-01"),           # Q1 (91 Tage)
    e("2023-12-31", "2024-03-30", 80, filed="2024-05-01"),            # Q2
    e("2023-10-01", "2024-03-30", 180, filed="2024-05-01"),           # 6 Monate kumuliert -> ignorieren
    e("2024-03-31", "2024-06-29", 90, filed="2024-08-01"),            # Q3
    e("2023-10-01", "2024-06-29", 270, filed="2024-08-01"),           # 9 Monate kumuliert -> ignorieren
    e("2023-10-01", "2024-09-28", 400, form="10-K", filed="2024-11-01"),  # GJ (364 Tage)
    e("2024-09-29", "2024-12-28", 130, filed="2025-02-01"),           # Q1 GJ2025
    e("2024-09-29", "2024-12-28", 131, filed="2025-03-01", form="10-Q/A"),  # Korrektur: spätere gewinnt
]

COST = [
    e("2023-10-01", "2023-12-30", 60), e("2023-12-31", "2024-03-30", 50),
    e("2024-03-31", "2024-06-29", 54), e("2023-10-01", "2024-09-28", 250, form="10-K"),
    e("2024-09-29", "2024-12-28", 70),
]


def facts(revenue_tag="RevenueFromContractWithCustomerExcludingAssessedTax", extra=None):
    g = {revenue_tag: {"units": {"USD": REVENUE}},
         "CostOfRevenue": {"units": {"USD": COST}},
         "NetIncomeLoss": {"units": {"USD": [
             e("2023-10-01", "2023-12-30", 10), e("2023-12-31", "2024-03-30", 8),
             e("2024-03-31", "2024-06-29", 9), e("2023-10-01", "2024-09-28", 40, form="10-K"),
             e("2024-09-29", "2024-12-28", 13)]}},
         "EarningsPerShareDiluted": {"units": {"USD/shares": [
             e("2023-10-01", "2023-12-30", 1.0), e("2023-12-31", "2024-03-30", 0.8),
             e("2024-03-31", "2024-06-29", 0.9), e("2023-10-01", "2024-09-28", 4.0, form="10-K")]}}}
    if extra:
        g.update(extra)
    return {"facts": {"us-gaap": g}}


def test_quarter_filter_keeps_only_90_day_periods():
    q = edgar.quarterly_values(REVENUE)
    # 6- und 9-Monats-Werte sowie das GJ selbst sind keine Quartale
    assert "2024-03-30" in q and q["2024-03-30"]["value"] == 80
    assert all(80 <= edgar._days(v["start"], v["end"]) <= 100 for v in q.values())
    assert len(q) == 5  # Q1, Q2, Q3, berechnetes Q4, Q1 GJ2025


def test_q4_is_fiscal_year_minus_q1_to_q3():
    q = edgar.quarterly_values(REVENUE)
    q4 = q["2024-09-28"]
    # Q4 = 400 − (100 + 80 + 90) = 130, als berechnet markiert, Start = Tag nach Q3
    assert q4["value"] == 130
    assert q4["computed"] is True
    assert q4["start"] == "2024-06-30"
    assert q["2023-12-30"]["computed"] is False


def test_later_filing_wins():
    assert edgar.quarterly_values(REVENUE)["2024-12-28"]["value"] == 131


def test_parse_company_facts_margins_and_flags():
    rows = edgar.parse_company_facts(facts())
    by_end = {r["period_end"]: r for r in rows}
    q4 = by_end["2024-09-28"]
    assert q4["revenue"] == 130 and q4["net_income"] == 40 - 27  # 13
    assert q4["eps_diluted"] == pytest.approx(4.0 - 2.7)          # 1,3
    assert "Umsatz" in q4["computed"] and "EPS" in q4["computed"]
    # GrossProfit fehlt -> Bruttomarge = (Umsatz − CostOfRevenue) / Umsatz
    q1 = by_end["2023-12-30"]
    assert q1["gross_margin"] == pytest.approx((100 - 60) / 100)
    assert any(c.startswith("Bruttomarge") for c in q1["computed"])
    assert q1["net_margin"] == pytest.approx(0.10)
    # Q4-Kosten = 250 − (60+50+54) = 86 -> Bruttomarge (130 − 86) / 130
    assert q4["gross_margin"] == pytest.approx((130 - 86) / 130)
    assert q1["label"] == "Q1 GJ2024" and q4["label"] == "Q4 GJ2024"
    assert by_end["2024-12-28"]["label"] == "Q1 GJ2025"
    # neueste zuerst
    assert rows[0]["period_end"] == "2024-12-28"


def test_revenue_tag_fallback_order():
    rows = edgar.parse_company_facts(facts(revenue_tag="SalesRevenueNet"))
    assert rows[0]["revenue"] == 131 and rows[0]["revenue_tag"] == "SalesRevenueNet"
    # Erster Tag hat Vorrang, wenn beide vorhanden sind
    extra = {"Revenues": {"units": {"USD": [e("2024-09-29", "2024-12-28", 999)]}}}
    rows2 = edgar.parse_company_facts(facts(extra=extra))
    assert rows2[0]["revenue"] == 131


def test_gross_profit_preferred_when_present():
    extra = {"GrossProfit": {"units": {"USD": [e("2024-09-29", "2024-12-28", 65.5)]}}}
    rows = edgar.parse_company_facts(facts(extra=extra))
    assert rows[0]["gross_margin"] == pytest.approx(65.5 / 131)
    assert not any(c.startswith("Bruttomarge") for c in rows[0]["computed"])


def test_filing_urls():
    sub = {"filings": {"recent": {
        "form": ["8-K", "10-Q", "4", "10-K"],
        "accessionNumber": ["0000320193-25-000001", "0000320193-25-000002", "x", "0000320193-24-000123"],
        "filingDate": ["2025-03-01", "2025-02-01", "2025-01-15", "2024-11-01"],
        "reportDate": ["2025-03-01", "2024-12-28", "", "2024-09-28"],
        "primaryDocument": ["a8k.htm", "q.htm", "f4.xml", "k.htm"],
        "primaryDocDescription": ["8-K", "10-Q", "4", "10-K"]}}}
    rows = edgar.parse_filings(sub, 320193)
    assert [r["form"] for r in rows] == ["8-K", "10-Q", "10-K"]
    assert rows[2]["url"] == "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/k.htm"
