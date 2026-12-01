"""Tests for the real area crime rates (T62)."""

from shrink.shared.area_crime import (
    AREA_CRIME_FILE,
    CITY_STATES,
    annual_figures,
    city_crime,
    find_agency,
    load_area_crime,
)
from shrink.shared.places import CITY_COORDINATES


def _months(value, year=2025):
    return {f"{m:02d}-{year}": value for m in range(1, 13)}


def _response(city_monthly=200.0, us_monthly=100.0, drop_month=None):
    city = _months(city_monthly)
    if drop_month:
        del city[drop_month]
    return {
        "offenses": {
            "rates": {
                "Reno Police Department Offenses": city,
                "United States Offenses": _months(us_monthly),
            },
            "actuals": {"Reno Police Department Offenses": _months(500)},
        },
        "populations": {"population": {"Reno Police Department": _months(250000)}},
        "tooltips": {"Percent of Population Coverage": {"United States": _months(96.0)}},
    }


def test_the_city_police_department_is_picked_not_a_look_alike():
    agencies = [
        {"agency_name": "Dallas County Sheriff's Office", "agency_type_name": "County"},
        {"agency_name": "Dallas Police Department", "agency_type_name": "City", "ori": "TXDPD"},
    ]
    assert find_agency(agencies, "Dallas")["ori"] == "TXDPD"
    grove = [{"agency_name": "Columbus Grove Police Department", "agency_type_name": "City"}]
    assert find_agency(grove, "Columbus") is None


def test_twelve_monthly_rates_add_up_to_the_yearly_rate():
    figures = annual_figures(_response(), "Reno Police Department", 2025)
    assert figures["rate"] == 2400.0 and figures["us_rate"] == 1200.0
    assert figures["ratio_to_us"] == 2.0
    assert figures["offenses"] == 6000 and figures["population"] == 250000
    assert figures["us_coverage_pct"] == 96.0


def test_a_year_with_a_missing_month_is_not_used():
    response = _response(drop_month="07-2025")
    assert annual_figures(response, "Reno Police Department", 2025) is None


def test_a_missing_file_or_city_gives_nothing_not_a_guess(tmp_path):
    assert load_area_crime(tmp_path / "none.json") == {}
    assert city_crime({}, "Reno") is None
    assert city_crime(load_area_crime(), "Atlantis") is None
    assert city_crime(load_area_crime(), None) is None


def test_the_saved_file_covers_every_city_with_its_source():
    """The saved figures are real FBI figures for one full year, for every generator city."""
    assert AREA_CRIME_FILE.is_file()
    data = load_area_crime()
    assert "FBI" in data["source"] and data["year"] >= 2023
    assert data["us_rate"] > 0 and 0 < data["us_coverage_pct"] <= 100
    assert set(CITY_STATES) == set(CITY_COORDINATES)
    assert set(data["cities"]) == set(CITY_COORDINATES)
    for city, figures in data["cities"].items():
        assert figures["state"] == CITY_STATES[city]
        assert figures["agency"] == f"{city} Police Department"
        assert figures["rate"] > 0 and figures["offenses"] > 0 and figures["population"] > 0
        assert abs(figures["ratio_to_us"] - figures["rate"] / data["us_rate"]) < 0.01
        # The yearly rate agrees with the year's offenses and population.
        worked_out = figures["offenses"] / figures["population"] * 100_000
        assert abs(worked_out - figures["rate"]) / figures["rate"] < 0.02


def test_the_key_is_never_saved():
    assert "key" not in AREA_CRIME_FILE.read_text(encoding="utf-8").lower()
