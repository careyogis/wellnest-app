# Copyright (c) 2026, CareYogi and contributors
# For license information, please see license.txt

from datetime import timedelta
import frappe
from frappe.utils import getdate, nowdate, flt


def get_preceding_week_dates(reference_date=None):
    """
    Returns (start_date, end_date) representing the preceding week's
    Monday and Sunday.
    """
    ref = getdate(reference_date or nowdate())
    # Monday of the current week: ref - timedelta(days=ref.weekday())
    # Preceding Monday: - 7 days
    current_monday = ref - timedelta(days=ref.weekday())
    prev_monday = current_monday - timedelta(days=7)
    prev_sunday = prev_monday + timedelta(days=6)
    return prev_monday.strftime("%Y-%m-%d"), prev_sunday.strftime("%Y-%m-%d")



def get_eligible_appointments(practitioner=None, start_date=None, end_date=None):
    """
    Queries appointments eligible for doctor payout.

    Eligible criteria:
    - status == 'Completed'
    - consultation_type == 'Online'
    - payment_status == 'Paid' OR is_first_free_consultation == 1
    - payout_status is 'Accrued' (or empty/None)
    - practitioner_payout is not set
    """
    conditions = [
        "(payout_status = 'Accrued' OR payout_status IS NULL OR payout_status = '')",
        "(practitioner_payout IS NULL OR practitioner_payout = '')",
        "status = 'Completed'",
        "consultation_type = 'Online'",
        "(payment_status = 'Paid' OR is_first_free_consultation = 1)",
    ]

    params = {}

    if start_date:
        conditions.append("scheduled_time >= %(start_date)s")
        params["start_date"] = f"{start_date} 00:00:00"

    if end_date:
        conditions.append("scheduled_time <= %(end_date)s")
        params["end_date"] = f"{end_date} 23:59:59"

    if practitioner:
        conditions.append("practitioner = %(practitioner)s")
        params["practitioner"] = practitioner

    where_clause = " AND ".join(conditions)

    query = f"""
        SELECT
            name, practitioner, patient, scheduled_time,
            consultation_fee, practitioner_payout_rate
        FROM `tabPatient Appointment`
        WHERE {where_clause}
        ORDER BY scheduled_time ASC
    """

    return frappe.db.sql(query, params, as_dict=True)


def create_payout_for_practitioner(practitioner, start_date=None, end_date=None, appointments=None):
    """
    Creates a draft Practitioner Payout document for a doctor for the given period.
    When start_date or end_date is omitted, derives cycle dates from appointments.
    """
    if appointments is None:
        appointments = get_eligible_appointments(
            practitioner=practitioner,
            start_date=start_date,
            end_date=end_date,
        )

    if not appointments:
        return None

    appt_dates = [getdate(appt.scheduled_time) for appt in appointments if appt.get("scheduled_time")]
    fallback_date = getdate(end_date or nowdate())
    cycle_start_date = getdate(start_date) if start_date else (min(appt_dates) if appt_dates else fallback_date)
    cycle_end_date = getdate(end_date) if end_date else (max(appt_dates) if appt_dates else cycle_start_date)
    if cycle_end_date < cycle_start_date:
        cycle_end_date = cycle_start_date

    online_charge = flt(frappe.db.get_value("Practitioner", practitioner, "online_charge") or 0.0)

    items = []
    appointments_with_rate = []
    appointments_without_rate = []
    for appt in appointments:
        existing_rate = flt(appt.practitioner_payout_rate)
        rate = existing_rate if existing_rate > 0 else online_charge

        items.append(
            {
                "patient_appointment": appt.name,
                "payout_rate": rate,
            }
        )
        if existing_rate > 0:
            appointments_with_rate.append(appt.name)
        else:
            appointments_without_rate.append(appt.name)

    payout = frappe.get_doc(
        {
            "doctype": "Practitioner Payout",
            "practitioner": practitioner,
            "cycle_start_date": cycle_start_date.strftime("%Y-%m-%d"),
            "cycle_end_date": cycle_end_date.strftime("%Y-%m-%d"),
            "status": "Draft",
            "items": items,
        }
    )
    payout.insert(ignore_permissions=True)

    # Mark appointments as In Payout without overwriting historical positive rates
    if appointments_without_rate:
        frappe.db.set_value(
            "Patient Appointment",
            {"name": ["in", appointments_without_rate]},
            {
                "payout_status": "In Payout",
                "practitioner_payout": payout.name,
                "practitioner_payout_rate": online_charge,
            },
            update_modified=False,
        )
    if appointments_with_rate:
        frappe.db.set_value(
            "Patient Appointment",
            {"name": ["in", appointments_with_rate]},
            {
                "payout_status": "In Payout",
                "practitioner_payout": payout.name,
            },
            update_modified=False,
        )

    return payout


@frappe.whitelist()
def generate_weekly_payouts(start_date=None, end_date=None):
    """
    Automated cron and Care Ops callable function to generate
    payouts for all practitioners with unbilled Accrued completed appointments
    up to end_date (defaulting to the preceding Sunday when omitted).
    """
    if not end_date:
        _, preceding_sunday = get_preceding_week_dates()
        if start_date and getdate(start_date) > getdate(preceding_sunday):
            end_date = nowdate()
        else:
            end_date = preceding_sunday

    eligible_appts = get_eligible_appointments(start_date=start_date, end_date=end_date)
    period_label = f"period {start_date} to {end_date}" if start_date else f"all accrued appointments up to {end_date}"

    if not eligible_appts:
        msg = f"No eligible teleconsultations found for {period_label}."
        frappe.logger().info(msg)
        return {
            "success": True,
            "message": msg,
            "payouts_created": 0,
            "payout_names": [],
        }

    # Group by practitioner
    appts_by_doctor = {}
    for appt in eligible_appts:
        appts_by_doctor.setdefault(appt.practitioner, []).append(appt)

    created_payouts = []
    for doctor, doctor_appts in appts_by_doctor.items():
        try:
            payout = create_payout_for_practitioner(
                practitioner=doctor,
                start_date=start_date,
                end_date=end_date,
                appointments=doctor_appts,
            )
            if payout:
                created_payouts.append(payout.name)
        except Exception:
            frappe.log_error(
                title=f"Failed to create weekly payout for Practitioner {doctor}",
                message=frappe.get_traceback(),
            )

    frappe.db.commit()
    return {
        "success": True,
        "message": f"Generated {len(created_payouts)} payout batches for {period_label}.",
        "payouts_created": len(created_payouts),
        "payout_names": created_payouts,
    }
