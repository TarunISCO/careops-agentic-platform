"""Deterministic synthetic data generator for Northwind Health (`ops` schema).

    careops datagen --scale 1.0 --seed 42     # ~4-5M rows, a few minutes
    careops datagen --scale 0.02              # tiny dataset for tests/CI

Safety by construction: SSNs use the never-issued 9xx area, phones the reserved 555-01xx block
and e-mails reserved example.* domains, so no record can collide with a real person.

Planted scenarios (see PLANTED_SCENARIOS) give workflows and evaluations known ground truth.
"""

import csv
import json
import math
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import psycopg
from faker import Faker

from careops.core.logging import get_logger

log = get_logger(__name__)

# --------------------------------------------------------------------------------------- constants

STATES = {
    "AZ": ["Phoenix", "Tucson", "Mesa", "Flagstaff", "Scottsdale"],
    "CA": ["Sacramento", "San Diego", "Fresno", "Oakland", "Riverside"],
    "CO": ["Denver", "Aurora", "Boulder", "Colorado Springs", "Fort Collins"],
    "FL": ["Tampa", "Orlando", "Jacksonville", "Miami", "Tallahassee"],
    "GA": ["Atlanta", "Savannah", "Augusta", "Macon", "Athens"],
    "IL": ["Chicago", "Springfield", "Peoria", "Naperville", "Rockford"],
    "TX": ["Austin", "Dallas", "Houston", "San Antonio", "El Paso"],
    "WA": ["Seattle", "Spokane", "Tacoma", "Bellevue", "Olympia"],
}
ZIP_PREFIX = {"AZ": "85", "CA": "95", "CO": "80", "FL": "33", "GA": "30", "IL": "60", "TX": "78", "WA": "98"}

# facility_type -> count (40 total)
FACILITY_MIX = {"hospital": 8, "clinic": 16, "urgent_care": 4, "imaging": 4, "lab": 5, "pharmacy": 3}

HOSPITAL_DEPTS = [
    ("Emergency Department", "emergency", 40),
    ("Intensive Care Unit", "icu", 24),
    ("Medical-Surgical", "med_surg", 90),
    ("Surgery", "surgery", 30),
    ("Cardiology", "cardiology", 28),
    ("Oncology", "oncology", 22),
    ("Pediatrics", "pediatrics", 20),
    ("Radiology", "radiology", 0),
    ("Laboratory", "laboratory", 0),
    ("Pharmacy", "pharmacy", 0),
]
OTHER_DEPTS = {
    "clinic": [("Primary Care", "primary_care", 0), ("Specialty Clinic", "specialty", 0)],
    "urgent_care": [("Urgent Care", "urgent_care", 0)],
    "imaging": [("Radiology", "radiology", 0)],
    "lab": [("Laboratory", "laboratory", 0)],
    "pharmacy": [("Pharmacy", "pharmacy", 0)],
}

ROLE_MIX = {  # dept_type -> [(job_role, share, hourly_rate_mean)]
    "emergency": [
        ("RN", 0.5, 52),
        ("MD", 0.15, 155),
        ("NP", 0.08, 70),
        ("Tech", 0.17, 28),
        ("Admin", 0.1, 24),
    ],
    "icu": [("RN", 0.6, 56), ("MD", 0.12, 170), ("RT", 0.1, 38), ("CNA", 0.1, 21), ("Admin", 0.08, 24)],
    "default_inpatient": [
        ("RN", 0.5, 50),
        ("MD", 0.12, 150),
        ("CNA", 0.2, 20),
        ("Tech", 0.08, 27),
        ("Admin", 0.1, 24),
    ],
    "radiology": [("Tech", 0.6, 36), ("MD", 0.15, 190), ("Admin", 0.25, 24)],
    "laboratory": [("Tech", 0.75, 31), ("Admin", 0.25, 24)],
    "pharmacy": [("Pharmacist", 0.4, 72), ("Tech", 0.45, 22), ("Admin", 0.15, 24)],
    "outpatient": [
        ("MD", 0.25, 140),
        ("NP", 0.15, 68),
        ("RN", 0.25, 45),
        ("MA", 0.2, 20),
        ("Admin", 0.15, 23),
    ],
}
CLINICAL_ROLES = {"RN", "MD", "NP", "Tech", "CNA", "RT", "MA", "Pharmacist"}

PAYERS = [
    ("Summit Blue Health Plan", "commercial"),
    ("Cascade Mutual Insurance", "commercial"),
    ("Pioneer Health Alliance", "commercial"),
    ("Evergreen Benefit Partners", "commercial"),
    ("Keystone Care Assurance", "commercial"),
    ("Harbor Point Health", "commercial"),
    ("Federal Medicare Part A/B", "medicare"),
    ("Medicare Advantage - Silverline", "medicare"),
    ("State Medicaid Program", "medicaid"),
    ("Medicaid Managed Care - Unity", "medicaid"),
    ("Tri-Service Military Health", "commercial"),
    ("Self Pay", "self_pay"),
]
PAYER_WEIGHTS = np.array([0.12, 0.09, 0.08, 0.07, 0.06, 0.05, 0.17, 0.1, 0.1, 0.07, 0.04, 0.05])
ALLOWED_RATIO = {"commercial": 0.55, "medicare": 0.35, "medicaid": 0.30, "self_pay": 0.20}
BASE_DENIAL = {"commercial": 0.075, "medicare": 0.06, "medicaid": 0.10, "self_pay": 0.0}
DENIAL_CODES = (
    ["CO-16", "CO-50", "CO-97", "CO-197", "CO-29", "CO-22", "CO-4"],
    [0.28, 0.18, 0.14, 0.12, 0.10, 0.10, 0.08],
)

DX = {
    "emergency": ["R07.9", "S93.401A", "R10.9", "J06.9", "S01.81XA", "R51.9", "N39.0", "J18.9", "I21.4"],
    "inpatient": ["I50.9", "J18.9", "A41.9", "N17.9", "I63.9", "J44.1", "K35.80", "E11.65", "C34.90"],
    "outpatient": ["Z00.00", "E11.9", "I10", "M54.5", "Z12.31", "E78.5", "J45.909", "F41.1", "Z23"],
    "telehealth": ["F41.1", "F32.9", "I10", "E11.9", "J06.9", "Z71.89"],
}

VENDOR_CATEGORIES = [
    "medical_supplies",
    "pharmaceuticals",
    "equipment",
    "it_software",
    "staffing",
    "facilities",
    "laboratory",
    "food_services",
]
ITEM_CATEGORIES = ["iv_infusion", "ppe", "surgical", "lab_reagents", "wound_care", "respiratory", "pharmacy"]

IT_SERVICES = [  # code, name, type, tier, owner_team, base_latency_ms
    ("EHR-CORE", "Electronic Health Record (core)", "ehr", 1, "Clinical Applications", 220),
    ("EHR-PORTAL", "Patient Portal", "ehr", 2, "Digital Experience", 180),
    ("HL7-ENGINE", "HL7/FHIR Integration Engine", "integration", 1, "Integration Services", 90),
    ("PACS", "Picture Archiving (PACS)", "pacs", 1, "Imaging Informatics", 350),
    ("LIS", "Laboratory Information System", "lis", 1, "Lab Informatics", 140),
    ("PHARM-SYS", "Pharmacy Management", "pharmacy", 1, "Pharmacy Informatics", 160),
    ("RCM-BILLING", "Revenue Cycle & Claims", "billing", 2, "Revenue Cycle IT", 260),
    ("CLEARINGHOUSE", "Claims Clearinghouse Gateway", "billing", 2, "Revenue Cycle IT", 300),
    ("SCHED", "Enterprise Scheduling", "scheduling", 2, "Clinical Applications", 150),
    ("ERP-SUPPLY", "Supply Chain ERP", "erp", 2, "Enterprise Apps", 280),
    ("PAYROLL-HR", "Payroll & Workforce", "hr", 3, "Enterprise Apps", 240),
    ("IDP-SSO", "Identity & SSO", "identity", 1, "Security Engineering", 60),
    ("NET-CORE", "Core Network / WAN", "network", 1, "Infrastructure", 25),
    ("NURSE-CALL", "Nurse Call System", "clinical_device", 1, "Clinical Engineering", 40),
]

INCIDENT_TEMPLATES = [
    ("Elevated latency on {svc}", "latency", "capacity"),
    ("Intermittent login failures via {svc}", "auth", "configuration"),
    ("{svc} partial outage at {fac}", "outage", "infrastructure"),
    ("Interface queue backlog in {svc}", "integration", "capacity"),
    ("Certificate expiry warning on {svc}", "security", "configuration"),
    ("Failed nightly batch in {svc}", "batch", "software_defect"),
    ("Printer/label integration errors from {svc} at {fac}", "integration", "software_defect"),
    ("Vendor-side degradation affecting {svc}", "vendor", "third_party"),
]
TICKET_TEMPLATES = [
    ("service_request", "Access request for {svc}", "Identity & Access"),
    ("service_request", "New workstation setup - {fac}", "Desktop Support"),
    ("incident", "Unable to print wristbands at {fac}", "Desktop Support"),
    ("incident", "{svc} slow for {fac} users", "Clinical Applications"),
    ("incident", "Badge reader offline - {fac}", "Facilities IT"),
    ("problem", "Recurring timeouts in {svc}", "Integration Services"),
    ("change", "Patch window for {svc}", "Infrastructure"),
    ("service_request", "Supply reorder exception - {fac}", "Supply Chain"),
    ("incident", "Invoice match exception escalation", "Accounts Payable"),
]

# ---------------------------------------------------------------------------- planted scenarios

PLANTED_SCENARIOS: list[dict[str, Any]] = [
    {
        "id": "S1-denial-spike",
        "title": "Imaging claim denial spike for Summit Blue Health Plan",
        "window": ["2026-09-01", "2026-11-30"],
        "signal": "Denial rate for Summit Blue outpatient Radiology claims rises from ~7% to ~40%.",
        "root_cause": "Payer began requiring prior authorization for advanced imaging (CO-197: precertification absent).",
        "evidence": [
            "ops.claims denial_reason_code = 'CO-197'",
            "payer_id = Summit Blue",
            "department_type = radiology",
        ],
    },
    {
        "id": "S2-ed-wait-surge",
        "title": "ED wait-time surge at the Arizona flagship hospital",
        "window": ["2026-10-06", "2026-10-26"],
        "signal": "ED median wait time ~+70%, ED boarding up, left-without-being-seen risk.",
        "root_cause": "HL7 integration engine degradation delaying lab/ADT messages, compounded by elevated RN call-outs.",
        "evidence": [
            "ops.service_metrics HL7-ENGINE latency/error spike",
            "ops.incidents SEV2 HL7 backlog",
            "ops.shift_assignments called_out rate for ED RNs",
            "ops.bed_census boarding_patients",
        ],
    },
    {
        "id": "S3-iv-stockout",
        "title": "IV infusion set stockouts in Texas and Florida",
        "window": ["2026-07-15", "2026-09-15"],
        "signal": "Repeated stockouts of a critical IV infusion set at TX and FL facilities.",
        "root_cause": "Crestline Medical Supply late deliveries (on-time ~35% vs 95% SLA) - contract SLA breach.",
        "evidence": [
            "ops.purchase_orders status = 'late' for Crestline",
            "ops.contracts sla_on_time_delivery_pct",
            "ops.inventory_snapshots stockout = true",
        ],
    },
    {
        "id": "S4-invoice-price-variance",
        "title": "Systematic over-billing by Harborview Surgical",
        "window": ["2026-06-01", "2026-11-30"],
        "signal": "~35% of Harborview Surgical invoices show 6-12% price variance vs PO.",
        "root_cause": "Vendor invoicing at list price instead of contracted price after contract renewal.",
        "evidence": ["ops.invoices match_status = 'price_variance'", "vendor = Harborview Surgical"],
    },
]


@dataclass(frozen=True)
class GenConfig:
    scale: float = 1.0
    seed: int = 42
    start: date = date(2025, 1, 1)
    end: date = date(2026, 11, 30)
    shift_days: int = 180


def _d(s: str) -> date:
    return date.fromisoformat(s)


class Generator:
    def __init__(self, conn: psycopg.Connection, cfg: GenConfig) -> None:
        self.conn = conn
        self.cfg = cfg
        self.rng = np.random.default_rng(cfg.seed)
        self.fake = Faker("en_US")
        Faker.seed(cfg.seed)
        self.days = (cfg.end - cfg.start).days + 1
        self.counts: dict[str, int] = {}

    # ----------------------------------------------------------------------------- utilities
    def _copy(self, table: str, columns: Sequence[str], rows: Iterable[Sequence[Any]]) -> int:
        n = 0
        with self.conn.cursor() as cur, cur.copy(f"COPY ops.{table} ({', '.join(columns)}) FROM STDIN") as cp:
            for r in rows:
                cp.write_row(r)
                n += 1
        self.counts[table] = self.counts.get(table, 0) + n
        return n

    def _n(self, base: int, minimum: int = 1) -> int:
        return max(minimum, round(base * self.cfg.scale))

    def _ts(self, d: date, hours: np.ndarray | float) -> datetime:
        return datetime(d.year, d.month, d.day, tzinfo=UTC) + timedelta(hours=float(hours))

    # ------------------------------------------------------------------------------ pipeline
    def run(self) -> dict[str, int]:
        with self.conn.cursor() as cur:
            cur.execute(
                "TRUNCATE ops.tickets, ops.incidents, ops.service_metrics, ops.it_services, ops.bed_census, "
                "ops.shift_assignments, ops.invoices, ops.purchase_orders, ops.inventory_snapshots, "
                "ops.supply_items, ops.contracts, ops.vendors, ops.claims, ops.encounters, ops.patients, "
                "ops.payers, ops.staff, ops.departments, ops.facilities RESTART IDENTITY CASCADE"
            )
        steps = [
            self.facilities,
            self.departments,
            self.staff,
            self.payers,
            self.patients,
            self.encounters_and_claims,
            self.vendors_contracts_items,
            self.purchasing,
            self.inventory,
            self.shifts,
            self.census,
            self.it_services_and_metrics,
            self.incidents_and_tickets,
        ]
        for step in steps:
            log.info("datagen.step", step=step.__name__)
            step()
            self.conn.commit()
        with self.conn.cursor() as cur:
            cur.execute("ANALYZE")
        self.conn.commit()
        return self.counts

    # ---------------------------------------------------------------------------- reference
    def facilities(self) -> None:
        rows, fid = [], 0
        states = list(STATES)
        self.facility_rows: list[dict[str, Any]] = []
        for ftype, count in FACILITY_MIX.items():
            for i in range(count):
                fid += 1
                st = (
                    states[i % len(states)]
                    if ftype == "hospital"
                    else states[int(self.rng.integers(len(states)))]
                )
                city = STATES[st][0] if ftype == "hospital" else STATES[st][int(self.rng.integers(1, 5))]
                label = {
                    "hospital": "Medical Center",
                    "clinic": "Health Clinic",
                    "urgent_care": "Urgent Care",
                    "imaging": "Imaging Center",
                    "lab": "Diagnostic Lab",
                    "pharmacy": "Specialty Pharmacy",
                }[ftype]
                name = f"Northwind {city} {label}"
                beds = int(self.rng.integers(220, 520)) if ftype == "hospital" else 0
                row = dict(
                    id=fid,
                    code=f"{st}-{ftype[:3].upper()}{i + 1:02d}",
                    name=name,
                    facility_type=ftype,
                    state=st,
                    city=city,
                    zip_code=f"{ZIP_PREFIX[st]}{int(self.rng.integers(100, 999))}",
                    bed_count=beds,
                    opened_on=date(int(self.rng.integers(1965, 2020)), 1, 1),
                )
                self.facility_rows.append(row)
                rows.append(tuple(row.values()))
        self._copy("facilities", list(self.facility_rows[0].keys()), rows)
        self.az_hospital = next(
            f["id"] for f in self.facility_rows if f["facility_type"] == "hospital" and f["state"] == "AZ"
        )

    def departments(self) -> None:
        self.dept_rows: list[dict[str, Any]] = []
        did = 0
        for f in self.facility_rows:
            defs = HOSPITAL_DEPTS if f["facility_type"] == "hospital" else OTHER_DEPTS[f["facility_type"]]
            for name, dtype, beds in defs:
                did += 1
                self.dept_rows.append(
                    dict(
                        id=did,
                        facility_id=f["id"],
                        name=name,
                        department_type=dtype,
                        staffed_beds=int(beds * f["bed_count"] / 350) if beds else 0,
                    )
                )
        self._copy("departments", list(self.dept_rows[0].keys()), [tuple(d.values()) for d in self.dept_rows])
        self.depts_by_fac: dict[int, list[dict[str, Any]]] = {}
        for d in self.dept_rows:
            self.depts_by_fac.setdefault(d["facility_id"], []).append(d)

    def staff(self) -> None:
        firsts = [self.fake.first_name() for _ in range(1500)]
        lasts = [self.fake.last_name() for _ in range(2500)]
        self.staff_rows: list[tuple[Any, ...]] = []
        self.staff_by_dept: dict[int, list[tuple[int, str]]] = {}
        sid = 0
        for d in self.dept_rows:
            ftype = next(f["facility_type"] for f in self.facility_rows if f["id"] == d["facility_id"])
            size = self._n(
                {"emergency": 140, "icu": 110, "med_surg": 160, "surgery": 90}.get(
                    d["department_type"], 70 if ftype == "hospital" else 22
                ),
                3,
            )
            dt = d["department_type"]
            mix_key = dt if dt in ROLE_MIX else ("outpatient" if ftype != "hospital" else "default_inpatient")
            mix = ROLE_MIX[mix_key]
            roles = self.rng.choice(len(mix), size=size, p=[m[1] for m in mix])
            for r in roles:
                sid += 1
                role, _, rate = mix[int(r)]
                emp = self.rng.choice(["full_time", "part_time", "agency"], p=[0.78, 0.15, 0.07])
                status = self.rng.choice(["active", "on_leave", "terminated"], p=[0.93, 0.03, 0.04])
                self.staff_rows.append(
                    (
                        sid,
                        f"E{sid:07d}",
                        d["facility_id"],
                        d["id"],
                        firsts[int(self.rng.integers(len(firsts)))],
                        lasts[int(self.rng.integers(len(lasts)))],
                        role,
                        str(emp),
                        round(
                            float(self.rng.normal(rate, rate * 0.12)) * (1.35 if emp == "agency" else 1), 2
                        ),
                        self.cfg.start - timedelta(days=int(self.rng.integers(30, 9000))),
                        str(status),
                    )
                )
                if status == "active":
                    self.staff_by_dept.setdefault(d["id"], []).append((sid, role))
        self._copy(
            "staff",
            [
                "id",
                "employee_code",
                "facility_id",
                "department_id",
                "first_name",
                "last_name",
                "job_role",
                "employment_type",
                "hourly_rate",
                "hire_date",
                "status",
            ],
            self.staff_rows,
        )

    def payers(self) -> None:
        self._copy("payers", ["id", "name", "payer_type"], [(i + 1, n, t) for i, (n, t) in enumerate(PAYERS)])
        self.payer_type = {i + 1: t for i, (_, t) in enumerate(PAYERS)}
        self.summit_id = 1

    def patients(self) -> None:
        n = self._n(250_000, 200)
        firsts = [self.fake.first_name() for _ in range(3000)]
        lasts = [self.fake.last_name() for _ in range(4000)]
        streets = [self.fake.street_address() for _ in range(8000)]
        fac_ids = np.array([f["id"] for f in self.facility_rows if f["facility_type"] != "pharmacy"])
        home = self.rng.choice(fac_ids, size=n)
        payer = self.rng.choice(np.arange(1, len(PAYERS) + 1), size=n, p=PAYER_WEIGHTS / PAYER_WEIGHTS.sum())
        age_days = self.rng.integers(0, 95 * 365, size=n)
        sex = self.rng.choice(["F", "M"], size=n, p=[0.52, 0.48])
        fac_state = {f["id"]: f["state"] for f in self.facility_rows}
        fac_city = {f["id"]: f["city"] for f in self.facility_rows}

        def rows() -> Iterable[tuple[Any, ...]]:
            for i in range(n):
                pid = i + 1
                st = fac_state[int(home[i])]
                fn, ln = firsts[int(self.rng.integers(3000))], lasts[int(self.rng.integers(4000))]
                yield (
                    pid,
                    f"{10_000_000 + pid}",
                    fn,
                    ln,
                    self.cfg.end - timedelta(days=int(age_days[i])),
                    sex[i],
                    f"9{int(self.rng.integers(0, 100)):02d}-{int(self.rng.integers(1, 100)):02d}-{int(self.rng.integers(1, 10000)):04d}",
                    f"{int(self.rng.integers(200, 999))}-555-01{int(self.rng.integers(0, 100)):02d}",
                    f"{fn.lower()}.{ln.lower()}{pid}@example.org",
                    streets[int(self.rng.integers(8000))],
                    fac_city[int(home[i])],
                    st,
                    f"{ZIP_PREFIX[st]}{int(self.rng.integers(100, 999))}",
                    int(payer[i]),
                    f"M{int(self.rng.integers(10**9, 10**10))}",
                    int(home[i]),
                )

        self._copy(
            "patients",
            [
                "id",
                "mrn",
                "first_name",
                "last_name",
                "date_of_birth",
                "sex",
                "ssn",
                "phone",
                "email",
                "address_line",
                "city",
                "state",
                "zip_code",
                "payer_id",
                "insurance_member_id",
                "home_facility_id",
            ],
            rows(),
        )
        self.patient_payer = payer
        self.patients_by_fac: dict[int, np.ndarray] = {
            int(f): np.where(home == f)[0] + 1 for f in np.unique(home)
        }
        self.n_patients = n

    # ------------------------------------------------------------------- encounters & claims
    def _volume_plan(self, f: dict[str, Any]) -> list[tuple[str, list[dict[str, Any]], float]]:
        """(encounter_type, candidate departments, mean daily volume) for a facility."""
        depts = self.depts_by_fac[f["id"]]
        by_type = {d["department_type"]: d for d in depts}
        t = f["facility_type"]
        if t == "hospital":
            inpatient = [
                by_type[k] for k in ("icu", "med_surg", "surgery", "cardiology", "oncology", "pediatrics")
            ]
            outpatient = [by_type[k] for k in ("radiology", "laboratory", "cardiology", "oncology")]
            return [
                ("emergency", [by_type["emergency"]], 100),
                ("inpatient", inpatient, 35),
                ("outpatient", outpatient, 60),
            ]
        if t == "clinic":
            return [("outpatient", depts, 20), ("telehealth", depts, 5)]
        if t == "urgent_care":
            return [("emergency", depts, 25)]
        if t in ("imaging", "lab"):
            return [("outpatient", depts, 15 if t == "imaging" else 10)]
        return []

    def encounters_and_claims(self) -> None:
        enc_cols = [
            "id",
            "patient_id",
            "facility_id",
            "department_id",
            "attending_staff_id",
            "encounter_type",
            "admit_at",
            "discharge_at",
            "wait_minutes",
            "primary_dx_code",
            "los_hours",
            "readmission_30d",
            "status",
        ]
        claim_cols = [
            "id",
            "claim_number",
            "encounter_id",
            "payer_id",
            "facility_id",
            "submitted_at",
            "adjudicated_at",
            "billed_amount",
            "allowed_amount",
            "paid_amount",
            "status",
            "denial_reason_code",
        ]
        day_idx = np.arange(self.days)
        dates = [self.cfg.start + timedelta(days=int(i)) for i in day_idx]
        seasonal = 1 + 0.12 * np.cos(2 * math.pi * (day_idx - 15) / 365)  # winter peak
        weekday = np.array([1.08, 1.05, 1.0, 1.0, 1.02, 0.88, 0.85])[[d.weekday() for d in dates]]
        s2_start, s2_end = _d(PLANTED_SCENARIOS[1]["window"][0]), _d(PLANTED_SCENARIOS[1]["window"][1])
        s1_start = _d(PLANTED_SCENARIOS[0]["window"][0])
        cutoff = datetime(self.cfg.end.year, self.cfg.end.month, self.cfg.end.day, tzinfo=UTC)
        self._enc_id = 0
        self._claim_id = 0
        all_patients = np.arange(1, self.n_patients + 1)

        def enc_rows() -> Iterable[tuple[Any, ...]]:
            for f in self.facility_rows:
                pool = self.patients_by_fac.get(f["id"], all_patients)
                for etype, depts, rate in self._volume_plan(f):
                    lam = rate * self.cfg.scale * seasonal * weekday
                    per_day = self.rng.poisson(lam)
                    for di, cnt in enumerate(per_day):
                        if cnt == 0:
                            continue
                        d = dates[di]
                        in_s2 = (
                            f["id"] == self.az_hospital and etype == "emergency" and s2_start <= d <= s2_end
                        )
                        for _ in range(int(cnt)):
                            self._enc_id += 1
                            dept = depts[int(self.rng.integers(len(depts)))]
                            local = self.rng.random() < 0.9
                            pid = (
                                int(pool[int(self.rng.integers(len(pool)))])
                                if local
                                else int(self.rng.integers(1, self.n_patients + 1))
                            )
                            hour = (
                                float(
                                    self.rng.normal(15, 4.5)
                                    if etype == "emergency"
                                    else self.rng.uniform(7, 18)
                                )
                                % 24
                            )
                            admit = self._ts(d, hour)
                            if etype == "inpatient":
                                los = float(self.rng.gamma(2.2, 50))
                            elif etype == "emergency":
                                los = float(self.rng.gamma(2.5, 1.6))
                            else:
                                los = float(self.rng.gamma(2.0, 0.6))
                            wait = float(
                                self.rng.lognormal(math.log(32 if etype == "emergency" else 12), 0.55)
                            )
                            if in_s2:
                                wait *= float(self.rng.uniform(1.5, 2.0))
                                los *= 1.3
                            discharge = admit + timedelta(hours=los)
                            staff = self.staff_by_dept.get(dept["id"]) or []
                            mds = [s for s, r in staff if r in ("MD", "NP")]
                            attending = mds[int(self.rng.integers(len(mds)))] if mds else None
                            dx_list = DX[etype]
                            dx = dx_list[int(self.rng.integers(len(dx_list)))]
                            readmit = etype == "inpatient" and self.rng.random() < 0.12
                            status = "discharged" if discharge < cutoff else "active"
                            yield (
                                self._enc_id,
                                pid,
                                f["id"],
                                dept["id"],
                                attending,
                                etype,
                                admit,
                                discharge if status == "discharged" else None,
                                int(wait),
                                dx,
                                round(los, 2),
                                readmit,
                                status,
                            )
                            if status == "discharged":
                                claim_writer.writerow(
                                    self._claim(pid, f["id"], dept, etype, discharge, cutoff, s1_start)
                                )

        # Claims reference encounters (FK), so they are spooled to a temp CSV and loaded afterwards
        # instead of being held in memory (~1.5M rows at scale 1.0).
        with tempfile.TemporaryFile("w+", newline="", encoding="utf-8") as spool:
            claim_writer = csv.writer(spool)
            self._copy("encounters", enc_cols, enc_rows())
            spool.seek(0)
            with (
                self.conn.cursor() as cur,
                cur.copy(f"COPY ops.claims ({', '.join(claim_cols)}) FROM STDIN WITH (FORMAT csv)") as cp,
            ):
                while chunk := spool.read(1 << 20):
                    cp.write(chunk)
            self.counts["claims"] = self._claim_id

    def _claim(
        self,
        pid: int,
        fac: int,
        dept: dict[str, Any],
        etype: str,
        discharge: datetime,
        cutoff: datetime,
        s1_start: date,
    ) -> tuple[Any, ...]:
        self._claim_id += 1
        payer = int(self.patient_payer[pid - 1])
        ptype = self.payer_type[payer]
        base = {"inpatient": 18_000, "emergency": 2_400, "outpatient": 650, "telehealth": 140}[etype]
        if dept["department_type"] == "radiology":
            base = 1_250
        billed = round(float(self.rng.lognormal(math.log(base), 0.45)), 2)
        submitted = discharge + timedelta(days=float(self.rng.uniform(1, 6)))
        p_deny = BASE_DENIAL[ptype]
        forced_code = None
        if (
            payer == self.summit_id
            and dept["department_type"] == "radiology"
            and etype == "outpatient"
            and submitted.date() >= s1_start
        ):
            p_deny, forced_code = 0.40, "CO-197"
        if submitted > cutoff:
            return (
                self._claim_id,
                f"CLM{self._claim_id:011d}",
                self._enc_id,
                payer,
                fac,
                submitted,
                None,
                billed,
                None,
                None,
                "submitted",
                None,
            )
        adjudicated = submitted + timedelta(days=float(self.rng.uniform(7, 35)))
        if adjudicated > cutoff:
            return (
                self._claim_id,
                f"CLM{self._claim_id:011d}",
                self._enc_id,
                payer,
                fac,
                submitted,
                None,
                billed,
                None,
                None,
                "pending",
                None,
            )
        if self.rng.random() < p_deny:
            code = (
                forced_code
                if forced_code and self.rng.random() < 0.85
                else str(self.rng.choice(DENIAL_CODES[0], p=DENIAL_CODES[1]))
            )
            status = "appealed" if self.rng.random() < 0.18 else "denied"
            return (
                self._claim_id,
                f"CLM{self._claim_id:011d}",
                self._enc_id,
                payer,
                fac,
                submitted,
                adjudicated,
                billed,
                0,
                0,
                status,
                code,
            )
        allowed = round(billed * ALLOWED_RATIO[ptype] * float(self.rng.uniform(0.9, 1.1)), 2)
        paid = round(allowed * float(self.rng.uniform(0.85, 1.0)), 2)
        return (
            self._claim_id,
            f"CLM{self._claim_id:011d}",
            self._enc_id,
            payer,
            fac,
            submitted,
            adjudicated,
            billed,
            allowed,
            paid,
            "paid",
            None,
        )

    # ------------------------------------------------------------------- supply chain & finance
    def vendors_contracts_items(self) -> None:
        pre = [
            "Crestline",
            "Harborview",
            "Bluepeak",
            "Meridian",
            "Ironwood",
            "Silverleaf",
            "Northgate",
            "Clearwater",
            "Redstone",
            "Oakridge",
            "Brightpath",
            "Summitview",
            "Granite",
            "Lakeshore",
            "Westfield",
            "Copperline",
        ]
        suf = {
            "medical_supplies": "Medical Supply",
            "pharmaceuticals": "Pharma Distribution",
            "equipment": "Biomedical Equipment",
            "it_software": "Health Systems",
            "staffing": "Clinical Staffing",
            "facilities": "Facility Services",
            "laboratory": "Diagnostics Supply",
            "food_services": "Nutrition Services",
        }
        vendors = [
            (1, "Crestline Medical Supply", "medical_supplies", 30, "medium"),
            (2, "Harborview Surgical", "medical_supplies", 45, "medium"),
        ]
        vid = 2
        n_vendors = max(12, self._n(120))
        while vid < n_vendors:
            vid += 1
            cat = VENDOR_CATEGORIES[int(self.rng.integers(len(VENDOR_CATEGORIES)))]
            name = f"{pre[int(self.rng.integers(len(pre)))]} {suf[cat]}"
            if any(v[1] == name for v in vendors):
                name = f"{name} {vid}"
            vendors.append(
                (
                    vid,
                    name,
                    cat,
                    int(self.rng.choice([30, 45, 60])),
                    str(self.rng.choice(["low", "medium", "high"], p=[0.6, 0.3, 0.1])),
                )
            )
        self._copy("vendors", ["id", "name", "category", "payment_terms_days", "risk_rating"], vendors)
        self.vendor_cat = {v[0]: v[2] for v in vendors}
        supply_vendors = [
            v[0] for v in vendors if v[2] in ("medical_supplies", "pharmaceuticals", "laboratory")
        ]

        contracts = []
        for i, v in enumerate(vendors):
            start = date(2024, int(self.rng.integers(1, 13)), 1)
            contracts.append(
                (
                    i + 1,
                    f"CTR-{2024}-{i + 1:04d}",
                    v[0],
                    start,
                    start + timedelta(days=365 * 3),
                    round(float(self.rng.lognormal(math.log(400_000), 0.9)), 2),
                    95.0 if v[2] in ("medical_supplies", "pharmaceuticals", "laboratory") else None,
                    99.9 if v[2] == "it_software" else None,
                    4 if v[2] in ("it_software", "equipment") else 24,
                    float(self.rng.choice([2.0, 3.0, 5.0])),
                    bool(self.rng.random() < 0.6),
                    "active",
                )
            )
        self._copy(
            "contracts",
            [
                "id",
                "contract_number",
                "vendor_id",
                "start_date",
                "end_date",
                "annual_value",
                "sla_on_time_delivery_pct",
                "sla_uptime_pct",
                "sla_response_hours",
                "penalty_pct",
                "auto_renew",
                "status",
            ],
            contracts,
        )

        items = [(1, "SKU-IV-0001", "IV Infusion Set, 20 drop/mL, 104in", "iv_infusion", 6.85, 1, True)]
        n_items = max(30, self._n(300))
        for i in range(2, n_items + 1):
            cat = ITEM_CATEGORIES[int(self.rng.integers(len(ITEM_CATEGORIES)))]
            vend = (
                2 if cat == "surgical" and self.rng.random() < 0.5 else int(self.rng.choice(supply_vendors))
            )
            items.append(
                (
                    i,
                    f"SKU-{cat[:2].upper()}-{i:04d}",
                    f"{cat.replace('_', ' ').title()} item #{i}",
                    cat,
                    round(float(self.rng.lognormal(math.log(18), 1.0)), 2),
                    vend,
                    bool(self.rng.random() < 0.15),
                )
            )
        self._copy(
            "supply_items",
            ["id", "sku", "name", "category", "unit_cost", "preferred_vendor_id", "critical"],
            items,
        )
        self.items = items

    def purchasing(self) -> None:
        s3_start, s3_end = (_d(x) for x in PLANTED_SCENARIOS[2]["window"])
        s4_start, s4_end = (_d(x) for x in PLANTED_SCENARIOS[3]["window"])
        stocking = [
            f
            for f in self.facility_rows
            if f["facility_type"] in ("hospital", "clinic", "urgent_care", "pharmacy")
        ]
        n_po = self._n(60_000, 200)
        po_rows: list[tuple[Any, ...]] = []
        inv_rows: list[tuple[Any, ...]] = []
        cutoff = self.cfg.end
        self.late_s3: set[tuple[int, date]] = set()
        for po_id in range(1, n_po + 1):
            f = stocking[int(self.rng.integers(len(stocking)))]
            item = (
                self.items[0]
                if self.rng.random() < 0.03
                else self.items[int(self.rng.integers(len(self.items)))]
            )
            vendor = item[5]
            ordered = self.cfg.start + timedelta(days=int(self.rng.integers(self.days)))
            qty = int(self.rng.integers(20, 600))
            price = round(item[4] * float(self.rng.uniform(0.95, 1.05)), 2)
            expected = ordered + timedelta(days=int(self.rng.integers(4, 10)))
            p_late = 0.06
            if vendor == 1 and s3_start <= ordered <= s3_end:
                p_late = 0.65
            late = self.rng.random() < p_late
            delivered = expected + timedelta(
                days=int(self.rng.integers(9, 22)) if late else int(self.rng.integers(-1, 1))
            )
            if self.rng.random() < 0.01:
                status, delivered_on = "cancelled", None
            elif delivered > cutoff:
                status, delivered_on = "open", None
            else:
                status, delivered_on = ("late" if late else "delivered"), delivered
            if late and vendor == 1 and f["state"] in ("TX", "FL"):
                self.late_s3.add((f["id"], ordered))
            total = round(qty * price, 2)
            po_rows.append(
                (
                    po_id,
                    f"PO{po_id:08d}",
                    vendor,
                    f["id"],
                    item[0],
                    qty,
                    price,
                    total,
                    datetime(ordered.year, ordered.month, ordered.day, 10, tzinfo=UTC),
                    expected,
                    delivered_on,
                    status,
                )
            )
            if delivered_on is None:
                continue
            inv_date = delivered_on + timedelta(days=int(self.rng.integers(0, 5)))
            amount, match = total, "matched"
            r = self.rng.random()
            if vendor == 2 and s4_start <= inv_date <= s4_end and r < 0.35:
                amount, match = round(total * float(self.rng.uniform(1.06, 1.12)), 2), "price_variance"
            elif r < 0.04:
                amount, match = round(total * float(self.rng.uniform(1.02, 1.08)), 2), "price_variance"
            elif r < 0.07:
                amount, match = round(total * float(self.rng.uniform(1.05, 1.3)), 2), "quantity_variance"
            terms = 45 if vendor == 2 else 30
            due = inv_date + timedelta(days=terms)
            if match == "matched":
                status, paid = (
                    ("paid", due - timedelta(days=int(self.rng.integers(0, 5))))
                    if due <= cutoff
                    else ("approved", None)
                )
            else:
                status, paid = (
                    ("on_hold", None)
                    if inv_date > cutoff - timedelta(days=60)
                    else (str(self.rng.choice(["rejected", "paid"], p=[0.4, 0.6])), None)
                )
            inv_rows.append(
                (
                    len(inv_rows) + 1,
                    f"INV-{vendor:03d}-{len(inv_rows) + 1:07d}",
                    vendor,
                    po_id,
                    f["id"],
                    inv_date,
                    due,
                    amount,
                    match,
                    status,
                    paid,
                )
            )
        # Invoices without PO and duplicates (classic AP exceptions)
        extra = self._n(1500, 10)
        bases = self.rng.choice(len(inv_rows), size=min(extra, len(inv_rows)), replace=False)
        for b in bases:
            base = inv_rows[int(b)]
            dup = self.rng.random() < 0.4
            inv_rows.append(
                (
                    len(inv_rows) + 1,
                    f"{base[1]}-D" if dup else f"INV-NP-{len(inv_rows) + 1:07d}",
                    base[2],
                    base[3] if dup else None,
                    base[4],
                    base[5],
                    base[6],
                    base[7],
                    "duplicate" if dup else "no_po",
                    "on_hold",
                    None,
                )
            )
        self._copy(
            "purchase_orders",
            [
                "id",
                "po_number",
                "vendor_id",
                "facility_id",
                "item_id",
                "quantity",
                "unit_price",
                "total_amount",
                "ordered_at",
                "expected_delivery",
                "delivered_on",
                "status",
            ],
            po_rows,
        )
        self._copy(
            "invoices",
            [
                "id",
                "invoice_number",
                "vendor_id",
                "po_id",
                "facility_id",
                "invoice_date",
                "due_date",
                "amount",
                "match_status",
                "status",
                "paid_at",
            ],
            inv_rows,
        )

    def inventory(self) -> None:
        s3_start, s3_end = (_d(x) for x in PLANTED_SCENARIOS[2]["window"])
        weeks = [self.cfg.start + timedelta(days=7 * i) for i in range(self.days // 7)]
        stocking = [
            f
            for f in self.facility_rows
            if f["facility_type"] in ("hospital", "clinic", "urgent_care", "pharmacy")
        ]
        item_count = len(self.items)

        def rows() -> Iterable[tuple[Any, ...]]:
            rid = 0
            for f in stocking:
                n_items = item_count if f["facility_type"] == "hospital" else max(10, item_count // 5)
                chosen = [
                    self.items[0],
                    *[
                        self.items[int(i)]
                        for i in self.rng.choice(np.arange(1, item_count), size=n_items - 1, replace=False)
                    ],
                ]
                for item in chosen:
                    par = int(self.rng.integers(40, 400)) * (3 if f["facility_type"] == "hospital" else 1)
                    for w in weeks:
                        rid += 1
                        consumed = int(self.rng.poisson(par * 0.6))
                        on_hand = max(0, int(self.rng.normal(par * 0.9, par * 0.2)))
                        if (
                            item[0] == 1
                            and f["state"] in ("TX", "FL")
                            and s3_start <= w <= s3_end + timedelta(days=7)
                        ):
                            on_hand = (
                                0
                                if self.rng.random() < 0.55
                                else int(par * float(self.rng.uniform(0.02, 0.2)))
                            )
                        elif self.rng.random() < 0.004:
                            on_hand = 0
                        yield (rid, f["id"], item[0], w, on_hand, par, consumed, on_hand == 0)

        self._copy(
            "inventory_snapshots",
            ["id", "facility_id", "item_id", "week_start", "on_hand", "par_level", "consumed", "stockout"],
            rows(),
        )

    # --------------------------------------------------------------------------- workforce
    def shifts(self) -> None:
        s2_start, s2_end = (_d(x) for x in PLANTED_SCENARIOS[1]["window"])
        first = self.cfg.end - timedelta(days=self.cfg.shift_days - 1)
        days = [first + timedelta(days=i) for i in range(self.cfg.shift_days)]
        ed_dept = next(
            d["id"] for d in self.depts_by_fac[self.az_hospital] if d["department_type"] == "emergency"
        )
        dept_fac = {d["id"]: d["facility_id"] for d in self.dept_rows}

        def rows() -> Iterable[tuple[Any, ...]]:
            rid = 0
            for dept_id, members in self.staff_by_dept.items():
                for sid, role in members:
                    if role not in CLINICAL_ROLES:
                        continue
                    works = self.rng.random(len(days)) < 0.5
                    stype = self.rng.choice(["day", "evening", "night"], size=len(days), p=[0.5, 0.25, 0.25])
                    for i, d in enumerate(days):
                        if not works[i]:
                            continue
                        rid += 1
                        p_callout = 0.025
                        if dept_id == ed_dept and role == "RN" and s2_start <= d <= s2_end:
                            p_callout = 0.16
                        r = self.rng.random()
                        if r < p_callout:
                            status, worked = "called_out", 0.0
                        elif r < p_callout + 0.005:
                            status, worked = "no_show", 0.0
                        elif r < p_callout + 0.05:
                            status, worked = "overtime", 12.0 + float(self.rng.choice([2.0, 4.0]))
                        else:
                            status, worked = "worked", 12.0
                        yield (rid, sid, dept_fac[dept_id], dept_id, d, str(stype[i]), 12.0, worked, status)

        self._copy(
            "shift_assignments",
            [
                "id",
                "staff_id",
                "facility_id",
                "department_id",
                "shift_date",
                "shift_type",
                "scheduled_hours",
                "worked_hours",
                "status",
            ],
            rows(),
        )

    def census(self) -> None:
        s2_start, s2_end = (_d(x) for x in PLANTED_SCENARIOS[1]["window"])

        def rows() -> Iterable[tuple[Any, ...]]:
            rid = 0
            for d in self.dept_rows:
                if not d["staffed_beds"]:
                    continue
                for i in range(self.days):
                    day = self.cfg.start + timedelta(days=i)
                    rid += 1
                    occ = min(d["staffed_beds"], int(self.rng.normal(0.8, 0.08) * d["staffed_beds"]))
                    boarding = 0
                    if d["department_type"] == "emergency":
                        boarding = int(self.rng.poisson(3))
                        if d["facility_id"] == self.az_hospital and s2_start <= day <= s2_end:
                            boarding = int(self.rng.poisson(14))
                            occ = d["staffed_beds"]
                    yield (rid, d["facility_id"], d["id"], day, d["staffed_beds"], max(0, occ), boarding)

        self._copy(
            "bed_census",
            [
                "id",
                "facility_id",
                "department_id",
                "census_date",
                "staffed_beds",
                "occupied_beds",
                "boarding_patients",
            ],
            rows(),
        )

    # --------------------------------------------------------------------------------- IT ops
    def it_services_and_metrics(self) -> None:
        s2_start, s2_end = (_d(x) for x in PLANTED_SCENARIOS[1]["window"])
        rows = []
        self.svc_base: dict[int, int] = {}
        for i, (code, name, stype, tier, team, base) in enumerate(IT_SERVICES):
            rows.append((i + 1, code, name, stype, tier, None, team, None, 3 if tier == 1 else 2))
            self.svc_base[i + 1] = base
        self._copy(
            "it_services",
            [
                "id",
                "code",
                "name",
                "service_type",
                "tier",
                "facility_id",
                "owner_team",
                "vendor_id",
                "replicas",
            ],
            rows,
        )
        self.hl7_id = next(i + 1 for i, s in enumerate(IT_SERVICES) if s[0] == "HL7-ENGINE")
        metric_days = max(14, int(self.days * min(1.0, self.cfg.scale * 4)))
        first = self.cfg.end - timedelta(days=metric_days - 1)
        hours = np.arange(24)
        diurnal = 0.35 + 0.65 * np.exp(-((hours - 13) ** 2) / 30)

        def metric_rows() -> Iterable[tuple[Any, ...]]:
            rid = 0
            for sid, base in self.svc_base.items():
                for di in range(metric_days):
                    day = first + timedelta(days=di)
                    lat = self.rng.lognormal(math.log(base), 0.12, size=24) * (1 + 0.4 * diurnal)
                    err = np.abs(self.rng.normal(0.15, 0.08, size=24))
                    if sid == self.hl7_id and s2_start <= day <= s2_end:
                        bump = (hours >= 8) & (hours <= 20)
                        lat = np.where(bump, lat * self.rng.uniform(4, 7, size=24), lat)
                        err = np.where(bump, err + self.rng.uniform(2, 6, size=24), err)
                    elif self.rng.random() < 0.01:
                        h = int(self.rng.integers(24))
                        lat[h] *= 5
                        err[h] += 3
                    for h in range(24):
                        rid += 1
                        yield (
                            rid,
                            sid,
                            self._ts(day, h),
                            int(lat[h]),
                            round(float(err[h]), 3),
                            round(max(90.0, 100 - float(err[h]) * 0.2), 3),
                            round(min(99.0, float(self.rng.normal(38, 8)) * (1 + diurnal[h] * 0.5)), 2),
                            int(self.rng.poisson(1200 * diurnal[h])),
                        )

        self._copy(
            "service_metrics",
            [
                "id",
                "service_id",
                "ts",
                "latency_p95_ms",
                "error_rate_pct",
                "availability_pct",
                "cpu_pct",
                "requests",
            ],
            metric_rows(),
        )

    def incidents_and_tickets(self) -> None:
        s2_start = _d(PLANTED_SCENARIOS[1]["window"][0])
        cutoff = datetime(self.cfg.end.year, self.cfg.end.month, self.cfg.end.day, tzinfo=UTC)
        az_name = next(f["name"] for f in self.facility_rows if f["id"] == self.az_hospital)
        fac_names = {f["id"]: f["name"] for f in self.facility_rows}
        n_inc = self._n(2500, 20)
        incidents = []
        planted_inc_id = n_inc + 1
        for i in range(1, n_inc + 1):
            title_t, _, rc = INCIDENT_TEMPLATES[int(self.rng.integers(len(INCIDENT_TEMPLATES)))]
            sid = int(self.rng.integers(1, len(IT_SERVICES) + 1))
            fac = int(self.rng.integers(1, len(self.facility_rows) + 1))
            opened = self._ts(
                self.cfg.start + timedelta(days=int(self.rng.integers(self.days))),
                float(self.rng.uniform(0, 24)),
            )
            sev = str(self.rng.choice(["SEV1", "SEV2", "SEV3", "SEV4"], p=[0.02, 0.1, 0.45, 0.43]))
            resolved = opened + timedelta(
                hours=float(self.rng.gamma(2, {"SEV1": 2, "SEV2": 4, "SEV3": 12, "SEV4": 30}[sev]))
            )
            title = title_t.format(svc=IT_SERVICES[sid - 1][1], fac=fac_names[fac])
            incidents.append(
                (
                    i,
                    f"INC{i:07d}",
                    sid,
                    fac,
                    sev,
                    title,
                    f"{title}. Detected by monitoring; impact assessed as {sev}.",
                    rc,
                    opened,
                    resolved if resolved < cutoff else None,
                    "resolved" if resolved < cutoff else "open",
                )
            )
        incidents.append(
            (
                planted_inc_id,
                f"INC{planted_inc_id:07d}",
                self.hl7_id,
                self.az_hospital,
                "SEV2",
                f"HL7 interface backlog delaying ADT/lab messages - {az_name}",
                "Integration engine queue depth growing during business hours; lab results and ADT events delayed "
                "15-90 minutes for the Emergency Department. Suspected capacity exhaustion after volume growth.",
                "capacity",
                self._ts(s2_start + timedelta(days=1), 9.5),
                self._ts(s2_start + timedelta(days=19), 16),
                "resolved",
            )
        )
        self._copy(
            "incidents",
            [
                "id",
                "number",
                "service_id",
                "facility_id",
                "severity",
                "title",
                "description",
                "root_cause_category",
                "opened_at",
                "resolved_at",
                "status",
            ],
            incidents,
        )

        n_t = self._n(40_000, 50)
        requesters = [self.fake.name() for _ in range(400)]

        def ticket_rows() -> Iterable[tuple[Any, ...]]:
            for i in range(1, n_t + 1):
                ttype, title_t, group = TICKET_TEMPLATES[int(self.rng.integers(len(TICKET_TEMPLATES)))]
                sid = int(self.rng.integers(1, len(IT_SERVICES) + 1))
                fac = int(self.rng.integers(1, len(self.facility_rows) + 1))
                created = self._ts(
                    self.cfg.start + timedelta(days=int(self.rng.integers(self.days))),
                    float(self.rng.uniform(6, 20)),
                )
                resolved = created + timedelta(hours=float(self.rng.gamma(2, 18)))
                done = resolved < cutoff
                inc = (
                    int(self.rng.integers(1, n_inc + 1))
                    if ttype == "incident" and self.rng.random() < 0.3
                    else None
                )
                title = title_t.format(svc=IT_SERVICES[sid - 1][1], fac=fac_names[fac])
                req = requesters[int(self.rng.integers(len(requesters)))]
                yield (
                    i,
                    f"TKT{i:07d}",
                    ttype,
                    str(self.rng.choice(["P1", "P2", "P3", "P4"], p=[0.03, 0.15, 0.5, 0.32])),
                    ("closed" if self.rng.random() < 0.8 else "resolved")
                    if done
                    else str(self.rng.choice(["new", "in_progress", "on_hold"])),
                    title,
                    f"{title}. Reported by {req}.",
                    fac,
                    sid,
                    inc,
                    group,
                    req,
                    "human",
                    created,
                    resolved if done else created,
                    resolved if done else None,
                )

        self._copy(
            "tickets",
            [
                "id",
                "number",
                "ticket_type",
                "priority",
                "status",
                "title",
                "description",
                "facility_id",
                "service_id",
                "incident_id",
                "assignment_group",
                "requester",
                "created_by",
                "created_at",
                "updated_at",
                "resolved_at",
            ],
            ticket_rows(),
        )
        # Keep identity sequences ahead of explicitly inserted ids (MCP servers insert new tickets).
        with self.conn.cursor() as cur:
            for t in ("tickets", "incidents"):
                cur.execute(
                    f"SELECT setval(pg_get_serial_sequence('ops.{t}', 'id'), (SELECT max(id) FROM ops.{t}))"
                )


def generate(dsn: str, cfg: GenConfig, scenarios_out: Path | None = None) -> dict[str, int]:
    with psycopg.connect(dsn) as conn:
        counts = Generator(conn, cfg).run()
    if scenarios_out is not None:
        scenarios_out.parent.mkdir(parents=True, exist_ok=True)
        scenarios_out.write_text(
            json.dumps({"seed": cfg.seed, "scale": cfg.scale, "scenarios": PLANTED_SCENARIOS}, indent=2)
        )
    return counts
