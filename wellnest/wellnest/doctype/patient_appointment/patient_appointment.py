# Copyright (c) 2026, CareYogi and contributors
# For license information, please see license.txt

import hashlib

import frappe
from frappe.model.document import Document
from wellnest.services.consultation_pricing import (
    release_teleconsultation_coupon,
)
from frappe.utils import get_datetime, now_datetime, getdate, add_days
from wellnest.api.teleconsult import get_agora_token
from wellnest.api.notifications import notify_doctor_of_new_booking
from wellnest.health.doctype.app_notification.app_notification import (
    create_consultation_cancellation_notification,
)
from wellnest.api.appointment_system_tracking import (
    update_consultation_completion,
)
from wellnest.api.doctor_notifications import create_doctor_notification

class PatientAppointment(Document):
    def validate(self):
        self.handle_payout_accrual()
        self.set_marketing_expense_amount()

    def set_marketing_expense_amount(self):
        """
        Record the promotional value of a completed first-free
        online consultation for marketing expense reporting.
        This does not create an accounting ledger entry.
        """
        if (
            self.status == "Completed"
            and self.consultation_type == "Online"
            and frappe.utils.cint(self.is_first_free_consultation)
        ):
            self.marketing_expense_amount = frappe.utils.flt(
                self.original_consultation_fee or 0
            )
        else:
            self.marketing_expense_amount = 0

    def after_insert(self):
        if self.status == "Scheduled":
            try:
                self.create_booking_notification()
            except Exception:
                frappe.log_error(
                    title="Failed to create doctor booking notification",
                    message=frappe.get_traceback(),
                )

    def create_booking_notification(self):
        patient_name = (
            frappe.db.get_value("Patient", self.patient, "full_name")
            or self.patient
        )

        create_doctor_notification(
            practitioner=self.practitioner,
            patient=self.patient,
            patient_appointment=self.name,
            notification_type="Consultation Booked",
            event_key=f"consultation-booked:{self.name}",
            title="New consultation booked",
            description=f"{patient_name} has booked a consultation.",
            event_time=now_datetime(),
        )

    def sync_first_free_consultation_entitlement(self):
        """
        Update the patient's first-free consultation entitlement
        when the associated appointment is completed, cancelled,
        or marked as No Show.
        """
        if not frappe.utils.cint(self.is_first_free_consultation):
            return

        if not self.patient:
            return

        patient_appointment = frappe.db.get_value(
            "Patient",
            self.patient,
            "first_free_consultation_appointment",
        )

        # Only update the entitlement reserved by this appointment.
        if patient_appointment != self.name:
            return

        if self.status == "Completed":
            frappe.db.set_value(
                "Patient",
                self.patient,
                "first_free_consultation_status",
                "Used",
                update_modified=False,
            )

        elif self.status in (
            "Cancelled",
            "Cancelled by Doctor",
            "No Show",
        ):
            frappe.db.set_value(
                "Patient",
                self.patient,
                {
                    "first_free_consultation_status": "Available",
                    "first_free_consultation_appointment": None,
                },
                update_modified=False,
            )


    def release_coupon_redemption(self):
        """
        Release the coupon usage when an appointment is cancelled
        or the patient reports that the doctor did not attend.

        The redemption status prevents the same appointment from
        decrementing coupon usage more than once.
        """
        if not self.applied_coupon_code:
            return

        if self.coupon_redemption_status != "Redeemed":
            return

        release_teleconsultation_coupon(
            self.applied_coupon_code
        )

        frappe.db.set_value(
            "Patient Appointment",
            self.name,
            "coupon_redemption_status",
            "Released",
            update_modified=False,
        )

        self.coupon_redemption_status = "Released"

    def handle_payout_accrual(self):
        """
        Accrue practitioner payout for completed online appointments.

        Paid appointments and first-free consultations are both eligible.
        """
        if not (
            self.status == "Completed"
            and self.consultation_type == "Online"
            and (
                self.payment_status == "Paid"
                or frappe.utils.cint(self.is_first_free_consultation)
            )
        ):
            return

        if not self.practitioner_payout_rate and self.practitioner:
            online_charge = frappe.db.get_value(
                "Practitioner",
                self.practitioner,
                "online_charge",
            ) or 0.0

            self.practitioner_payout_rate = online_charge

        if not self.payout_status:
            self.payout_status = "Accrued"



    def on_update(self):
        previous_doc = self.get_doc_before_save()

        if previous_doc and previous_doc.status != self.status:
            self.sync_first_free_consultation_entitlement()

            if self.status in (
                "Cancelled",
                "Cancelled by Doctor",
                "No Show",
            ):
                self.release_coupon_redemption()

        if not (
            (self.has_value_changed("status") or self.has_value_changed("scheduled_time"))
            and self.status == "Scheduled"
        ):
            return

        try:
            if self.has_value_changed("status"):
                self.create_booking_notification()

            practitioner = frappe.get_value(
                "Practitioner",
                self.practitioner,
                ["full_name", "email", "mobile"],
                as_dict=True,
            )

            patient = frappe.get_value(
                "Patient",
                self.patient,
                ["full_name", "date_of_birth"],
                as_dict=True,
            )

            site_url = frappe.utils.get_url()

            # Convert the string to a datetime object, then format it
            scheduled_time_obj = get_datetime(self.scheduled_time)
            formatted_date_time = scheduled_time_obj.strftime("%d-%m-%Y %I:%M %p")

            if practitioner and practitioner.email:
                frappe.sendmail(
                    recipients=[practitioner.email],
                    subject="A new consultation has been booked for you at CareYogi",
                    message=f"""Hello <b>{practitioner.full_name}</b>,<br/>

                A new consultation has been booked for you at CareYogi.<br/><br/>

                <b>Patient</b>: {patient.full_name if patient else self.patient}<br/>
                <b>Age</b>: {patient.date_of_birth if patient else ""}<br/>
                <b>Reason</b>: {self.main_complaints}<br/>
                <b>Date/Time</b>: {formatted_date_time}.<br/>
                <b>Consultation Mode</b>: {self.consultation_type}.<br/>

                Please ensure you login to the <a href='{site_url}/doctor-app/consultations'>doctor-app</a> at or before the scheduled time.<br/><br/>

                With regards,<br/>
                CareYogi Digital Hospital<br/>
                """
                )

            if practitioner and practitioner.mobile:
                notify_doctor_of_new_booking(
                    patient_appointmentId=self.name,
                    practitioner_name=practitioner.full_name,
                    practitioner_mobile=practitioner.mobile,
                    scheduled_datetime=formatted_date_time,
                    consultation_type=self.consultation_type,
                    patient_name=patient.full_name if patient else self.patient,
                    patient_dob=patient.date_of_birth if patient else None,
                    reason=self.main_complaints,
                )

            # 2. Schedule an App Notification to the Patient
            app_notification = frappe.get_doc(
                {
                    "doctype": "App Notification",
                    "title": "Upcoming doctor appointment",
                    "body": f"You have an upcoming appointment with {practitioner.full_name} at {formatted_date_time}.",
                    "target_audience": "Specific Patient",
                    "patient": self.patient,
                    "scheduled_time": (frappe.utils.add_to_date(self.scheduled_time, minutes=-15)),
                }
            )
            app_notification.insert(ignore_permissions=True)
            frappe.db.commit()

        except Exception:
            frappe.log_error(
                title="Failed to notify the doctor about the appointment",
                message=frappe.get_traceback(),
            )


@frappe.whitelist()
def get_teleconsultation_appointments():
    practitioner = frappe.db.get_value(
        "Practitioner",
        {"user_id": frappe.session.user},
        "name",
    )

    if not practitioner:
        frappe.throw("Practitioner not found")

    appointments = frappe.get_all(
        "Patient Appointment",
        filters={
            "practitioner": practitioner,
            "consultation_type": "Online",
        },

        fields=[
            "name",
            "patient",
            "practitioner",
            "scheduled_time",
            "status",
            "consultation_fee",
            "payment_status",
            "main_complaints",
        ],
        order_by="scheduled_time asc",
    )

    for appointment in appointments:
        appointment["patient_name"] = frappe.db.get_value(
            "Patient",
            appointment["patient"],
            "full_name",
        ) or appointment["patient"]

        appointment["prescription_workflow_state"] = frappe.db.get_value(
            "Smart Prescription",
            {"patient_appointment": appointment["name"]},
            "workflow_state",
        )

        appointment["follow_up_in_days"] = frappe.db.get_value(
            "Smart Prescription",
            {"patient_appointment": appointment["name"]},
            "follow_up_in_days",
        )

        appointment["prescription_completed_at"] = frappe.db.get_value(
            "Appointment System Tracking",
            {"patient_appointment": appointment["name"]},
            "prescription_completed_at",
        )

        appointment["consultation_ended_at"] = frappe.db.get_value(
            "Appointment System Tracking",
            {"patient_appointment": appointment["name"]},
            "consultation_ended_at",
        )

        appointment["overall_completed_at"] = frappe.db.get_value(
            "Appointment System Tracking",
            {"patient_appointment": appointment["name"]},
            "overall_completed_at",
        )

    return appointments


@frappe.whitelist()
def get_appointment_details(appointment):
    doc = _get_appointment_for_current_practitioner(appointment)

    patient_data = frappe.db.get_value(
        "Patient",
        doc.patient,
        ["full_name", "date_of_birth", "gender"],
        as_dict=True
    ) or {}

    return {
        "patient": doc.patient,
        "full_name": patient_data.get("full_name"),
        "date_of_birth": patient_data.get("date_of_birth"),
        "gender": patient_data.get("gender"),
        "main_complaints": doc.main_complaints
    }

def _get_agora_uid(user):
    """Return a stable numeric Agora UID for a user."""
    digest = hashlib.sha256(user.encode("utf-8")).digest()
    return (int.from_bytes(digest[:4], "big") % 99999) + 1


def _get_current_practitioner():
    practitioner = frappe.db.get_value(
        "Practitioner",
        {"user_id": frappe.session.user},
        "name",
    )

    if not practitioner:
        frappe.throw("Practitioner not found")

    return practitioner


def _get_appointment_for_current_practitioner(appointment_name):
    appointment = frappe.get_doc("Patient Appointment", appointment_name)

    practitioner = _get_current_practitioner()

    if appointment.practitioner != practitioner:
        frappe.throw("You are not authorized to access this appointment")

    return appointment



@frappe.whitelist()
def start_consultation(appointmentId):
    appointment = _get_appointment_for_current_practitioner(appointmentId)

    if appointment.consultation_type != "Online":
        frappe.throw("Only online appointments can be started")

    if appointment.status != "In-Progress" and appointment.status != "Scheduled":
        frappe.throw(
            f"Consultation can only be started from Scheduled or In-Progress status. Current status for appt: {appointment.name} is {appointment.status}"
        )

    uid = _get_agora_uid(frappe.session.user)

    token_response = get_agora_token(
        channel_name=appointment.name,
        uid=uid,
        role="publisher",
    )

    # Customer app polls this field to detect when to join RTC
    appointment.db_set("status", "In-Progress")

    return {
        "channel_name": appointment.name,
        "uid": uid,
        "rtcToken": token_response["rtcToken"],
        "appId": token_response.get("appId"),
        "status": appointment.status,
    }


@frappe.whitelist()
def end_consultation(appointment):
    appointment = _get_appointment_for_current_practitioner(appointment)

    if appointment.status != "In-Progress":
        frappe.throw(
            "Only an in-progress consultation can be ended"
        )

    appointment.db_set("status", "Completed")
    appointment.status = "Completed"

    appointment.set_marketing_expense_amount()
    appointment.db_set(
        "marketing_expense_amount",
        appointment.marketing_expense_amount,
        update_modified=False,
    )

    appointment.sync_first_free_consultation_entitlement()

    completed_at = now_datetime()

    update_consultation_completion(
        appointment.name,
        "consultation",
        completed_at,
    )

    if (
       appointment.consultation_type == "Online"
       and (
            appointment.payment_status == "Paid"
            or frappe.utils.cint(appointment.is_first_free_consultation)
        )
    ):
        online_charge = frappe.db.get_value("Practitioner", appointment.practitioner, "online_charge") or 0.0
        payout_updates = {"practitioner_payout_rate": online_charge}
        if not appointment.payout_status:
            payout_updates["payout_status"] = "Accrued"
        appointment.db_set(payout_updates)

    return {
        "appointment": appointment.name,
        "status": "Completed",
    }

@frappe.whitelist()
def cancel_consultation(appointment, reason):
    appointment = _get_appointment_for_current_practitioner(appointment)

    if appointment.status != "Scheduled":
        frappe.throw(
            f"Consultation cannot be cancelled from {appointment.status} status"
        )

    if not reason:
        frappe.throw("Cancellation reason is required")

    appointment.status = "Cancelled by Doctor"
    appointment.cancel_reason = reason
    appointment.cancelled_by = frappe.session.user
    appointment.cancelled_at = now_datetime()

    appointment.save(ignore_permissions=True)

    doctor_name = frappe.db.get_value(
        "Practitioner",
        appointment.practitioner,
        "full_name",
    ) or "your doctor"

    create_consultation_cancellation_notification(
        appointment,
        doctor_name,
    )
    return {
        "appointment": appointment.name,
        "status": appointment.status,
        "reason": appointment.cancel_reason,
    }
@frappe.whitelist()
def cancel_all_consultations(date, reason):
    if not date:
        frappe.throw("Cancellation date is required")

    if not reason:
        frappe.throw("Cancellation reason is required")

    practitioner = _get_current_practitioner()

    selected_date = getdate(date)
    start_datetime = get_datetime(selected_date)
    end_datetime = add_days(start_datetime, 1)

    appointments = frappe.get_all(
        "Patient Appointment",
        filters=[
            ["practitioner", "=", practitioner],
            ["status", "=", "Scheduled"],
            ["scheduled_time", ">=", max(start_datetime, now_datetime())],
            ["scheduled_time", "<", end_datetime],
        ],
        fields=["name"],
        order_by="scheduled_time asc",
    )

    cancelled_appointments = []

    for appointment in appointments:
        cancel_consultation(
            appointment=appointment.name,
            reason=reason,
        )

        cancelled_appointments.append(appointment.name)

    return {
        "date": str(selected_date),
        "cancelled_count": len(cancelled_appointments),
        "appointments": cancelled_appointments,
    }

@frappe.whitelist()
def get_doctor_patients():
    """List patients associated with the logged-in practitioner's appointments."""

    practitioner = frappe.db.get_value(
        "Practitioner",
        {"user_id": frappe.session.user},
        "name",
    )

    if not practitioner:
        frappe.throw("Practitioner not found.")

    appointments = frappe.get_all(
        "Patient Appointment",
        filters={"practitioner": practitioner},
        fields=[
            "name",
            "patient",
            "scheduled_time",
            "status",
            "main_complaints",
        ],
        order_by="scheduled_time desc",
        limit_page_length=0,
    )

    appointments_by_patient = {}
    for appointment in appointments:
        if appointment.patient:
            appointments_by_patient.setdefault(
                appointment.patient, []
            ).append(appointment)

    if not appointments_by_patient:
        return []

    patients = frappe.get_all(
        "Patient",
        filters={
            "name": ["in", list(appointments_by_patient.keys())]
        },
        fields=[
            "name",
            "full_name",
            "date_of_birth",
            "gender",
            "mobile",
        ],
        limit_page_length=0,
    )

    now = frappe.utils.now_datetime()
    today = frappe.utils.getdate(frappe.utils.nowdate())
    result = []

    for patient in patients:
        patient_appointments = appointments_by_patient[patient.name]

        valid_appointments = [
            a for a in patient_appointments
            if a.scheduled_time
            and a.status not in (
                "Cancelled", "Cancelled by Doctor", "No Show"
            )
        ]

        past = [
            a for a in valid_appointments
            if frappe.utils.get_datetime(a.scheduled_time) < now
        ]

        upcoming = [
            a for a in valid_appointments
            if frappe.utils.get_datetime(a.scheduled_time) >= now
            and a.status in ("Scheduled", "In-Progress")
        ]

        next_appointment = min(
            upcoming,
            key=lambda a: a.scheduled_time,
            default=None,
        )

        last_visit = max(
            past,
            key=lambda a: a.scheduled_time,
            default=None,
        )

        age = None
        if patient.date_of_birth:
            dob = frappe.utils.getdate(patient.date_of_birth)
            age = today.year - dob.year - (
                (today.month, today.day) < (dob.month, dob.day)
            )

        relevant_appointment = (
            next_appointment
            if next_appointment
            else patient_appointments[0]
        )

        prescription_workflow_state = frappe.db.get_value(
            "Smart Prescription",
            {"patient_appointment": relevant_appointment.name},
            "workflow_state",
        )

        result.append({
            "id": patient.name,
            "name": patient.full_name or patient.name,
            "age": age,
            "gender": patient.gender,
            "phone": patient.mobile,
            "conditions": next(
                (a.main_complaints for a in patient_appointments
                 if a.main_complaints),
                None,
            ),
            "lastVisit": (
                frappe.utils.format_datetime(
                    last_visit.scheduled_time, "dd MMM yyyy, hh:mm a"
                ) if last_visit else None
            ),
            "nextVisit": (
                frappe.utils.format_datetime(
                    next_appointment.scheduled_time, "dd MMM yyyy, hh:mm a"
                ) if next_appointment else None
            ),
            "nextVisitDate": (
                str(next_appointment.scheduled_time)
                if next_appointment else None
            ),
            "prescriptionWorkflowState": prescription_workflow_state,
            "appointmentId": (
                next_appointment.name if next_appointment
                else patient_appointments[0].name
            ),
        })

    return result