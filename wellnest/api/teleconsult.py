import time
import frappe
import frappe.utils
from agora_token_builder import RtcTokenBuilder
from wellnest.api.logger import log_call_event
from frappe import _
from frappe.utils import now_datetime
from wellnest.services.consultation_pricing import (
    calculate_consultation_prices,
    get_active_teleconsultation_discount_pct,
    validate_teleconsultation_coupon,
    redeem_teleconsultation_coupon,
)


@frappe.whitelist()
def check_free_follow_up_eligibility(practitioner, patient):
    """Return whether the patient qualifies for a free follow-up with the same doctor."""
    _validate_patient_access(patient)
    return _is_free_follow_up_eligible(practitioner, patient)

def _get_first_free_consultation_offer_end_date():
    """
    Return the configured last booking date for the first-free consultation offer.

    The default offer end date is 31 January 2027.
    It can be overridden through site_config.json.
    """
    configured_date = frappe.conf.get(
        "first_free_consultation_offer_end_date",
        "2027-01-31",
    )

    try:
        return frappe.utils.getdate(configured_date)
    except (TypeError, ValueError):
        frappe.log_error(
            title="Invalid First Free Consultation Offer End Date",
            message=f"Configured value: {configured_date}",
        )
        return None


def _is_first_free_consultation_offer_active():
    """
    The offer is available for bookings made on or before the configured end date.
    """
    end_date = _get_first_free_consultation_offer_end_date()

    if not end_date:
        return False

    return frappe.utils.getdate(frappe.utils.nowdate()) <= end_date


@frappe.whitelist()
def check_first_free_consultation_eligibility(patient):
    """
    Check whether a patient can use their first free consultation.

    Eligibility is independent of practitioner and specialty.
    """
    _validate_patient_access(patient)
    patient_doc = frappe.get_doc("Patient", patient)

    status = (
        patient_doc.first_free_consultation_status
        or "Available"
    )

    end_date = _get_first_free_consultation_offer_end_date()
    offer_active = _is_first_free_consultation_offer_active()

    eligible = (
        status == "Available"
        and offer_active
    )

    return {
        "eligible": eligible,
        "status": status,
        "offer_active": offer_active,
        "offer_end_date": str(end_date) if end_date else None,
        "appointment": patient_doc.first_free_consultation_appointment,
    }


@frappe.whitelist()
def get_agora_token(channel_name, uid=1001, role="publisher"):
    # Store certificate in site_config.json
    app_id = frappe.conf.get("agora_app_id")
    app_cert = frappe.conf.get("agora_app_certificate")

    if not app_cert:
        # If testing mode (certificate disabled in Agora Console)
        return {"rtcToken": "", "appId": app_id}

    # 15 mins expiry
    privilege_expired_ts = int(time.time()) + 1800
    role_type = 1 if role == "publisher" else 2

    token = RtcTokenBuilder.buildTokenWithUid(
        app_id, app_cert, channel_name, int(uid), role_type, privilege_expired_ts
    )
    return {"rtcToken": token, "appId": app_id}


@frappe.whitelist()
def book_appointment(
    practitioner,
    patient,
    scheduled_time,
    consultation_type,
    consultation_fee,
    main_complaints="Not provided",
    is_follow_up=False,
    follow_up_of=None,
    coupon_code=None,
):
    """
    Create a Patient Appointment.

    Online consultation pricing is calculated on the server using the
    same pricing service as the practitioner search API.

    Booking priority:
    1. Existing free follow-up eligibility.
    2. First-free consultation entitlement.
    3. Normal consultation booking.

    First-free entitlement is reserved atomically against the Patient record.
    """

    follow_up_flag = frappe.utils.cint(is_follow_up)
    follow_up_reference = follow_up_of or None

    _validate_patient_access(patient)

    if not frappe.db.exists("Practitioner", practitioner):
        frappe.throw(
            "Practitioner not found.",
            frappe.ValidationError,
        )

    practitioner_doc = frappe.get_doc("Practitioner", practitioner)

    # Calculate the authoritative consultation price on the server.
    coupon_code = (coupon_code or "").strip()
    applied_coupon_name = None

    if consultation_type == "Online":
        discount_pct = get_active_teleconsultation_discount_pct()

        pricing = calculate_consultation_prices(
            practitioner_doc.online_charge,
            discount_pct,
        )

        original_consultation_fee = pricing["original_price"]
        consultation_fee = pricing["discounted_price"]

    else:
        original_consultation_fee = frappe.utils.flt(consultation_fee)

        if coupon_code:
            frappe.throw(
                "Coupon codes are only applicable to Online consultations.",
                frappe.ValidationError,
            )

    first_free_flag = False

    if follow_up_flag:

        eligibility = _is_free_follow_up_eligible(
            practitioner,
            patient,
        )

        if not eligibility["eligible"]:
            frappe.throw(
                "Follow-up is only free when booked within 7 days "
                "of a paid consultation with the same doctor.",
                frappe.ValidationError,
            )

        if not follow_up_reference:
            follow_up_reference = eligibility.get(
                "previous_appointment_id"
            )

        if not follow_up_reference:
            frappe.throw(
                "A prior paid consultation is required "
                "to book a free follow-up.",
                frappe.ValidationError,
            )

        if coupon_code:
            frappe.throw(
                "A coupon code cannot be applied to a free follow-up.",
                frappe.ValidationError,
            )

        consultation_fee = 0

    elif (
        consultation_type == "Online"
        and _is_first_free_consultation_offer_active()
    ):

        patient_rows = frappe.db.sql(
            """
            SELECT
                name,
                first_free_consultation_status
            FROM `tabPatient`
            WHERE name = %s
            FOR UPDATE
            """,
            (patient,),
            as_dict=True,
        )

        if not patient_rows:
            frappe.throw(
                "Patient record not found.",
                frappe.ValidationError,
            )

        current_status = (
            patient_rows[0].first_free_consultation_status
            or "Available"
        )

        if current_status == "Available":
            first_free_flag = True
            consultation_fee = 0

    if coupon_code:
        if first_free_flag:
            frappe.throw(
                "Your first consultation is already eligible for the free offer. "
                "A coupon cannot be applied to this booking.",
                frappe.ValidationError,
            )

        coupon_details = validate_teleconsultation_coupon(
            coupon_code
        )

        coupon_pricing = calculate_consultation_prices(
            practitioner_doc.online_charge,
            coupon_details["discount_pct"],
        )

        original_consultation_fee = coupon_pricing["original_price"]
        consultation_fee = coupon_pricing["discounted_price"]
        applied_coupon_name = coupon_details["coupon_name"]

    appointment_values = {
        "doctype": "Patient Appointment",
        "practitioner": practitioner,
        "patient": patient,
        "scheduled_time": scheduled_time,
        "consultation_type": consultation_type,
        "consultation_fee": consultation_fee,
        "original_consultation_fee": original_consultation_fee,
        "applied_coupon_code": applied_coupon_name,
        "coupon_redemption_status": (
            "Redeemed" if applied_coupon_name else None
        ),
        "main_complaints": main_complaints,
        "status": (
            "Scheduled"
            if follow_up_flag or first_free_flag
            else "Unverified"
        ),
        "is_follow_up": 1 if follow_up_flag else 0,
        "follow_up_of": follow_up_reference,
        "is_first_free_consultation": (
            1 if first_free_flag else 0
        ),
    }

    if first_free_flag:
        appointment_values["payment_status"] = "Unpaid"

    appointment = frappe.get_doc(appointment_values)
    appointment.insert(ignore_permissions=True)

    # Increment coupon usage only after the appointment is inserted.
    # The coupon row remains locked from validation until this update.
    if applied_coupon_name:
        redeem_teleconsultation_coupon(applied_coupon_name)

    if first_free_flag:
        frappe.db.set_value(
            "Patient",
            patient,
            {
                "first_free_consultation_status": "Reserved",
                "first_free_consultation_appointment": appointment.name,
            },
            update_modified=False,
        )

    return {
        "name": appointment.name,
        "is_first_free_consultation": first_free_flag,
        "is_follow_up": bool(follow_up_flag),
        "consultation_fee": consultation_fee,
        "original_consultation_fee": original_consultation_fee,
        "payment_required": (
            not first_free_flag
            and not follow_up_flag
            and frappe.utils.flt(consultation_fee) > 0
        ),
    }


@frappe.whitelist()
def report_doctor_noshow(appointment_id):
    """
    Updates the status of a Patient Appointment to 'No Show' and creates a support ticket for investigating.
    """
    appointment = frappe.get_doc("Patient Appointment", appointment_id)

    # Verify that the appointment belongs to the logged-in customer.
    _validate_patient_access(appointment.patient)

    if appointment.status != "Scheduled":
        frappe.log_error(
            f"Customer reported 'No Show' for the appointmentId: {appointment_id}, but the status was {appointment.status}"
        )
        return {"message": f"Appointment in {appointment.status} state cannot be marked as 'No Show'."}

    # Do not mark No Show till at least 15 mins passed the scheduled_time
    if frappe.utils.now_datetime() < frappe.utils.add_to_date(appointment.scheduled_time, minutes=15):
        frappe.log_error(
            f"Customer reported 'No Show' for the appointmentId: {appointment_id}, but inside 15 mins post the secheduled time of: {appointment.scheduled_time}"
        )
        return {
            "message": f"Cannot mark appointment as 'No Show' until it is at least 15 minutes past the scheduled time of:{appointment.scheduled_time}"
        }

    appointment.status = "No Show"
    appointment.save(ignore_permissions=True)

    if frappe.utils.cint(appointment.is_first_free_consultation):
        reserved_appointment = frappe.db.get_value(
            "Patient",
            appointment.patient,
            "first_free_consultation_appointment",
        )

        # Restore only if this appointment owns the reservation.
        if reserved_appointment == appointment.name:
            frappe.db.set_value(
                "Patient",
                appointment.patient,
                {
                    "first_free_consultation_status": "Available",
                    "first_free_consultation_appointment": None,
                },
                update_modified=False,
            )

    # Create an Issue for the support team to investigate
    issue = frappe.get_doc(
        {
            "doctype": "Issue",
            "subject": f"Customer reported 'No Show' for appointment {appointment_id}",
            "description": f"The customer reported that the doctor: {appointment.practitioner} did not show up for the appointment with ID {appointment_id}. Please investigate.",
            "issue_type": "Service",
        }
    )
    issue.insert(ignore_permissions=True)
    log_call_event("patient_reported_noshow", appointment_id)
    #  doctor_noshow_reported
    return {"message": "Appointment marked as 'No Show' and the support team have been notified."}


@frappe.whitelist()
def cancel_appointment(appointment_id: str, cancel_reason: str, patient: str = None) -> dict:
    """Cancel a Patient Appointment on behalf of the logged-in user.

    Args:
        appointment_id: The name (PK) of the Patient Appointment document.
        cancel_reason:  One of the valid cancellation reasons.

    Returns:
        {"success": True, "appointment": appointment_id}
    """
    VALID_CANCEL_REASONS = [
        "Emergency",
        "Health Issues",
        "Personal Commitment",
        "Technical Issues",
        "Choose not to say",
        "Others",
    ]

    if cancel_reason not in VALID_CANCEL_REASONS:
        frappe.throw(
            _("Invalid cancel reason. Must be one of: {0}").format(", ".join(VALID_CANCEL_REASONS)),
            frappe.ValidationError,
        )

    doc = frappe.get_doc("Patient Appointment", appointment_id)

    # Verify that the appointment belongs to the logged-in customer's
    # primary patient or one of their linked family members.
    _validate_patient_access(doc.patient)

    if doc.status == "Cancelled":
        frappe.throw(_("This appointment is already cancelled."), frappe.ValidationError)

    doc.status = "Cancelled"
    doc.cancel_reason = cancel_reason
    doc.cancelled_by = frappe.session.user
    doc.cancelled_at = now_datetime()
    doc.save(ignore_permissions=True)

    return {"success": True, "appointment": appointment_id}


@frappe.whitelist()
def reschedule_appointment(
    appointment_id: str = None,
    scheduled_time: str = None,
    old_appointment_id: str = None,
    **kwargs,
) -> dict:
    """Reschedule a Patient Appointment by updating its scheduled_time with the new time.

    Args:
        appointment_id:     The Patient Appointment to reschedule.
        scheduled_time:     New datetime string ("YYYY-MM-DD HH:MM:SS").
        old_appointment_id: Alias for appointment_id for backwards compatibility. <TODO: remove>

    Returns:
        {"success": True, "appointment": <appointment_name>, "new_appointment": <appointment_name>}
    """
    target_id = appointment_id or old_appointment_id
    if not target_id:
        frappe.throw(_("Appointment ID is required."), frappe.ValidationError)

    if not scheduled_time:
        frappe.throw(_("New scheduled time is required."), frappe.ValidationError)

    doc = frappe.get_doc("Patient Appointment", target_id)

    # Verify that the appointment belongs to the logged-in customer.
    _validate_patient_access(doc.patient)

    # check if this appointment is already completed 
    if doc.status == "Completed":
        frappe.throw(_("This appointment is already completed. Can't reschedule."), frappe.ValidationError)

    # check if this appointment is a follow-up appointment and if the new scheduled time is within 7 days of the original appointment
    if doc.is_follow_up and doc.follow_up_of:
        original_scheduled_time = frappe.get_value("Patient Appointment", doc.follow_up_of, "scheduled_time")
        formatted_original_scheduled_time = frappe.utils.get_datetime(original_scheduled_time)
        new_scheduled_time = frappe.utils.get_datetime(scheduled_time)
        if (new_scheduled_time - formatted_original_scheduled_time).days > 7:
            frappe.throw(
                _("Follow-up appointments can only be rescheduled within 7 days of the original appointment."),
                frappe.ValidationError,
            )

    doc.scheduled_time = scheduled_time
    doc.save(ignore_permissions=True)

    return {
        "success": True,
        "new_appointment": doc.name
    }


def _get_current_customer():
    """Resolve the Customer linked to the authenticated user."""

    user = frappe.session.user

    if not user or user == "Guest":
        frappe.throw(
            "Please log in to continue.",
            frappe.AuthenticationError,
        )

    contact_name = frappe.db.get_value(
        "Contact",
        {"user": user},
        "name",
    )

    if not contact_name:
        contact_name = frappe.db.get_value(
            "Contact Email",
            {"email_id": user},
            "parent",
        )

    if not contact_name:
        frappe.throw(
            "Customer contact not found for the logged-in user.",
            frappe.PermissionError,
        )

    customer_names = frappe.get_all(
        "Dynamic Link",
        filters={
            "link_doctype": "Customer",
            "parenttype": "Contact",
            "parent": contact_name,
        },
        fields=["link_name"],
        limit_page_length=2,
    )

    customer_names = list({
        row.link_name for row in customer_names if row.link_name
    })

    if len(customer_names) != 1:
        frappe.throw(
            "A unique Customer could not be identified for this account.",
            frappe.PermissionError,
        )

    return customer_names[0]


def _validate_patient_access(patient):
    """
    Verify that the requested Patient is the authenticated customer's
    primary Patient or a linked family member.
    """

    if not patient:
        frappe.throw(
            "Patient is required.",
            frappe.ValidationError,
        )

    customer = _get_current_customer()

    primary_patients = frappe.get_all(
        "Patient",
        filters={"customer": customer},
        fields=["name"],
        limit_page_length=2,
    )

    if len(primary_patients) != 1:
        frappe.throw(
            "A unique primary patient profile could not be found.",
            frappe.PermissionError,
        )

    primary_patient = frappe.get_doc(
        "Patient",
        primary_patients[0].name,
    )

    authorized_patient_ids = {primary_patient.name}

    for member in primary_patient.get("family_members", []):
        if member.relative_patient:
            authorized_patient_ids.add(member.relative_patient)

    if patient not in authorized_patient_ids:
        frappe.throw(
            "You are not authorized to access this patient's information.",
            frappe.PermissionError,
        )

    return patient

def _is_free_follow_up_eligible(practitioner, patient):
    """Return whether the patient is eligible for a free follow-up with the same doctor.

    Eligibility is based on the most recent paid appointment with this practitioner,
    within the last 7 days.
    """
    if not practitioner or not patient:
        return {
            "eligible": False,
            "days_since_consultation": 0,
            "previous_appointment_id": None,
        }

    latest_paid = frappe.get_all(
        "Patient Appointment",
        filters=[
            ["patient", "=", patient],
            ["practitioner", "=", practitioner],
            ["payment_status", "=", "Paid"],
            ["consultation_fee", ">", 0],
            ["status", "in", ["Completed", "Scheduled", "In-Progress"]],
        ],
        fields=["name", "scheduled_time", "consultation_fee"],
        order_by="scheduled_time desc",
        limit=1,
    )

    if not latest_paid:
        return {
            "eligible": False,
            "days_since_consultation": 0,
            "previous_appointment_id": None,
        }

    last_appointment = latest_paid[0]
    last_scheduled = frappe.utils.get_datetime(last_appointment.scheduled_time)
    diff_days = max(0, (frappe.utils.now_datetime() - last_scheduled).days)
    eligible = diff_days <= 7

    return {
        "eligible": eligible,
        "days_since_consultation": diff_days,
        "previous_appointment_id": last_appointment.name,
    }

