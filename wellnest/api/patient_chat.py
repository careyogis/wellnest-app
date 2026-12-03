import frappe
from frappe.utils import now_datetime
from wellnest.api.doctor_notifications import create_doctor_notification


# Public APIs

@frappe.whitelist()
def get_doctor_patient_chats():
    """Return one conversation per patient across eligible appointments."""

    practitioner = _get_current_practitioner()

    appointments = frappe.get_all(
        "Patient Appointment",
        filters={"practitioner": practitioner},
        fields=["name", "patient", "scheduled_time", "status"],
        order_by="scheduled_time desc",
    )

    patient_conversations = {}

    for appointment_data in appointments:
        prescription = frappe.db.get_value(
            "Smart Prescription",
            {"patient_appointment": appointment_data.name},
            ["name", "workflow_state"],
            as_dict=True,
        )

        if not prescription or prescription.workflow_state != "Complete":
            continue

        appointment = frappe.get_doc(
            "Patient Appointment",
            appointment_data.name,
        )

        patient_id = appointment.patient

        if patient_id not in patient_conversations:
            patient_name = (
                frappe.db.get_value("Patient", patient_id, "full_name")
                or patient_id
            )

            patient_conversations[patient_id] = {
                "patient": patient_id,
                "patient_name": patient_name,
                "appointment": appointment.name,
                "scheduled_time": appointment.scheduled_time,
                "status": appointment.status,
                "messages": [],
                "unread_count": 0,
                "latest_message": "",
                "latest_message_at": None,
            }

        conversation = patient_conversations[patient_id]

        for message in appointment.patient_chat_messages or []:
            serialized_message = _serialize_message(message)
            serialized_message["appointment"] = appointment.name
            conversation["messages"].append(serialized_message)

            if (
                message.sender_type == "Patient"
                and not message.read_by_doctor
            ):
                conversation["unread_count"] += 1

    conversations = list(patient_conversations.values())

    for conversation in conversations:
        conversation["messages"].sort(
            key=lambda message: (
                frappe.utils.get_datetime(
                    message.get("sent_at") or "1900-01-01"
                ),
                message.get("name") or "",
            )
        )

        if conversation["messages"]:
            latest_message = conversation["messages"][-1]
            conversation["latest_message"] = (
                latest_message.get("message")
                or (
                    "Attachment"
                    if latest_message.get("attachment")
                    else ""
                )
            )
            conversation["latest_message_at"] = latest_message.get("sent_at")

    conversations.sort(
        key=lambda item: frappe.utils.get_datetime(
            item.get("latest_message_at")
            or item.get("scheduled_time")
            or "1900-01-01"
        ),
        reverse=True,
    )

    return {"conversations": conversations}


@frappe.whitelist()
def get_patient_chat(patient):
    """Return combined messages across eligible appointments for one patient."""

    practitioner = _get_current_practitioner()

    if not patient:
        frappe.throw("Patient is required.")

    appointments = frappe.get_all(
        "Patient Appointment",
        filters={
            "patient": patient,
            "practitioner": practitioner,
        },
        fields=["name", "scheduled_time"],
        order_by="scheduled_time desc",
    )

    messages = []

    for appointment_data in appointments:
        prescription = frappe.db.get_value(
            "Smart Prescription",
            {"patient_appointment": appointment_data.name},
            "workflow_state",
        )

        if prescription != "Complete":
            continue

        appointment = frappe.get_doc(
            "Patient Appointment",
            appointment_data.name,
        )

        for row in appointment.patient_chat_messages or []:
            message = _serialize_message(row)
            message["appointment"] = appointment.name
            messages.append(message)

    messages.sort(
        key=lambda item: (
            frappe.utils.get_datetime(
               item.get("sent_at") or "1900-01-01"
            ),
            item.get("name") or "",
        )
    )

    return {
        "patient": patient,
        "practitioner": practitioner,
        "messages": messages,
    }


@frappe.whitelist()
def send_patient_chat_message(
    patient_appointment,
    message=None,
    attachment=None,
):
    """Send a message from the currently logged-in doctor."""

    appointment, practitioner = _get_authorized_appointment(patient_appointment)

    message = (message or "").strip()
    attachment = attachment or None

    if not message and not attachment:
        frappe.throw("Message or attachment is required.")

    row = appointment.append(
        "patient_chat_messages",
        {
            "sender_type": "Doctor",
            "sender": frappe.session.user,
            "message": message,
            "attachment": attachment,
            "sent_at": now_datetime(),
            "read_by_doctor": 1,
            "read_by_patient": 0,
        },
    )

    appointment.save(ignore_permissions=True)

    return _serialize_message(row)


@frappe.whitelist()
def mark_patient_chat_read(patient):
    """Mark unread patient messages and their notifications as read."""

    practitioner = _get_current_practitioner()

    if not patient:
        frappe.throw("Patient is required.")

    appointments = frappe.get_all(
        "Patient Appointment",
        filters={
            "patient": patient,
            "practitioner": practitioner,
        },
        fields=["name"],
    )

    changed = False
    read_time = now_datetime()

    for appointment_data in appointments:
        prescription = frappe.db.get_value(
            "Smart Prescription",
            {"patient_appointment": appointment_data.name},
            "workflow_state",
        )

        if prescription != "Complete":
            continue

        appointment = frappe.get_doc(
            "Patient Appointment",
            appointment_data.name,
        )

        patient_message_ids = []
        appointment_changed = False

        for row in appointment.patient_chat_messages or []:
            if row.sender_type != "Patient":
                continue

            patient_message_ids.append(row.name)

            if not row.read_by_doctor:
                row.read_by_doctor = 1
                appointment_changed = True

        if appointment_changed:
            appointment.save(ignore_permissions=True)
            changed = True

        # Synchronize unread notification records for these messages.
        if patient_message_ids:
            notification_names = frappe.get_all(
                "Doctor Notification",
                filters={
                    "practitioner": practitioner,
                    "patient_appointment": appointment.name,
                    "message_id": ["in", patient_message_ids],
                    "is_read": 0,
                },
                pluck="name",
            )

            for notification_name in notification_names:
                frappe.db.set_value(
                    "Doctor Notification",
                    notification_name,
                    {
                        "is_read": 1,
                        "read_at": read_time,
                    },
                )

    return {
        "success": True,
        "changed": changed,
    }

@frappe.whitelist()
def get_patient_appointments():
    """Return appointments belonging to the logged-in patient."""

    patient = _get_current_patient()

    appointments = frappe.get_all(
        "Patient Appointment",
        filters={"patient": patient},
        fields=[
            "name",
            "patient",
            "practitioner",
            "scheduled_time",
            "status",
            "consultation_type",
            "main_complaints",
        ],
        order_by="scheduled_time desc",
    )

    return {
        "patient": patient,
        "appointments": appointments,
    }


@frappe.whitelist()
def get_patient_chat_for_current_user(patient_appointment):
    """
    Return chat messages after verifying that the appointment
    belongs to the logged-in patient.
    """

    appointment, patient = _get_authorized_patient_appointment(
        patient_appointment
    )

    return {
        "patient": patient,
        "appointment": appointment.name,
        "messages": _serialize_messages(appointment.patient_chat_messages),
    }


@frappe.whitelist()
def send_patient_chat_message_from_patient(
    patient_appointment,
    message=None,
    attachment=None,
):
    """Send a chat message from the logged-in patient."""

    appointment, patient = _get_authorized_patient_appointment(
        patient_appointment
    )

    message = (message or "").strip()
    attachment = attachment or None

    if not message and not attachment:
        frappe.throw("Message or attachment is required.")

    row = appointment.append(
        "patient_chat_messages",
        {
            "sender_type": "Patient",
            "sender": frappe.session.user,
            "message": message,
            "attachment": attachment,
            "sent_at": now_datetime(),
            "read_by_doctor": 0,
            "read_by_patient": 1,
        },
    )

    appointment.save(ignore_permissions=True)

    try:
        frappe.get_doc({
            "doctype": "Patient Activity",
            "practitioner": appointment.practitioner,
            "patient": patient,
            "patient_appointment": appointment.name,
            "activity_type": "Sent a new message",
            "event_key": f"patient-message:{appointment.name}:{row.name}",
            "event_time": row.sent_at,
        }).insert(ignore_permissions=True)
    except Exception:
        frappe.log_error(
            title="Failed to create patient message activity",
            message=frappe.get_traceback(),
        )

    try:
        patient_name = (
            frappe.db.get_value("Patient", patient, "full_name")
            or patient
        )

        create_doctor_notification(
            practitioner=appointment.practitioner,
            patient=patient,
            patient_appointment=appointment.name,
            notification_type="Patient Message",
            event_key=f"patient-message:{appointment.name}:{row.name}",
            title="New message from patient",
            description=f"{patient_name} sent you a message.",
            event_time=row.sent_at,
            message_id=row.name,
        )
    except Exception:
        frappe.log_error(
            title="Failed to create doctor patient-message notification",
            message=frappe.get_traceback(),
        )

    return _serialize_message(row)


@frappe.whitelist()
def mark_patient_chat_read_by_patient(patient_appointment):
    """Mark all doctor messages as read by the logged-in patient."""

    appointment, _ = _get_authorized_patient_appointment(
        patient_appointment
    )

    changed = False

    for row in appointment.patient_chat_messages:
        if row.sender_type == "Doctor" and not row.read_by_patient:
            row.read_by_patient = 1
            changed = True

    if changed:
        appointment.save(ignore_permissions=True)

    return {
        "success": True,
    }


# Private helpers

def _get_current_practitioner():
    """Return the Practitioner linked to the logged-in doctor."""

    practitioner = frappe.db.get_value(
        "Practitioner",
        {"user_id": frappe.session.user},
        "name",
    )

    if not practitioner:
        frappe.throw(
            "Practitioner not found.",
            frappe.PermissionError,
        )

    return practitioner


def _get_authorized_appointment(appointment_name):
    """Return the appointment after verifying the logged-in doctor owns it."""

    if not appointment_name:
        frappe.throw("Patient appointment is required.")

    appointment = frappe.get_doc(
        "Patient Appointment",
        appointment_name,
    )

    practitioner = _get_current_practitioner()

    if appointment.practitioner != practitioner:
        frappe.throw(
            "You are not authorized to access this patient's chat.",
            frappe.PermissionError,
        )

    return appointment, practitioner


def _get_current_customer():
    """Return the Customer linked to the authenticated patient user."""

    user = frappe.session.user

    if not user or user == "Guest":
        frappe.throw(
            "Please log in to continue.",
            frappe.AuthenticationError,
        )

    # First: use the existing Contact -> Customer relationship.
    contact_name = frappe.db.get_value(
        "Contact Email",
        {"email_id": user},
        "parent",
    )

    if contact_name:
        customer_name = frappe.db.get_value(
            "Dynamic Link",
            {
                "link_doctype": "Customer",
                "parenttype": "Contact",
                "parent": contact_name,
            },
            "link_name",
        )

        if customer_name:
            return customer_name

    # Fallback: use the authenticated user's registered mobile number.
    mobile = frappe.db.get_value("User", user, "mobile_no")

    if not mobile:
        frappe.throw(
            "No mobile number is registered for this account.",
            frappe.PermissionError,
        )

    normalized_mobile = mobile.replace("+91", "").replace(" ", "").strip()

    patients = frappe.get_all(
        "Patient",
        filters={"mobile": normalized_mobile},
        fields=["name", "customer"],
    )

    # Never guess when multiple Patient records match.
    if len(patients) > 1:
        frappe.throw(
            "Multiple patient records match this account. Please contact support.",
            frappe.PermissionError,
        )

    if not patients or not patients[0].customer:
        frappe.throw(
            "Customer profile not found. Please complete customer registration.",
            frappe.PermissionError,
        )

    return patients[0].customer


def _get_current_patient():
    """Return the Patient belonging to the authenticated customer."""

    customer = _get_current_customer()

    patients = frappe.get_all(
        "Patient",
        filters={"customer": customer},
        fields=["name"],
        limit_page_length=2,
    )

    if len(patients) != 1:
        frappe.throw(
            "A unique patient profile could not be found for this account.",
            frappe.PermissionError,
        )

    return patients[0].name



def _get_authorized_patient_appointment(appointment_name):
    """Return the appointment only if it belongs to the logged-in patient."""

    if not appointment_name:
        frappe.throw("Patient appointment is required.")

    appointment = frappe.get_doc(
        "Patient Appointment",
        appointment_name,
    )

    patient = _get_current_patient()

    if appointment.patient != patient:
        frappe.throw(
            "You are not authorized to access this appointment.",
            frappe.PermissionError,
        )

    return appointment, patient


def _serialize_message(row):
    """Return a consistent API representation of a chat message."""

    return {
        "name": row.name,
        "sender_type": row.sender_type,
        "sender": row.sender,
        "message": row.message,
        "attachment": row.attachment,
        "sent_at": row.sent_at,
        "read_by_doctor": row.read_by_doctor,
        "read_by_patient": row.read_by_patient,
    }


def _serialize_messages(rows):
    """Serialize all chat message child rows."""

    return [_serialize_message(row) for row in rows]