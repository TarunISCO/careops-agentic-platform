"""Northwind Health synthetic enterprise schema (`ops`).

PHI columns are registered in careops.phi.masking.PHI_COLUMNS.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from careops.core.db import OpsBase


class Facility(OpsBase):
    __tablename__ = "facilities"
    __table_args__ = {
        "comment": "Northwind Health sites: hospitals, clinics, labs, pharmacies, imaging, urgent care"
    }

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(10), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    facility_type: Mapped[str] = mapped_column(String(30))
    state: Mapped[str] = mapped_column(String(2), index=True)
    city: Mapped[str] = mapped_column(String(80))
    zip_code: Mapped[str] = mapped_column(String(10))
    bed_count: Mapped[int] = mapped_column(Integer, default=0)
    opened_on: Mapped[date] = mapped_column(Date)


class Department(OpsBase):
    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    department_type: Mapped[str] = mapped_column(String(40))
    staffed_beds: Mapped[int] = mapped_column(Integer, default=0)


class Staff(OpsBase):
    __tablename__ = "staff"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_code: Mapped[str] = mapped_column(String(12), unique=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), index=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    first_name: Mapped[str] = mapped_column(String(60))
    last_name: Mapped[str] = mapped_column(String(60))
    job_role: Mapped[str] = mapped_column(String(40))
    employment_type: Mapped[str] = mapped_column(String(20))  # full_time | part_time | agency
    hourly_rate: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    hire_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20))  # active | on_leave | terminated


class Payer(OpsBase):
    __tablename__ = "payers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    payer_type: Mapped[str] = mapped_column(String(20))  # commercial | medicare | medicaid | self_pay


class Patient(OpsBase):
    __tablename__ = "patients"
    __table_args__ = {"comment": "Synthetic patients. Contains PHI columns (masked by default)."}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mrn: Mapped[str] = mapped_column(String(12), unique=True)
    first_name: Mapped[str] = mapped_column(String(60))
    last_name: Mapped[str] = mapped_column(String(60))
    date_of_birth: Mapped[date] = mapped_column(Date)
    sex: Mapped[str] = mapped_column(String(1))
    ssn: Mapped[str] = mapped_column(String(11))
    phone: Mapped[str] = mapped_column(String(20))
    email: Mapped[str] = mapped_column(String(120))
    address_line: Mapped[str] = mapped_column(String(160))
    city: Mapped[str] = mapped_column(String(80))
    state: Mapped[str] = mapped_column(String(2))
    zip_code: Mapped[str] = mapped_column(String(10))
    payer_id: Mapped[int] = mapped_column(ForeignKey("payers.id"), index=True)
    insurance_member_id: Mapped[str] = mapped_column(String(20))
    home_facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), index=True)


class Encounter(OpsBase):
    __tablename__ = "encounters"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), index=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"))
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"))
    attending_staff_id: Mapped[int | None] = mapped_column(ForeignKey("staff.id"))
    encounter_type: Mapped[str] = mapped_column(String(20))  # inpatient | outpatient | emergency | telehealth
    admit_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    discharge_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    wait_minutes: Mapped[int] = mapped_column(Integer)
    primary_dx_code: Mapped[str] = mapped_column(String(10))
    los_hours: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    readmission_30d: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20))

    __table_args__ = (
        Index("ix_encounters_facility_admit", "facility_id", "admit_at"),
        Index("ix_encounters_admit_at", "admit_at"),
    )


class Claim(OpsBase):
    __tablename__ = "claims"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    claim_number: Mapped[str] = mapped_column(String(16), unique=True)
    encounter_id: Mapped[int] = mapped_column(ForeignKey("encounters.id"), index=True)
    payer_id: Mapped[int] = mapped_column(ForeignKey("payers.id"))
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"))
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    adjudicated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    billed_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    allowed_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    paid_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    status: Mapped[str] = mapped_column(String(20))  # submitted | pending | paid | denied | appealed
    denial_reason_code: Mapped[str | None] = mapped_column(String(10))

    __table_args__ = (
        Index("ix_claims_payer_submitted", "payer_id", "submitted_at"),
        Index("ix_claims_status", "status"),
    )


class Vendor(OpsBase):
    __tablename__ = "vendors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(40))
    payment_terms_days: Mapped[int] = mapped_column(SmallInteger)
    risk_rating: Mapped[str] = mapped_column(String(10))  # low | medium | high


class Contract(OpsBase):
    __tablename__ = "contracts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contract_number: Mapped[str] = mapped_column(String(16), unique=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), index=True)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    annual_value: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    sla_on_time_delivery_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    sla_uptime_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 3))
    sla_response_hours: Mapped[int | None] = mapped_column(Integer)
    penalty_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    auto_renew: Mapped[bool] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(String(20))


class SupplyItem(OpsBase):
    __tablename__ = "supply_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sku: Mapped[str] = mapped_column(String(16), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(40))
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    preferred_vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"))
    critical: Mapped[bool] = mapped_column(Boolean, default=False)


class InventorySnapshot(OpsBase):
    __tablename__ = "inventory_snapshots"
    __table_args__ = (Index("ix_inventory_facility_week", "facility_id", "week_start"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"))
    item_id: Mapped[int] = mapped_column(ForeignKey("supply_items.id"))
    week_start: Mapped[date] = mapped_column(Date)
    on_hand: Mapped[int] = mapped_column(Integer)
    par_level: Mapped[int] = mapped_column(Integer)
    consumed: Mapped[int] = mapped_column(Integer)
    stockout: Mapped[bool] = mapped_column(Boolean)


class PurchaseOrder(OpsBase):
    __tablename__ = "purchase_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    po_number: Mapped[str] = mapped_column(String(16), unique=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), index=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"))
    item_id: Mapped[int] = mapped_column(ForeignKey("supply_items.id"))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expected_delivery: Mapped[date] = mapped_column(Date)
    delivered_on: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20))  # open | delivered | late | cancelled


class Invoice(OpsBase):
    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_number: Mapped[str] = mapped_column(String(20), unique=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), index=True)
    po_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_orders.id"))
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"))
    invoice_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    # matched | price_variance | quantity_variance | no_po | duplicate
    match_status: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))  # received | approved | rejected | paid | on_hold
    paid_at: Mapped[date | None] = mapped_column(Date)


class ShiftAssignment(OpsBase):
    __tablename__ = "shift_assignments"
    __table_args__ = (Index("ix_shifts_dept_date", "department_id", "shift_date"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    staff_id: Mapped[int] = mapped_column(ForeignKey("staff.id"), index=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"))
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"))
    shift_date: Mapped[date] = mapped_column(Date)
    shift_type: Mapped[str] = mapped_column(String(10))  # day | evening | night
    scheduled_hours: Mapped[Decimal] = mapped_column(Numeric(4, 1))
    worked_hours: Mapped[Decimal] = mapped_column(Numeric(4, 1))
    status: Mapped[str] = mapped_column(String(20))  # worked | called_out | overtime | no_show


class BedCensus(OpsBase):
    __tablename__ = "bed_census"
    __table_args__ = (Index("ix_census_dept_date", "department_id", "census_date"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"))
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"))
    census_date: Mapped[date] = mapped_column(Date)
    staffed_beds: Mapped[int] = mapped_column(Integer)
    occupied_beds: Mapped[int] = mapped_column(Integer)
    boarding_patients: Mapped[int] = mapped_column(Integer)


class ITService(OpsBase):
    __tablename__ = "it_services"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    service_type: Mapped[str] = mapped_column(String(30))  # ehr | pacs | lis | pharmacy | billing | ...
    tier: Mapped[int] = mapped_column(SmallInteger)
    facility_id: Mapped[int | None] = mapped_column(ForeignKey("facilities.id"))
    owner_team: Mapped[str] = mapped_column(String(60))
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id"))
    replicas: Mapped[int] = mapped_column(SmallInteger, default=2)


class ServiceMetric(OpsBase):
    __tablename__ = "service_metrics"
    __table_args__ = (Index("ix_metrics_service_ts", "service_id", "ts"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("it_services.id"))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    latency_p95_ms: Mapped[int] = mapped_column(Integer)
    error_rate_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    availability_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    cpu_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    requests: Mapped[int] = mapped_column(Integer)


class Incident(OpsBase):
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(16), unique=True)
    service_id: Mapped[int | None] = mapped_column(ForeignKey("it_services.id"), index=True)
    facility_id: Mapped[int | None] = mapped_column(ForeignKey("facilities.id"))
    severity: Mapped[str] = mapped_column(String(4))  # SEV1..SEV4
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    root_cause_category: Mapped[str | None] = mapped_column(String(40))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20))


class Ticket(OpsBase):
    __tablename__ = "tickets"
    __table_args__ = {
        "comment": "ServiceNow/Jira-like work items; the ticketing MCP server reads and writes here."
    }

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(16), unique=True)
    ticket_type: Mapped[str] = mapped_column(String(20))  # incident | service_request | problem | change
    priority: Mapped[str] = mapped_column(String(4))  # P1..P4
    status: Mapped[str] = mapped_column(
        String(20), index=True
    )  # new | in_progress | on_hold | resolved | closed
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    facility_id: Mapped[int | None] = mapped_column(ForeignKey("facilities.id"))
    service_id: Mapped[int | None] = mapped_column(ForeignKey("it_services.id"))
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id"))
    assignment_group: Mapped[str] = mapped_column(String(60))
    requester: Mapped[str] = mapped_column(String(120))
    created_by: Mapped[str] = mapped_column(String(120))  # human user id or "agent:<run_id>"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TicketComment(OpsBase):
    __tablename__ = "ticket_comments"
    __table_args__ = {"comment": "Work notes on tickets (human or agent authored)."}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    author: Mapped[str] = mapped_column(String(120))  # human user id or "agent:<run_id>"
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
