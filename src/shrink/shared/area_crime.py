"""Real area crime rates for the generator's cities, for the map and the model experiment (T62).

Each warehouse sits in a real US city. The FBI publishes how many property crimes (burglary,
theft, vehicle theft) each city's police department records, through its free Crime Data
Explorer API. This module fetches, once, each city's property-crime rate per 100,000 people for
the latest full year, plus the US rate for the same year, and saves them in `area_crime.json`
next to this file. The dashboard and the pipeline only read that file; they never call the API.

Run it with `python -m shrink.shared.area_crime`. It needs a free api.data.gov key in `.env` as
`FBI_API_KEY`. The key is sent in a request header, so it never appears in a web address, an
error message or the saved file.

How the yearly rate is worked out: the API gives one rate per month, each meaning "offenses
that month per 100,000 people". Adding up the twelve months gives the rate for the year. A year
counts only when all twelve months are present, so a city that reported for half a year is left
out instead of looking half as risky.
"""

import argparse
import json
import os
import urllib.request
from datetime import date
from pathlib import Path

from shrink.shared.places import CITY_COORDINATES

AREA_CRIME_FILE = Path(__file__).with_name("area_crime.json")
API_BASE = "https://api.usa.gov/crime/fbi/cde"
SOURCE = "FBI Crime Data Explorer, Uniform Crime Reporting Program (api.usa.gov/crime/fbi/cde)"
MEASURE = "Property crimes per 100,000 people"
US = "United States"
YEARS_TO_TRY = 3  # from last year backwards, until one has all twelve months for the US

# The state each generator city is in, so the right police department is found. (There is a
# Columbus in Georgia too; we want the one in Ohio.)
CITY_STATES = {
    "Memphis": "TN",
    "Indianapolis": "IN",
    "Reno": "NV",
    "Allentown": "PA",
    "Dallas": "TX",
    "Atlanta": "GA",
    "Columbus": "OH",
    "Phoenix": "AZ",
}


def load_area_crime(path: Path = AREA_CRIME_FILE) -> dict:
    """The saved figures (see `build` for the shape), or {} if the file has not been built."""
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def city_crime(data: dict, city: str | None) -> dict | None:
    """One city's saved figures, or None when there are none. A missing city gets nothing,
    never a guess (SC-28)."""
    return (data.get("cities") or {}).get(city) if city else None


def find_agency(agencies: list[dict], city: str) -> dict | None:
    """The city's own police department from a state's agency list. Matching the exact name
    skips look-alikes such as "Dallas County Sheriff's Office" or "Columbus Grove Police
    Department"."""
    wanted = f"{city} police department".lower()
    for agency in agencies:
        if agency["agency_name"].lower() == wanted and agency["agency_type_name"] == "City":
            return agency
    return None


def _months(year: int) -> list[str]:
    return [f"{month:02d}-{year}" for month in range(1, 13)]


def _full_year(series: dict | None, year: int) -> list[float] | None:
    """The twelve monthly values for `year`, or None if any month is missing."""
    if not series:
        return None
    values = [series.get(month) for month in _months(year)]
    return None if any(value is None for value in values) else values


def annual_figures(response: dict, agency_name: str, year: int) -> dict | None:
    """Turn one property-crime response into yearly figures for the agency and the US, or None
    if either is missing a month."""
    rates = response.get("offenses", {}).get("rates", {})
    city_rates = _full_year(rates.get(f"{agency_name} Offenses"), year)
    us_rates = _full_year(rates.get(f"{US} Offenses"), year)
    if city_rates is None or us_rates is None:
        return None
    actuals = _full_year(
        response.get("offenses", {}).get("actuals", {}).get(f"{agency_name} Offenses"), year
    )
    population = response.get("populations", {}).get("population", {}).get(agency_name) or {}
    coverage = _full_year(
        response.get("tooltips", {}).get("Percent of Population Coverage", {}).get(US), year
    )
    city_rate = round(sum(city_rates), 1)
    us_rate = round(sum(us_rates), 1)
    return {
        "rate": city_rate,
        "us_rate": us_rate,
        "ratio_to_us": round(city_rate / us_rate, 2),
        "offenses": int(sum(actuals)) if actuals else None,
        "population": population.get(f"12-{year}"),
        "us_coverage_pct": round(sum(coverage) / 12, 1) if coverage else None,
    }


def _get(path: str, key: str) -> dict:
    request = urllib.request.Request(
        f"{API_BASE}/{path}",
        headers={"X-Api-Key": key, "User-Agent": "shrink-poc-area-crime"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def _fetch_year(agencies: dict[str, dict], year: int, key: str) -> dict[str, dict]:
    """Yearly figures for every city that has all twelve months in `year`."""
    found = {}
    for city, agency in agencies.items():
        response = _get(
            f"summarized/agency/{agency['ori']}/property-crime?from=01-{year}&to=12-{year}", key
        )
        figures = annual_figures(response, agency["agency_name"], year)
        if figures is None:
            print(f"{city}: no full year of figures for {year}, left out")
            continue
        found[city] = {
            "state": CITY_STATES[city],
            "agency": agency["agency_name"],
            "ori": agency["ori"],
            **figures,
        }
        print(f"{city}: {figures['rate']:,} per 100k ({figures['ratio_to_us']}x the US)")
    return found


def build(key: str, year: int | None = None) -> dict:
    """Fetch the figures for every generator city. Without `year`, the latest year with all
    twelve months of US figures is used."""
    agencies = {}
    for city in CITY_COORDINATES:
        state_list = _get(f"agency/byStateAbbr/{CITY_STATES[city]}", key)
        agency = find_agency([a for group in state_list.values() for a in group], city)
        if agency is None:
            print(f"{city}: no city police department found, left out")
        else:
            agencies[city] = agency

    years = [year] if year else [date.today().year - n for n in range(1, YEARS_TO_TRY + 1)]
    for candidate in years:
        cities = _fetch_year(agencies, candidate, key)
        if cities:
            first = next(iter(cities.values()))
            return {
                "source": SOURCE,
                "measure": MEASURE,
                "year": candidate,
                "us_rate": first["us_rate"],
                "us_coverage_pct": first["us_coverage_pct"],
                "fetched": date.today().isoformat(),
                "cities": {
                    city: {
                        k: v for k, v in figures.items() if k not in ("us_rate", "us_coverage_pct")
                    }
                    for city, figures in cities.items()
                },
            }
        print(f"No city has a full year for {candidate}; trying the year before.")
    raise RuntimeError("No full year of FBI figures found for any city.")


def main(argv: list[str] | None = None) -> None:
    from dotenv import load_dotenv

    parser = argparse.ArgumentParser(
        description="Fetch each generator city's property-crime rate from the FBI once."
    )
    parser.add_argument("--year", type=int, help="a full year to fetch (default: the latest)")
    args = parser.parse_args(argv)
    load_dotenv(".env")
    key = os.environ.get("FBI_API_KEY")
    if not key:
        raise SystemExit("FBI_API_KEY is not set. Get a free key at api.data.gov/signup.")
    data = build(key, args.year)
    AREA_CRIME_FILE.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {len(data['cities'])} cities for {data['year']} to {AREA_CRIME_FILE}")


if __name__ == "__main__":
    main()
