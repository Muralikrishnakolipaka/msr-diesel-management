import os
import requests

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps
from io import BytesIO

from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    abort,
    send_file,
    jsonify,
)

from flask_login import (
    login_user,
    logout_user,
    login_required,
    current_user,
)

from werkzeug.security import (
    check_password_hash,
    generate_password_hash,
)

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Border, Side, Alignment
from openpyxl.utils import get_column_letter
from sqlalchemy import func

from .extensions import db
from .models import User, Site, DailyHSD, VehicleEntry, PlantMachinery


bp = Blueprint("auth", __name__)


# --------------------------------------------------
# ACCESS CONTROL
# --------------------------------------------------

def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*args, **kwargs):
        if current_user.role != "admin":
            abort(403)
        return fn(*args, **kwargs)
    return wrapper


def assigned_site_id():
    if current_user.role == "admin":
        return request.values.get("site_id", type=int)

    if not current_user.site_id:
        abort(403)

    return current_user.site_id


def site_context():
    sid = assigned_site_id()

    if current_user.role == "admin":
        site = Site.query.filter_by(
            id=sid,
            active=True
        ).first() if sid else None

        if not site:
            endpoint = request.endpoint or ""

            if "stock_ledger" in endpoint:
                target_endpoint = "auth.stock_ledger"
                page_title = "HSD Stock Ledger"
            else:
                target_endpoint = "auth.entries"
                page_title = "Daily Operations"

            selection_response = render_template(
                "site_selection.html",
                sites=Site.query.filter_by(active=True).order_by(Site.name).all(),
                target_url=url_for(target_endpoint),
                page_title=page_title
            )

            return None, selection_response

        return site.id, None

    if not current_user.site_id:
        abort(403)

    return current_user.site_id, None


# --------------------------------------------------
# LOGIN
# --------------------------------------------------

@bp.route("/login", methods=["GET", "POST"])
def login():

    if current_user.is_authenticated:
        return redirect(url_for("auth.dashboard"))

    if request.method == "POST":
        user = User.query.filter_by(
            username=request.form.get("username", "").strip()
        ).first()

        if (
            user
            and user.active
            and check_password_hash(
                user.password_hash,
                request.form.get("password", "")
            )
        ):
            login_user(user)
            return redirect(url_for("auth.dashboard"))

        flash("Invalid username or password.", "danger")

    return render_template("login.html")


@bp.get("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("auth.login"))


# --------------------------------------------------
# DASHBOARD
# --------------------------------------------------

@bp.get("/dashboard")
@login_required
def dashboard():
    is_admin = current_user.role == "admin"
    today = date.today()
    period_start = today - timedelta(days=29)

    sites = (
        Site.query.filter_by(active=True).order_by(Site.name).all()
        if is_admin else []
    )

    selected_site_id = None

    if is_admin:
        all_site_ids = [site.id for site in sites]
        requested_site_id = request.args.get("site_id", type=int)

        if requested_site_id in all_site_ids:
            selected_site_id = requested_site_id
            site_ids = [requested_site_id]
        else:
            site_ids = all_site_ids
    else:
        site_ids = [current_user.site_id] if current_user.site_id else []

    total_received = Decimal("0")
    total_used = Decimal("0")
    current_stock = Decimal("0")
    total_entries = 0

    period_received = Decimal("0")
    period_used = Decimal("0")
    period_trips = Decimal("0")
    period_tonnage = Decimal("0")

    hsd_rows = []
    vehicle_rows = []

    if site_ids:
        total_received = (
            db.session.query(func.coalesce(func.sum(DailyHSD.received_hsd), 0))
            .filter(DailyHSD.site_id.in_(site_ids))
            .scalar()
        ) or Decimal("0")

        total_used = (
            db.session.query(func.coalesce(func.sum(DailyHSD.used_hsd), 0))
            .filter(DailyHSD.site_id.in_(site_ids))
            .scalar()
        ) or Decimal("0")

        total_entries = VehicleEntry.query.filter(
            VehicleEntry.site_id.in_(site_ids)
        ).count()

        for site_id in site_ids:
            latest_stock = (
                DailyHSD.query.filter_by(site_id=site_id)
                .order_by(DailyHSD.entry_date.desc(), DailyHSD.id.desc())
                .first()
            )
            if latest_stock:
                current_stock += latest_stock.balance_hsd or Decimal("0")

        hsd_rows = DailyHSD.query.filter(
            DailyHSD.site_id.in_(site_ids),
            DailyHSD.entry_date >= period_start,
            DailyHSD.entry_date <= today
        ).order_by(DailyHSD.entry_date).all()

        vehicle_rows = VehicleEntry.query.filter(
            VehicleEntry.site_id.in_(site_ids),
            VehicleEntry.entry_date >= period_start,
            VehicleEntry.entry_date <= today
        ).order_by(VehicleEntry.entry_date, VehicleEntry.id).all()

    # Last 30 days diesel totals
    daily_data = {}

    for i in range(30):
        day = period_start + timedelta(days=i)
        daily_data[day.isoformat()] = {
            "received": 0.0,
            "used": 0.0,
            "trips": 0.0,
            "tonnage": 0.0,
        }

    for row in hsd_rows:
        key = row.entry_date.isoformat()
        daily_data[key]["received"] += float(row.received_hsd or 0)
        daily_data[key]["used"] += float(row.used_hsd or 0)

        period_received += row.received_hsd or Decimal("0")
        period_used += row.used_hsd or Decimal("0")

    # Vehicle category and breakdown analytics
    category_data = {}
    breakdown_keywords = (
        "breakdown", "break down", "not working", "repair",
        "puncture", "engine problem", "starting problem",
        "out of order", "under maintenance"
    )

    breakdown_entries = []
    active_entries = 0

    for row in vehicle_rows:
        key = row.entry_date.isoformat()
        category = (row.vehicle_no or "Others").strip().upper()
        remarks = (row.remarks or "").lower()

        is_breakdown = any(word in remarks for word in breakdown_keywords)

        if is_breakdown:
            breakdown_entries.append(row)
        else:
            active_entries += 1

        if category not in category_data:
            category_data[category] = {
                "entries": 0,
                "breakdowns": 0,
                "hsd": 0.0,
                "trips": 0.0,
                "tonnage": 0.0,
            }

        item = category_data[category]
        item["entries"] += 1
        item["breakdowns"] += int(is_breakdown)
        item["hsd"] += float(row.hsd or 0)
        item["trips"] += float(row.trips or 0)
        item["tonnage"] += float(row.tonnage or 0)

        daily_data[key]["trips"] += float(row.trips or 0)
        daily_data[key]["tonnage"] += float(row.tonnage or 0)

        period_trips += row.trips or Decimal("0")
        period_tonnage += row.tonnage or Decimal("0")

    chart_data = {
        "dates": list(daily_data.keys()),
        "received": [v["received"] for v in daily_data.values()],
        "used": [v["used"] for v in daily_data.values()],
        "trips": [v["trips"] for v in daily_data.values()],
        "tonnage": [v["tonnage"] for v in daily_data.values()],
        "categories": list(category_data.keys()),
        "category_hsd": [v["hsd"] for v in category_data.values()],
        "category_trips": [v["trips"] for v in category_data.values()],
        "category_tonnage": [v["tonnage"] for v in category_data.values()],
    }

    vehicle_stats = [
        {"name": name, **values}
        for name, values in sorted(
            category_data.items(),
            key=lambda item: item[1]["hsd"],
            reverse=True
        )
    ]

    recent_breakdowns = sorted(
        breakdown_entries,
        key=lambda row: (row.entry_date, row.id),
        reverse=True
    )[:10]

    stats = {
        "total_received": total_received,
        "total_used": total_used,
        "current_stock": current_stock,
        "total_entries": total_entries,
        "period_received": period_received,
        "period_used": period_used,
        "period_trips": period_trips,
        "period_tonnage": period_tonnage,
        "period_entries": len(vehicle_rows),
        "active_entries": active_entries,
        "breakdown_entries": len(breakdown_entries),
        "breakdown_rate": (
            round(len(breakdown_entries) * 100 / len(vehicle_rows), 1)
            if vehicle_rows else 0
        ),
    }

    return render_template(
        "dashboard.html",
        sites=sites,
        stats=stats,
        chart_data=chart_data,
        vehicle_stats=vehicle_stats,
        recent_breakdowns=recent_breakdowns,
        selected_site_id=selected_site_id,
        period_start=period_start,
        period_end=today,
    )

# --------------------------------------------------
# SUPERSET EMBEDDED ANALYTICS
# --------------------------------------------------

@bp.get("/superset/guest-token")
@admin_required
def superset_guest_token():
    superset_url = os.environ.get("SUPERSET_URL", "").rstrip("/")
    guest_token_url = os.environ.get("SUPERSET_GUEST_TOKEN_URL")
    dashboard_id = os.environ.get("SUPERSET_DASHBOARD_ID")
    username = os.environ.get("SUPERSET_USERNAME")
    password = os.environ.get("SUPERSET_PASSWORD")

    if not all([
        superset_url,
        guest_token_url,
        dashboard_id,
        username,
        password
    ]):
        return jsonify({
            "error": "Superset configuration is incomplete"
        }), 500

    try:
        session = requests.Session()

        login_response = session.post(
            f"{superset_url}/api/v1/security/login",
            json={
                "username": username,
                "password": password,
                "provider": "db",
                "refresh": True,
            },
            timeout=15,
        )
        login_response.raise_for_status()

        access_token = login_response.json()["access_token"]

        csrf_response = session.get(
            f"{superset_url}/api/v1/security/csrf_token/",
            headers={
                "Authorization": f"Bearer {access_token}"
            },
            timeout=15,
        )
        csrf_response.raise_for_status()

        csrf_token = csrf_response.json()["result"]

        headers = {
            "Authorization": f"Bearer {access_token}",
            "X-CSRFToken": csrf_token,
            "Referer": f"{superset_url}/",
            "Content-Type": "application/json",
        }

        token_response = session.post(
            guest_token_url,
            headers=headers,
            json={
                "resources": [
                    {
                        "type": "dashboard",
                        "id": dashboard_id
                    }
                ],
                "rls": [],
                "user": {
                    "username": str(current_user.username),
                },
            },
            timeout=15,
        )
        token_response.raise_for_status()

        return jsonify({
            "token": token_response.json()["token"]
        })

    except requests.RequestException:
        return jsonify({
            "error": "Unable to connect to Superset"
        }), 502

    except (KeyError, ValueError):
        return jsonify({
            "error": "Invalid response from Superset"
        }), 502


# --------------------------------------------------
# SITE MANAGEMENT
# --------------------------------------------------

@bp.route("/admin/sites", methods=["GET", "POST"])
@admin_required
def sites():

    if request.method == "POST":
        name = request.form["name"].strip()
        code = request.form["code"].strip().upper()

        existing = Site.query.filter(
            (Site.name == name) | (Site.code == code)
        ).first()

        if existing:
            flash("Site name or code already exists.", "warning")
        else:
            db.session.add(Site(name=name, code=code))
            db.session.commit()
            flash("Site created.", "success")

        return redirect(url_for("auth.sites"))

    return render_template(
        "sites.html",
        sites=Site.query.order_by(Site.name).all()
    )


# --------------------------------------------------
# USER MANAGEMENT
# --------------------------------------------------

@bp.route("/admin/users", methods=["GET", "POST"])
@admin_required
def users():

    if request.method == "POST":
        username = request.form["username"].strip()
        site_id = request.form.get("site_id", type=int)

        if User.query.filter_by(username=username).first():
            flash("Username already exists.", "warning")

        elif not Site.query.filter_by(
            id=site_id,
            active=True
        ).first():
            flash("Select a valid active site.", "danger")

        else:
            user = User(
                username=username,
                full_name=request.form["full_name"].strip(),
                role="site_manager",
                site_id=site_id,
                password_hash=generate_password_hash(
                    request.form["password"]
                )
            )

            db.session.add(user)
            db.session.commit()

            flash("Site Manager created.", "success")

        return redirect(url_for("auth.users"))

    return render_template(
        "users.html",
        users=User.query.order_by(User.id.desc()).all(),
        sites=Site.query.filter_by(active=True).all()
    )


# --------------------------------------------------
# DELETE INDIVIDUAL VEHICLE ENTRY
# --------------------------------------------------

@bp.route("/entries/<int:vehicle_id>/delete", methods=["POST"])
@login_required
def delete_vehicle_entry(vehicle_id):

    sid = assigned_site_id()

    vehicle = VehicleEntry.query.filter_by(
        id=vehicle_id,
        site_id=sid
    ).first_or_404()

    entry_date = vehicle.entry_date

    try:
        VehicleEntry.query.filter_by(
            id=vehicle_id,
            site_id=sid
        ).delete(synchronize_session=False)

        stock = DailyHSD.query.filter_by(
            site_id=sid,
            entry_date=entry_date
        ).first()

        if stock:
            total_used = db.session.query(
                func.coalesce(func.sum(VehicleEntry.hsd), 0)
            ).filter_by(
                site_id=sid,
                entry_date=entry_date
            ).scalar()

            stock.used_hsd = total_used
            stock.balance_hsd = (
                stock.opening_hsd
                + stock.received_hsd
                - total_used
            )

        db.session.commit()

        flash("Vehicle entry permanently deleted.", "success")

    except Exception:
        db.session.rollback()
        raise

    return redirect(
        url_for(
            "auth.entries",
            site_id=sid if current_user.role == "admin" else None,
            date=entry_date.isoformat()
        )
    )


# --------------------------------------------------
# DAILY OPERATIONS
# --------------------------------------------------

@bp.route("/entries", methods=["GET", "POST"])
@login_required
def entries():

    sid, error_response = site_context()

    if error_response:
        return error_response

    if request.method == "POST":
        try:
            d = date.fromisoformat(request.form["entry_date"])

            vehicle_numbers = request.form.getlist("vehicle_no")
            hsd_values = request.form.getlist("hsd")
            smr_values = request.form.getlist("smr")
            cmr_values = request.form.getlist("cmr")
            hrs_values = request.form.getlist("hrs_klm")
            trips_values = request.form.getlist("trips")
            tonnage_values = request.form.getlist("tonnage")
            remarks_values = request.form.getlist("remarks")

            vehicles = []
            total_hsd = Decimal("0")

            for i, vehicle_no in enumerate(vehicle_numbers):

                vno = vehicle_no.strip()

                if not vno:
                    continue

                hsd = Decimal(hsd_values[i] or "0")
                trips = Decimal(trips_values[i] or "0")
                tonnage = Decimal(tonnage_values[i] or "0")

                if min(hsd, trips, tonnage) < 0:
                    raise ValueError(
                        "Negative quantities are not allowed."
                    )

                vehicles.append(
                    VehicleEntry(
                        site_id=sid,
                        entry_date=d,
                        vehicle_no=vno.upper(),
                        hsd=hsd,
                        smr=smr_values[i].strip(),
                        cmr=cmr_values[i].strip(),
                        hrs_klm=hrs_values[i].strip(),
                        trips=trips,
                        tonnage=tonnage,
                        remarks=remarks_values[i].strip(),
                        created_by=current_user.id
                    )
                )

                total_hsd += hsd

            opening = Decimal(
                request.form.get("opening_hsd") or "0"
            )

            received = Decimal(
                request.form.get("received_hsd") or "0"
            )

            if min(opening, received) < 0 or not vehicles:
                raise ValueError(
                    "Enter valid HSD values and at least one vehicle."
                )

            balance = opening + received - total_hsd

            if balance < 0:
                raise ValueError(
                    "Used HSD exceeds available stock."
                )

            stock = DailyHSD.query.filter_by(
                site_id=sid,
                entry_date=d
            ).first()

            if stock:
                stock.opening_hsd = opening
                stock.received_hsd = received
                stock.used_hsd = total_hsd
                stock.balance_hsd = balance

                VehicleEntry.query.filter_by(
                    site_id=sid,
                    entry_date=d
                ).delete(synchronize_session=False)

                message = "Daily report updated successfully."

            else:
                stock = DailyHSD(
                    site_id=sid,
                    entry_date=d,
                    opening_hsd=opening,
                    received_hsd=received,
                    used_hsd=total_hsd,
                    balance_hsd=balance,
                    created_by=current_user.id
                )

                db.session.add(stock)

                message = "Daily report saved successfully."

            db.session.add_all(vehicles)
            db.session.commit()

            flash(message, "success")

            return redirect(
                url_for(
                    "auth.entries",
                    site_id=sid if current_user.role == "admin" else None,
                    date=d.isoformat()
                )
            )

        except (
            ValueError,
            InvalidOperation,
            KeyError,
            IndexError
        ) as exc:

            db.session.rollback()
            flash(str(exc), "danger")

    selected_date = (
        request.args.get("date")
        or date.today().isoformat()
    )

    try:
        selected_day = date.fromisoformat(selected_date)

    except ValueError:
        selected_day = date.today()
        selected_date = selected_day.isoformat()

    stock = DailyHSD.query.filter_by(
        site_id=sid,
        entry_date=selected_day
    ).first()

    saved_vehicles = VehicleEntry.query.filter_by(
        site_id=sid,
        entry_date=selected_day
    ).order_by(
        VehicleEntry.id
    ).all()

    recent = DailyHSD.query.filter_by(
        site_id=sid
    ).order_by(
        DailyHSD.entry_date.desc()
    ).limit(20).all()

    recent_vehicles = VehicleEntry.query.filter_by(
        site_id=sid
    ).order_by(
        VehicleEntry.entry_date.desc(),
        VehicleEntry.id.desc()
    ).limit(100).all()

    site = db.session.get(Site, sid)

    previous_stock = DailyHSD.query.filter(
        DailyHSD.site_id == sid,
        DailyHSD.entry_date < selected_day
    ).order_by(
        DailyHSD.entry_date.desc()
    ).first()

    suggested_opening = (
        previous_stock.balance_hsd
        if previous_stock
        else Decimal("0")
    )

    return render_template(
        "entries.html",
        site=site,
        recent=recent,
        recent_vehicles=recent_vehicles,
        today=date.today().isoformat(),
        selected_date=selected_date,
        stock=stock,
        saved_vehicles=saved_vehicles,
        suggested_opening=suggested_opening
    )


# --------------------------------------------------
# DAILY OPERATIONS PRINT
# --------------------------------------------------

@bp.route("/entries/print")
@login_required
def print_entries():

    sid, error_response = site_context()

    if error_response:
        return error_response

    try:
        selected_day = date.fromisoformat(
            request.args.get("date", "")
        )
    except (ValueError, TypeError):
        abort(400)

    stock = DailyHSD.query.filter_by(
        site_id=sid,
        entry_date=selected_day
    ).first()

    if not stock:
        return "No records found for this date.", 404

    vehicles = VehicleEntry.query.filter_by(
        site_id=sid,
        entry_date=selected_day
    ).order_by(
        VehicleEntry.id
    ).all()

    site = db.session.get(Site, sid)

    total_hsd = sum(
        (v.hsd for v in vehicles),
        Decimal("0")
    )

    total_trips = sum(
        (v.trips for v in vehicles),
        Decimal("0")
    )

    total_tonnage = sum(
        (v.tonnage for v in vehicles),
        Decimal("0")
    )

    return render_template(
        "print_entries.html",
        site=site,
        stock=stock,
        vehicles=vehicles,
        selected_date=selected_day,
        total_hsd=total_hsd,
        total_trips=total_trips,
        total_tonnage=total_tonnage
    )


# --------------------------------------------------
# DAILY OPERATIONS EXCEL EXPORT
# --------------------------------------------------

@bp.route("/entries/export")
@login_required
def export_entries():

    sid, error_response = site_context()

    if error_response:
        return error_response

    try:
        selected_day = date.fromisoformat(
            request.args.get("date", "")
        )
    except (ValueError, TypeError):
        abort(400)

    stock = DailyHSD.query.filter_by(
        site_id=sid,
        entry_date=selected_day
    ).first()

    if not stock:
        return "No records found for this date.", 404

    vehicles = VehicleEntry.query.filter_by(
        site_id=sid,
        entry_date=selected_day
    ).order_by(
        VehicleEntry.id
    ).all()

    site = db.session.get(Site, sid)

    total_hsd = sum(
        (v.hsd for v in vehicles),
        Decimal("0")
    )

    total_trips = sum(
        (v.trips for v in vehicles),
        Decimal("0")
    )

    total_tonnage = sum(
        (v.tonnage for v in vehicles),
        Decimal("0")
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "Daily Operations"

    ws.merge_cells("A1:J1")
    ws["A1"] = "M.S.R PROJECT AND MINERALS"
    ws["A1"].font = Font(size=16, bold=True)
    ws["A1"].alignment = Alignment(horizontal="center")

    ws.merge_cells("A2:J2")
    ws["A2"] = "DAILY WORKING REPORT"
    ws["A2"].font = Font(size=13, bold=True)
    ws["A2"].alignment = Alignment(horizontal="center")

    ws.append([])
    ws.append(["Site", site.name])
    ws.append(["Date", selected_day.strftime("%d-%m-%Y")])
    ws.append(["Opening HSD (L)", float(stock.opening_hsd)])
    ws.append(["Received HSD (L)", float(stock.received_hsd)])
    ws.append(["Used HSD (L)", float(stock.used_hsd)])
    ws.append(["Closing Balance (L)", float(stock.balance_hsd)])
    ws.append([])

    headers = [
        "S.No",
        "Vehicle No",
        "HSD (L)",
        "SMR",
        "CMR",
        "HRS/KM",
        "Trips",
        "Tonnage",
        "Remarks",
        "Date"
    ]

    ws.append(headers)
    header_row = ws.max_row

    for cell in ws[header_row]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill(
            "solid",
            fgColor="176B60"
        )
        cell.alignment = Alignment(
            horizontal="center",
            vertical="center"
        )

    for index, vehicle in enumerate(vehicles, start=1):
        ws.append([
            index,
            vehicle.vehicle_no,
            float(vehicle.hsd or 0),
            vehicle.smr or "",
            vehicle.cmr or "",
            vehicle.hrs_klm or "",
            float(vehicle.trips or 0),
            float(vehicle.tonnage or 0),
            vehicle.remarks or "",
            selected_day.strftime("%d-%m-%Y")
        ])

    ws.append([
        "",
        "TOTAL",
        float(total_hsd),
        "",
        "",
        "",
        float(total_trips),
        float(total_tonnage),
        "",
        ""
    ])

    total_row = ws.max_row

    for cell in ws[total_row]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill(
            "solid",
            fgColor="FFF2CC"
        )

    thin = Side(style="thin", color="B7C9C2")

    for row in ws.iter_rows(
        min_row=header_row,
        max_row=ws.max_row,
        min_col=1,
        max_col=10
    ):
        for cell in row:
            cell.border = Border(
                left=thin,
                right=thin,
                top=thin,
                bottom=thin
            )

    widths = [
        8, 18, 14, 16, 16,
        16, 12, 14, 28, 16
    ]

    for index, width in enumerate(widths, start=1):
        ws.column_dimensions[
            get_column_letter(index)
        ].width = width

    ws.freeze_panes = f"A{header_row + 1}"
    ws.auto_filter.ref = f"A{header_row}:J{total_row}"

    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"1:{header_row}"

    output = BytesIO()
    wb.save(output)
    output.seek(0)

    filename = (
        f"Daily_Report_{site.code}_"
        f"{selected_day.isoformat()}.xlsx"
    )

    return send_file(
        output,
        as_attachment=True,
        download_name=filename,
        mimetype=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        )
    )


# --------------------------------------------------
# HSD STOCK LEDGER
# --------------------------------------------------

@bp.route("/stock-ledger")
@login_required
def stock_ledger():

    sid, error_response = site_context()

    if error_response:
        return error_response

    today = date.today()
    first_day = today.replace(day=1)

    from_value = request.args.get(
        "from_date", first_day.isoformat()
    )

    to_value = request.args.get(
        "to_date", today.isoformat()
    )

    try:
        from_date = date.fromisoformat(from_value)
        to_date = date.fromisoformat(to_value)

        if from_date > to_date:
            raise ValueError(
                "From date cannot be after To date."
            )

    except (ValueError, TypeError):
        flash("Please select a valid date range.", "danger")
        return redirect(url_for("auth.stock_ledger"))

    site = db.session.get(Site, sid)

    records = DailyHSD.query.filter(
        DailyHSD.site_id == sid,
        DailyHSD.entry_date >= from_date,
        DailyHSD.entry_date <= to_date
    ).order_by(
        DailyHSD.entry_date.asc()
    ).all()

    previous_stock = DailyHSD.query.filter(
        DailyHSD.site_id == sid,
        DailyHSD.entry_date < from_date
    ).order_by(
        DailyHSD.entry_date.desc()
    ).first()

    if previous_stock:
        opening_balance = (
            previous_stock.balance_hsd or Decimal("0")
        )
    elif records:
        opening_balance = (
            records[0].opening_hsd or Decimal("0")
        )
    else:
        opening_balance = Decimal("0")

    total_received = sum(
        (row.received_hsd or Decimal("0") for row in records),
        Decimal("0")
    )

    total_used = sum(
        (row.used_hsd or Decimal("0") for row in records),
        Decimal("0")
    )

    closing_balance = (
        records[-1].balance_hsd or Decimal("0")
        if records else opening_balance
    )

    return render_template(
        "stock_ledger.html",
        site=site,
        records=records,
        from_date=from_value,
        to_date=to_value,
        total_received=total_received,
        total_used=total_used,
        opening_balance=opening_balance,
        closing_balance=closing_balance
    )


# --------------------------------------------------
# HSD STOCK LEDGER PRINT
# --------------------------------------------------

@bp.route("/stock-ledger/print")
@login_required
def stock_ledger_print():

    sid, error_response = site_context()

    if error_response:
        return error_response

    try:
        from_date = date.fromisoformat(
            request.args.get("from_date", "")
        )

        to_date = date.fromisoformat(
            request.args.get("to_date", "")
        )

        if from_date > to_date:
            abort(400)

    except (ValueError, TypeError):
        abort(400)

    site = db.session.get(Site, sid)

    records = DailyHSD.query.filter(
        DailyHSD.site_id == sid,
        DailyHSD.entry_date >= from_date,
        DailyHSD.entry_date <= to_date
    ).order_by(
        DailyHSD.entry_date.asc()
    ).all()

    previous_stock = DailyHSD.query.filter(
        DailyHSD.site_id == sid,
        DailyHSD.entry_date < from_date
    ).order_by(
        DailyHSD.entry_date.desc()
    ).first()

    if previous_stock:
        opening_balance = (
            previous_stock.balance_hsd or Decimal("0")
        )
    elif records:
        opening_balance = (
            records[0].opening_hsd or Decimal("0")
        )
    else:
        opening_balance = Decimal("0")

    total_received = sum(
        (row.received_hsd or Decimal("0") for row in records),
        Decimal("0")
    )

    total_used = sum(
        (row.used_hsd or Decimal("0") for row in records),
        Decimal("0")
    )

    closing_balance = (
        records[-1].balance_hsd or Decimal("0")
        if records else opening_balance
    )

    return render_template(
        "print_stock_ledger.html",
        site=site,
        records=records,
        from_date=from_date,
        to_date=to_date,
        total_received=total_received,
        total_used=total_used,
        opening_balance=opening_balance,
        closing_balance=closing_balance,
        generated_at=datetime.now().strftime(
            "%d-%m-%Y %I:%M %p"
        )
    )


# --------------------------------------------------
# HSD STOCK LEDGER EXCEL EXPORT
# --------------------------------------------------

@bp.route("/stock-ledger/export")
@login_required
def export_stock_ledger():

    sid, error_response = site_context()

    if error_response:
        return error_response

    try:
        from_date = date.fromisoformat(
            request.args.get("from_date", "")
        )

        to_date = date.fromisoformat(
            request.args.get("to_date", "")
        )

        if from_date > to_date:
            abort(400)

    except (ValueError, TypeError):
        abort(400)

    site = db.session.get(Site, sid)

    records = DailyHSD.query.filter(
        DailyHSD.site_id == sid,
        DailyHSD.entry_date >= from_date,
        DailyHSD.entry_date <= to_date
    ).order_by(
        DailyHSD.entry_date.asc()
    ).all()

    if not records:
        flash(
            "No stock records found for Excel export.",
            "warning"
        )

        return redirect(url_for(
            "auth.stock_ledger",
            site_id=(
                sid if current_user.role == "admin" else None
            ),
            from_date=from_date.isoformat(),
            to_date=to_date.isoformat()
        ))

    previous_stock = DailyHSD.query.filter(
        DailyHSD.site_id == sid,
        DailyHSD.entry_date < from_date
    ).order_by(
        DailyHSD.entry_date.desc()
    ).first()

    if previous_stock:
        opening_balance = (
            previous_stock.balance_hsd or Decimal("0")
        )
    else:
        opening_balance = (
            records[0].opening_hsd or Decimal("0")
        )

    total_received = sum(
        (row.received_hsd or Decimal("0") for row in records),
        Decimal("0")
    )

    total_used = sum(
        (row.used_hsd or Decimal("0") for row in records),
        Decimal("0")
    )

    closing_balance = (
        records[-1].balance_hsd or Decimal("0")
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "HSD Stock Ledger"

    ws.merge_cells("A1:F1")
    ws["A1"] = "M.S.R PROJECT AND MINERALS"
    ws["A1"].font = Font(size=16, bold=True)
    ws["A1"].alignment = Alignment(horizontal="center")

    ws.merge_cells("A2:F2")
    ws["A2"] = "HSD STOCK LEDGER"
    ws["A2"].font = Font(size=13, bold=True)
    ws["A2"].alignment = Alignment(horizontal="center")

    ws.append([])
    ws.append(["Site", site.name])
    ws.append(["From Date", from_date.strftime("%d-%m-%Y")])
    ws.append(["To Date", to_date.strftime("%d-%m-%Y")])
    ws.append([
        "Generated",
        datetime.now().strftime("%d-%m-%Y %I:%M %p")
    ])
    ws.append([])

    ws.append([
        "Opening HSD", float(opening_balance),
        "Total Received", float(total_received),
        "Total Used", float(total_used)
    ])

    ws.append([
        "Closing Balance", float(closing_balance)
    ])

    ws.append([])

    headers = [
        "S.No",
        "Date",
        "Opening HSD (L)",
        "Received HSD (L)",
        "Used HSD (L)",
        "Closing HSD (L)"
    ]

    ws.append(headers)
    header_row = ws.max_row

    for cell in ws[header_row]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill(
            "solid",
            fgColor="176B60"
        )
        cell.alignment = Alignment(horizontal="center")

    for index, row in enumerate(records, start=1):
        ws.append([
            index,
            row.entry_date.strftime("%d-%m-%Y"),
            float(row.opening_hsd or 0),
            float(row.received_hsd or 0),
            float(row.used_hsd or 0),
            float(row.balance_hsd or 0)
        ])

    thin = Side(style="thin", color="B7C9C2")

    for row in ws.iter_rows(
        min_row=header_row,
        max_row=ws.max_row,
        min_col=1,
        max_col=6
    ):
        for cell in row:
            cell.border = Border(
                left=thin,
                right=thin,
                top=thin,
                bottom=thin
            )

    widths = [10, 16, 20, 20, 18, 20]

    for index, width in enumerate(widths, start=1):
        ws.column_dimensions[
            get_column_letter(index)
        ].width = width

    ws.freeze_panes = f"A{header_row + 1}"
    ws.auto_filter.ref = f"A{header_row}:F{ws.max_row}"

    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"1:{header_row}"

    output = BytesIO()
    wb.save(output)
    output.seek(0)

    filename = (
        f"HSD_Stock_Ledger_{site.code}_"
        f"{from_date.isoformat()}_{to_date.isoformat()}.xlsx"
    )

    return send_file(
        output,
        as_attachment=True,
        download_name=filename,
        mimetype=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        )
    )



# --------------------------------------------------
# PLANT & MACHINERY ASSET REGISTER
# --------------------------------------------------

@bp.get("/plant-machinery")
@login_required
def plant_machinery():
    query = PlantMachinery.query

    if current_user.role != "admin":
        if not current_user.site_id:
            abort(403)
        query = query.filter(
            PlantMachinery.site_id == current_user.site_id
        )

    search = request.args.get("search", "").strip()
    machine_type = request.args.get("machine_type", "").strip()
    status = request.args.get("status", "").strip()

    if search:
        pattern = f"%{search}%"
        query = query.filter(
            db.or_(
                PlantMachinery.source_sno.cast(db.String).ilike(pattern),
                PlantMachinery.machine_type.ilike(pattern),
                PlantMachinery.model_description.ilike(pattern),
                PlantMachinery.serial_registration_no.ilike(pattern),
                PlantMachinery.site_name.ilike(pattern),
                PlantMachinery.make_manufacturer.ilike(pattern),
            )
        )

    if machine_type:
        query = query.filter(
            PlantMachinery.machine_type == machine_type
        )

    if status:
        query = query.filter(
            PlantMachinery.operational_status == status
        )

    machine_types = [
        row[0] for row in
        db.session.query(PlantMachinery.machine_type)
        .filter(PlantMachinery.machine_type.isnot(None))
        .distinct()
        .order_by(PlantMachinery.machine_type)
        .all()
    ]

    statuses = ["Working", "Idle", "Breakdown"]

    page = request.args.get("page", 1, type=int)
    pagination = query.order_by(
        PlantMachinery.source_sno
    ).paginate(
        page=page,
        per_page=25,
        error_out=False
    )

    return render_template(
        "plant_machinery.html",
        assets=pagination.items,
        pagination=pagination,
        machine_types=machine_types,
        statuses=statuses,
        search=search,
        selected_type=machine_type,
        selected_status=status,
        total_assets=query.count()
    )


# --------------------------------------------------
# PLANT & MACHINERY OVERVIEW DASHBOARD
# --------------------------------------------------

def _plant_overview_data(query):
    assets = query.order_by(PlantMachinery.source_sno).all()
    today = date.today()
    warning_date = today + timedelta(days=7)

    status_counts = {
        "Working": 0,
        "Idle": 0,
        "Breakdown": 0,
        "Not Specified": 0,
    }
    site_groups = {}
    make_groups = {}
    type_groups = {}
    insurance_counts = {
        "Expired": 0,
        "Expiring Soon": 0,
        "Valid": 0,
        "Missing Date": 0,
    }
    insurance_alerts = []

    for asset in assets:
        site_id = asset.site_id
        site_name = (
            asset.site.name if asset.site
            else (asset.site_name or "Unassigned")
        )

        if site_id not in site_groups:
            site_groups[site_id] = {
                "site_id": site_id,
                "name": site_name,
                "total": 0,
                "Working": 0,
                "Idle": 0,
                "Breakdown": 0,
                "Not Specified": 0,
            }

        site_groups[site_id]["total"] += 1

        raw_status = (asset.operational_status or "").strip().casefold()
        status = {
            "working": "Working",
            "idle": "Idle",
            "breakdown": "Breakdown",
        }.get(raw_status, "Not Specified")

        status_counts[status] += 1
        site_groups[site_id][status] += 1

        make = (asset.make_manufacturer or "").strip()
        if make:
            key = make.casefold()
            if key not in make_groups:
                make_groups[key] = {"label": make, "count": 0}
            make_groups[key]["count"] += 1

        machine_type = (asset.machine_type or "").strip()
        if machine_type:
            key = machine_type.casefold()
            if key not in type_groups:
                type_groups[key] = {"label": machine_type, "count": 0}
            type_groups[key]["count"] += 1

        insurance_text = (asset.insurance or "").strip()
        expiry_date = None

        if insurance_text:
            try:
                expiry_date = datetime.strptime(
                    insurance_text, "%d-%b-%y"
                ).date()
            except ValueError:
                expiry_date = None

        if expiry_date is None:
            insurance_status = "Missing Date"
        elif expiry_date < today:
            insurance_status = "Expired"
        elif expiry_date <= warning_date:
            insurance_status = "Expiring Soon"
        else:
            insurance_status = "Valid"

        insurance_counts[insurance_status] += 1

        if insurance_status in ("Expired", "Expiring Soon", "Missing Date"):
            insurance_alerts.append({
                "asset_id": asset.asset_id,
                "source_sno": asset.source_sno,
                "site_name": site_name,
                "machine_type": asset.machine_type or "—",
                "registration": asset.serial_registration_no or "—",
                "make": asset.make_manufacturer or "—",
                "insurance": insurance_text or "Missing",
                "insurance_status": insurance_status,
                "expiry_date": expiry_date,
            })

    site_rows = sorted(
        site_groups.values(),
        key=lambda item: item["total"],
        reverse=True
    )

    make_rows = sorted(
        make_groups.values(),
        key=lambda item: item["count"],
        reverse=True
    )[:12]

    type_rows = sorted(
        type_groups.values(),
        key=lambda item: item["count"],
        reverse=True
    )

    insurance_alerts.sort(
        key=lambda item: (
            {"Expired": 0, "Expiring Soon": 1, "Missing Date": 2}[
                item["insurance_status"]
            ],
            item["expiry_date"] or date.max
        )
    )

    return {
        "total_assets": len(assets),
        "working": status_counts["Working"],
        "idle": status_counts["Idle"],
        "breakdown": status_counts["Breakdown"],
        "unspecified": status_counts["Not Specified"],
        "sites_covered": len(site_groups),
        "status_counts": status_counts,
        "site_rows": site_rows,
        "make_rows": make_rows,
        "type_rows": type_rows,
        "insurance_counts": insurance_counts,
        "insurance_alerts": insurance_alerts,
        "today": today,
        "warning_date": warning_date,
    }


@bp.get("/plant-machinery/overview")
@login_required
def plant_machinery_overview():
    query = PlantMachinery.query
    selected_site = None

    if current_user.role != "admin":
        if not current_user.site_id:
            abort(403)
        query = query.filter(
            PlantMachinery.site_id == current_user.site_id
        )

    data = _plant_overview_data(query)

    return render_template(
        "plant_machinery_overview.html",
        data=data,
        selected_site=selected_site,
    )


@bp.get("/plant-machinery/site/<int:site_id>")
@login_required
def plant_machinery_site_overview(site_id):
    selected_site = db.session.get(Site, site_id)

    if selected_site is None:
        abort(404)

    if current_user.role != "admin":
        if not current_user.site_id or current_user.site_id != site_id:
            abort(403)

    query = PlantMachinery.query.filter(
        PlantMachinery.site_id == site_id
    )

    data = _plant_overview_data(query)

    return render_template(
        "plant_machinery_overview.html",
        data=data,
        selected_site=selected_site,
    )
