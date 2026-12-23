from datetime import datetime
from flask_login import UserMixin
from sqlalchemy import UniqueConstraint, CheckConstraint
from .extensions import db

class Site(db.Model):
    __tablename__ = "sites"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False)
    code = db.Column(db.String(40), unique=True, nullable=False)
    active = db.Column(db.Boolean, default=True, nullable=False)

class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="site_manager")
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id"))
    active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    site = db.relationship("Site")

class DailyHSD(db.Model):
    __tablename__ = "daily_hsd"
    __table_args__ = (
        UniqueConstraint("site_id", "entry_date", name="uq_hsd_site_date"),
        CheckConstraint("opening_hsd >= 0 AND received_hsd >= 0 AND used_hsd >= 0", name="ck_hsd_nonnegative"),
    )
    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True)
    entry_date = db.Column(db.Date, nullable=False, index=True)
    opening_hsd = db.Column(db.Numeric(14, 3), nullable=False, default=0)
    received_hsd = db.Column(db.Numeric(14, 3), nullable=False, default=0)
    used_hsd = db.Column(db.Numeric(14, 3), nullable=False, default=0)
    balance_hsd = db.Column(db.Numeric(14, 3), nullable=False, default=0)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

class VehicleEntry(db.Model):
    __tablename__ = "vehicle_entries"
    __table_args__ = (
        CheckConstraint("hsd >= 0 AND trips >= 0 AND tonnage >= 0", name="ck_vehicle_nonnegative"),
    )
    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id"), nullable=False, index=True)
    entry_date = db.Column(db.Date, nullable=False, index=True)
    vehicle_no = db.Column(db.String(40), nullable=False)
    hsd = db.Column(db.Numeric(14, 3), nullable=False, default=0)
    smr = db.Column(db.String(80))
    cmr = db.Column(db.String(80))
    hrs_klm = db.Column(db.String(80))
    trips = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    tonnage = db.Column(db.Numeric(14, 3), nullable=False, default=0)
    remarks = db.Column(db.String(500))
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class PlantMachinery(db.Model):
    __tablename__ = "plant_machinery"

    asset_id = db.Column(db.BigInteger, primary_key=True)
    source_sno = db.Column(db.Integer, unique=True)
    site_id = db.Column(db.Integer, db.ForeignKey("sites.id", ondelete="SET NULL"))
    site_name = db.Column(db.Text)
    machine_type = db.Column(db.Text)
    make_manufacturer = db.Column(db.Text)
    model_description = db.Column(db.Text)
    serial_registration_no = db.Column(db.Text)
    yom = db.Column(db.Text)
    chassis_no = db.Column(db.Text)
    engine_no = db.Column(db.Text)
    rc_invoice_date = db.Column(db.Text)
    fitness = db.Column(db.Text)
    insurance = db.Column(db.Text)
    tax = db.Column(db.Text)
    permit = db.Column(db.Text)
    pollution = db.Column(db.Text)
    operational_status = db.Column(db.Text)
    idle_breakdown_reason = db.Column(db.Text)
    registered_owner = db.Column(db.Text)
    remarks = db.Column(db.Text)
    extra_columns = db.Column(db.JSON, nullable=False, default=list)
    raw_data = db.Column(db.JSON, nullable=False)
    validation_status = db.Column(db.String(30), nullable=False, default="pending")
    validation_notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False)

    site = db.relationship("Site")
