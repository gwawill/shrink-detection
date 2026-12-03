"""The site-level check: does area crime help forecast where break-ins happen? (FR-47; T65)

THE ASSUMPTION, stated plainly: the generator planted break-ins on purpose so that higher area
crime means more of them (S6, `shrink.generator.break_ins`). This check only shows that the
pipeline can carry an outside figure (the FBI crime rate) all the way to a forecast. It does not
prove that crime causes shrink, because the link was put there on purpose.

Where the break-ins come from: the security notes. Each break-in gets an incident note titled
"Break-in at W..", with its warehouse and night. That is what a real business would have too: a
security log. The answer key is not used, so the check sees only what the business would see.

How it works, like the risk model's honest test:
1. Split the history by time. The earlier part is for learning, the last part for testing.
2. Learn one number from the earlier part: how many break-ins happen per day across all sites.
3. Make two forecasts for the last part, site by site:
   - "equal": every site gets the same share.
   - "crime-scaled": each site's share follows its area crime ratio (its city's FBI
     property-crime rate divided by the US rate).
4. Compare each forecast with what really happened. The error is the mean absolute error: the
   average, over sites, of how far the forecast count was from the real count. Lower is better.

Why the result is weak: five sites and a handful of break-ins. One lucky or unlucky night can
flip the comparison. The printout says so every time.
"""

from datetime import date, timedelta

import pandas as pd

from shrink.shared.area_crime import city_crime

BREAK_IN_TITLE = "Break-in at"  # how the security notes are titled (shrink.rag.notes)
TEST_SHARE = 1 / 3  # the last third of the history is for testing

ASSUMPTION = (
    "Simulated assumption: the generator planted more break-ins where area crime is higher. "
    "This check shows the pipeline from outside data to a forecast works; it is not a finding "
    "about real warehouses."
)
WARNING = (
    "Weak evidence: {sites} sites and {break_ins} break-ins in all. One night more or less at "
    "one site can change which forecast wins."
)


def break_ins_from_notes(notes: list[dict]) -> pd.DataFrame:
    """One row per break-in from the security notes: warehouse_id and the night's date."""
    rows = [
        {"warehouse_id": note["warehouse_id"], "date": date.fromisoformat(note["date"])}
        for note in notes
        if note.get("kind") == "incident" and note.get("title", "").startswith(BREAK_IN_TITLE)
    ]
    return pd.DataFrame(rows, columns=["warehouse_id", "date"])


def crime_ratios(warehouses: pd.DataFrame, crime: dict) -> dict[str, float]:
    """Warehouse id -> its city's crime ratio to the US rate. A city without saved figures is
    left out, so the check never guesses a rate."""
    ratios = {}
    for warehouse_id, city in zip(warehouses["warehouse_id"], warehouses["city"], strict=True):
        figures = city_crime(crime, city)
        if figures:
            ratios[warehouse_id] = float(figures["ratio_to_us"])
    return ratios


def site_check(
    break_ins: pd.DataFrame,
    ratios: dict[str, float],
    start: date,
    end: date,
    test_share: float = TEST_SHARE,
) -> dict:
    """Compare the two forecasts. `start` and `end` are the first and last day of the history.

    Returns the per-site table and both errors, plus the numbers the printout needs."""
    if len(ratios) < 2:
        raise ValueError("The check needs at least two sites with area crime figures.")
    # Spark and pandas may hand over timestamps; the check works in whole days.
    start, end = pd.Timestamp(start).date(), pd.Timestamp(end).date()
    days = (end - start).days + 1
    test_days = max(1, round(days * test_share))
    train_days = days - test_days
    split = start + timedelta(days=train_days)  # the first test day

    at_sites = break_ins[break_ins["warehouse_id"].isin(ratios)]
    in_history = at_sites[(at_sites["date"] >= start) & (at_sites["date"] <= end)]
    train = in_history[in_history["date"] < split]
    test = in_history[in_history["date"] >= split]

    # The one thing learned from the earlier part: break-ins per day, across all sites, scaled
    # to the length of the test part.
    expected_total = len(train) / train_days * test_days
    total_ratio = sum(ratios.values())
    sites = pd.DataFrame(
        {
            "warehouse_id": list(ratios),
            "crime_ratio": list(ratios.values()),
            "train_break_ins": [int((train["warehouse_id"] == w).sum()) for w in ratios],
            "test_break_ins": [int((test["warehouse_id"] == w).sum()) for w in ratios],
            "equal_forecast": [expected_total / len(ratios)] * len(ratios),
            "crime_forecast": [expected_total * r / total_ratio for r in ratios.values()],
        }
    )
    equal_error = float((sites["equal_forecast"] - sites["test_break_ins"]).abs().mean())
    crime_error = float((sites["crime_forecast"] - sites["test_break_ins"]).abs().mean())
    if abs(equal_error - crime_error) < 1e-9:
        better = "tie"
    else:
        better = "crime-scaled" if crime_error < equal_error else "equal"
    return {
        "sites": sites,
        "split_date": split,
        "train_days": train_days,
        "test_days": test_days,
        "train_break_ins": len(train),
        "test_break_ins": len(test),
        "equal_error": round(equal_error, 3),
        "crime_error": round(crime_error, 3),
        "better": better,
        "assumption": ASSUMPTION,
        "warning": WARNING.format(sites=len(ratios), break_ins=len(in_history)),
    }


def summary_lines(result: dict) -> list[str]:
    """The printout, in plain words."""
    return [
        f"Break-ins from the security notes: {result['train_break_ins']} in the first "
        f"{result['train_days']} days (learning), {result['test_break_ins']} in the last "
        f"{result['test_days']} days (testing, from {result['split_date']}).",
        f"Average error per site: equal forecast {result['equal_error']:.2f}, "
        f"crime-scaled forecast {result['crime_error']:.2f} (lower is better).",
        f"Better forecast this time: {result['better']}.",
        result["assumption"],
        result["warning"],
    ]
