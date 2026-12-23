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
