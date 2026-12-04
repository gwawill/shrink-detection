"""Fake incident notes and procedures for the search index (FR-3).

Two steps, kept apart on purpose:

1. `make_briefs` decides WHAT each note says: a short list of facts. It is plain code with a
   fixed seed, so it is repeatable and testable. Some briefs describe a planted scenario (taken
   from the answer key), some are everyday noise, and a few are standard procedures.
2. `write_notes` asks the chat model to turn each brief into natural-sounding text. That costs
   model calls, so the result is saved and only rewritten on request.

`scenario_id` is the answer: it is kept in the saved notes for checking the search, but it is
never put into the searchable text.
"""

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from shrink.brand import load_brand

# How the prompts name the business, from the brand file (T44), such as "a sportswear
# distribution company" for the neutral brand.
COMPANY = load_brand().description

NOTES_PER_SCENARIO = 3
NOISE_NOTES = 10

INCIDENT_SYSTEM = (
    "You write short internal incident reports for the warehouses of "
    f"{COMPANY}. Write 60 to 110 words of plain text: no title, no headings, no bullet points, "
    "no greeting or signature. Use only the facts you are given; do not invent other products, "
    "people, numbers or causes, and do not state a conclusion the facts do not support."
)
PROCEDURE_SYSTEM = (
    "You write standard operating procedures for the warehouses of "
    f"{COMPANY}. Write 110 to 180 words of plain text in short paragraphs, no title or headings. "
    "Use only the points you are given and explain them clearly."
)

NOISE_TOPICS = [
    "A forklift battery failed in the morning shift; picking in aisle 3 was delayed by an hour.",
    "A water leak from the roof wet two pallets of boxed apparel; the boxes were moved and dried.",
    "The 14:00 inbound truck arrived three hours late because of road works.",
    "The label printer at the packing station jammed repeatedly; labels were reprinted by hand.",
    "A short power cut stopped the conveyor for twenty minutes; no stock was affected.",
    "A fire drill was held at the start of the day shift; the building was cleared in six minutes.",
    "Two new pickers started this week and were trained on scanning and safe lifting.",
    "The yearly racking inspection found one bent upright in aisle 7, now replaced.",
    "Customer returns were higher than usual after a weekend promotion; extra staff sorted them.",
    "The heating in the receiving area broke down; staff worked in rotation until it was fixed.",
    "Pest control visited after a sighting near the loading area; traps were set, nothing found.",
    "The warehouse Wi-Fi dropped out for an hour, so scanners queued scans and sent them later.",
]

PROCEDURES = [
    (
        "Cycle counts",
        "Every product is fully counted every 30 days and spot-checked in between. Counters "
        "count the shelf without looking at the system number (a blind count). A difference is "
        "recounted by a second person before the books are corrected. Repeated differences on "
        "the same product are reported to loss prevention.",
    ),
    (
        "Damage write-offs",
        "Damaged stock is written off only with two people present: the person reporting it and "
        "a shift supervisor who checks the item. The damaged item goes into the locked disposal "
        "cage, not the general bin. Loss prevention reviews any employee with unusually many "
        "write-offs.",
    ),
    (
        "Receiving inter-warehouse transfers",
        "The receiving warehouse counts every transfer carton on arrival and compares it with "
        "the sending warehouse's quantity. Any shortfall is recorded at once and reported to "
        "both warehouses. Seals must be checked; a broken or replaced seal is photographed.",
    ),
    (
        "Receiving supplier deliveries at the dock",
        "Dock staff count each delivery themselves and must not simply accept the quantity on "
        "the supplier's advance shipping notice. The counted quantity is what goes into the "
        "system. Differences are reported to the supplier the same day.",
    ),
    (
        "High-value stock security",
        "Expensive products are kept in the locked cage. Access is logged, and the night shift "
        "must have two people present whenever the cage is opened. The cage contents are "
        "spot-counted at shift changes when losses are suspected.",
    ),
]


@dataclass(frozen=True)
class NoteBrief:
    note_id: str
    kind: str  # "incident" or "procedure"
    title: str
    facts: str
    scenario_id: str | None = None  # the answer key link; never part of the searchable text
    warehouse_id: str | None = None
    product_id: str | None = None
    date: str | None = None


def _pick(rng: np.random.Generator, items: list, n: int) -> list:
    if len(items) <= n:
        return list(items)
    picked = sorted(rng.choice(len(items), size=n, replace=False))
    return [items[i] for i in picked]


def make_briefs(answer_key: dict, products: pd.DataFrame, warehouses: pd.DataFrame, seed: int):
    """Decide what every note says. Same inputs and seed always give the same briefs."""
    rng = np.random.default_rng([seed, 3])
    name = dict(zip(products["product_id"], products["name"], strict=True))
    city = dict(zip(warehouses["warehouse_id"], warehouses["city"], strict=True))
    s = {scenario["scenario_id"]: scenario for scenario in answer_key["scenarios"]}
    briefs: list[NoteBrief] = []

    def add(**fields):
        briefs.append(NoteBrief(note_id=f"N{len(briefs) + 1:03d}", **fields))

    # S1: quiet insider theft (T67): a unit or two of small, easy-to-sell items at a time.
    w = s["S1"]["warehouse_id"]
    for incident in _pick(rng, s["S1"]["incidents"], NOTES_PER_SCENARIO):
        product, day = incident["product_id"], incident["time"][:10]
        add(
            kind="incident",
            title=f"Small stock shortfalls at {w}",
            facts=f"Warehouse {w} ({city[w]}), {day}. A stock count found {name[product]} "
            f"({product}) one or two units short. Nothing was recorded as moved and no damaged "
            "packaging was found. It is a small item that is easy to carry out and resell. "
            "Supervisors have noticed several small shortfalls like this lately, mostly on "
            "shoes and accessories, with no signs of a break-in. Possible theft by someone on "
            "site, such as during the quiet night shift, is being looked into.",
            scenario_id="S1",
            warehouse_id=w,
            product_id=product,
            date=day,
        )

    # S2: one employee's fake damage write-offs, quiet since T68.
    w, employee = s["S2"]["warehouse_id"], s["S2"]["employee_id"]
    for incident in _pick(rng, s["S2"]["incidents"], NOTES_PER_SCENARIO):
        product = incident["product_id"]
        add(
            kind="incident",
            title=f"Damage write-off questions at {w}",
            facts=f"Warehouse {w} ({city[w]}), evening shift. Employee {employee} wrote off "
            f"{incident['units']} unit(s) of {name[product]} ({product}) as damaged. A "
            "supervisor did not witness it and the damaged items could not be found in the "
            f"disposal cage. A supervisor notes that {employee} writes off small, easy-to-sell "
            "items such as shoes and accessories more often than colleagues do.",
            scenario_id="S2",
            warehouse_id=w,
            product_id=product,
        )

    # S3: transfers that arrive short.
    origin, destination = s["S3"]["from_warehouse_id"], s["S3"]["to_warehouse_id"]
    for incident in _pick(rng, s["S3"]["incidents"], NOTES_PER_SCENARIO):
        product = incident["product_id"]
        add(
            kind="incident",
            title=f"Short transfer from {origin} to {destination}",
            facts=f"Warehouse {destination} ({city[destination]}) received transfer "
            f"{incident['transfer_id']} from {origin} ({city[origin]}): {name[product]} "
            f"({product}). {origin} sent {incident['units_sent']} units but only "
            f"{incident['units_received']} arrived. The carton seal looked replaced. This is "
            f"not the first short transfer on the {origin} to {destination} route.",
            scenario_id="S3",
            warehouse_id=destination,
            product_id=product,
        )

    # S4: deliveries at one dock recorded as more than arrived.
    w, dock = s["S4"]["warehouse_id"], s["S4"]["dock_id"]
    for incident in _pick(rng, s["S4"]["incidents"], NOTES_PER_SCENARIO):
        product = incident["product_id"]
        add(
            kind="incident",
            title=f"Receiving differences at dock {dock}",
            facts=f"Warehouse {w} ({city[w]}), dock {dock}. A supplier delivery of "
            f"{name[product]} ({product}) was booked as {incident['units_recorded']} units, "
            "the quantity on the supplier's shipping notice. A later count found the shelf "
            "short. Staff at this dock often accept the notice quantity instead of counting the "
            "delivery themselves.",
            scenario_id="S4",
            warehouse_id=w,
            product_id=product,
        )

    # Everyday noise, unrelated to shrink.
    warehouse_ids = sorted(city)
    for topic in _pick(rng, NOISE_TOPICS, NOISE_NOTES):
        w = warehouse_ids[int(rng.integers(len(warehouse_ids)))]
        add(
            kind="incident",
            title=f"Operations note at {w}",
            facts=f"Warehouse {w} ({city[w]}). {topic}",
            warehouse_id=w,
        )

    for title, points in PROCEDURES:
        add(kind="procedure", title=title, facts=points)

    # S6 (T66): one security note per break-in, written the morning after. It names the products
    # hit but no unit counts: nobody knows the exact loss until the shelf is counted. Added last,
    # so the notes above keep their ids.
    for b in s.get("S6", {}).get("break_ins", []):
        w, when = b["warehouse_id"], datetime.fromisoformat(b["time"])
        # A break-in after midnight still belongs to the night that began the evening before.
        day, hour = (when - timedelta(hours=12)).date().isoformat(), when.strftime("%H:%M")
        products = ", ".join(f"{name[p]} ({p})" for p in b["product_ids"])
        add(
            kind="incident",
            title=f"Break-in at {w}",
            facts=f"Warehouse {w} ({city[w]}), night of {day}. The intruder alarm went off at "
            f"about {hour}. Staff arriving for the morning shift found {b['signs_of_entry']}. "
            f"Several cartons are missing from the racks of {products}. Police were called and a "
            "report was filed. The exact number of units taken will be confirmed at the next "
            "stock count.",
            scenario_id="S6",
            warehouse_id=w,
            date=day,
        )
    return briefs


def write_notes(briefs: list[NoteBrief], chat) -> list[dict]:
    """Turn each brief into text with the chat model. `chat(system, user)` returns text."""
    notes = []
    for brief in briefs:
        if brief.kind == "procedure":
            text = chat(PROCEDURE_SYSTEM, f"Procedure: {brief.title}\nPoints: {brief.facts}")
        else:
            text = chat(
                INCIDENT_SYSTEM, f"Write the incident report from these facts:\n{brief.facts}"
            )
        notes.append({**asdict(brief), "text": text})
    return notes
