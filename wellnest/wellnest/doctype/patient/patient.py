# Copyright (c) 2026, www.careyogis.com and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class Patient(Document):
    pass


@frappe.whitelist()
def add_family_member(customer, full_name, relationship, gender=None, date_of_birth=None, mobile=None, is_primary_contact=0, allow_record_sharing=1):
    primary = frappe.get_all("Patient", filters={"customer": customer}, fields=["name"])
    if not primary:
        frappe.throw("Primary patient not found for customer.")
        
    primary_patient_id = primary[0].name
    
    new_patient = frappe.get_doc({
        "doctype": "Patient",
        "full_name": full_name,
        "gender": gender,
        "date_of_birth": date_of_birth,
        "mobile": mobile
    })
    new_patient.insert(ignore_permissions=True)
    
    primary_patient = frappe.get_doc("Patient", primary_patient_id)
    primary_patient.append("family_members", {
        "relative_patient": new_patient.name,
        "relationship": relationship,
        "is_primary_contact": int(is_primary_contact),
        "allow_record_sharing": int(allow_record_sharing)
    })
    primary_patient.save(ignore_permissions=True)
    
    return {"message": "Success", "patient_id": new_patient.name}


@frappe.whitelist()
def get_family_profile(customer):
    primary = frappe.get_all("Patient", filters={"customer": customer}, fields=["name", "full_name", "gender", "date_of_birth"])
    if not primary:
        return {"primary": None, "family": []}
    
    primary_patient_id = primary[0].name
    patient_doc = frappe.get_doc("Patient", primary_patient_id)
    
    family = []
    for member in patient_doc.get("family_members", []):
        if member.relative_patient:
            rel_patient = frappe.get_value("Patient", member.relative_patient, ["name", "full_name", "gender", "date_of_birth"], as_dict=True)
            if rel_patient:
                family.append({
                    "patient": rel_patient.name,
                    "full_name": rel_patient.full_name,
                    "relationship": member.relationship,
                    "is_primary_contact": member.is_primary_contact,
                    "gender": rel_patient.gender,
                    "date_of_birth": rel_patient.date_of_birth
                })
                
    family_doctor = patient_doc.family_doctor
    family_doctor_name = (
        frappe.db.get_value(
            "Practitioner",
            family_doctor,
            "full_name",
        )
        if family_doctor
        else None
    )

    return {
        "primary": {
            "patient": primary_patient_id,
            "full_name": primary[0].full_name,
            "relationship": "Self",
            "gender": primary[0].gender,
            "date_of_birth": primary[0].date_of_birth,
            "family_doctor": family_doctor,
            "family_doctor_name": family_doctor_name,
        },
        "family": family
    }


@frappe.whitelist()
def get_patient_timeline(patient):
    if not frappe.session.user or frappe.session.user == "Guest":
        frappe.throw("Please log in to access patient history.")

    practitioner = frappe.db.get_value(
        "Practitioner",
        {"user_id": frappe.session.user},
        "name",
    )

    if not practitioner:
        frappe.throw("Practitioner not found.")

    has_access = frappe.db.exists(
        "Patient Appointment",
        {
            "patient": patient,
            "practitioner": practitioner,
        },
    )

    if not has_access:
        frappe.throw(
            "You are not authorized to access this patient's history."
        )

    # -----------------------------------
    # Vitals
    # -----------------------------------

    vitals_docs = frappe.get_all(
        "Vitals",
        filters={"patient": patient},
        fields=[
            "name",
            "recorded_on",
            "recorded_by"
        ],
        order_by="recorded_on desc",
        limit_page_length=10
    )

    vitals = []

    for vital in vitals_docs:

        vital_doc = frappe.get_doc("Vitals", vital.name)

        appointment = vital_doc.teleconsultation_appointment
        appointment_date = (
            frappe.db.get_value(
               "Patient Appointment",
                appointment,
                "scheduled_time",
                )
                if appointment
                else None
        )

        vitals.append({
            "recorded_on": vital_doc.recorded_on,
            "recorded_by": vital_doc.recorded_by,
            "vital_reading": vital_doc.vital_reading,
            "name": vital_doc.name,
            "appointment": appointment,
            "appointment_date": appointment_date,
        })
    

    # -----------------------------------
    # Medical History
    # -----------------------------------

    medical_history = frappe.get_all(
        "Medical History",
        filters={"patient": patient},
        fields=[
            "condition_name",
            "icd_10_code",
            "onset_date",
            "status",
            "chronic",
            "notes",
            "allergies"
        ]
    )

    # -----------------------------------
    # Risk Flags
    # -----------------------------------

    risk_flags = frappe.get_all(
        "Risk Flag",
        filters={"patient": patient},
        fields=[
            "flag_type",
            "severity",
            "status",
            "description",
            "created_at",
            "resolved_at"
        ]
    )

    # -----------------------------------
    # Nurse Visits
    # -----------------------------------

    nurse_visits = frappe.get_all(
        "Nurse Visit",
        filters={"patient": patient},
        fields=[
            "visit_date",
            "nurse_id",
            "concerns",
            "vitals_summary",
            "mobility_observation",
            "next_actions"
        ],
        order_by="visit_date desc",
        limit_page_length=10
    )

    # -----------------------------------
    # Geriatric Reviews
    # -----------------------------------

    reviews = frappe.get_all(
        "Geriatric Review",
        filters={"patient": patient},
        fields=[
            "review_date",
            "reviewer_hpr",
            "summary",
            "recommendations",
            "risk_flags"
        ],
        order_by="review_date desc",
        limit_page_length=10
    )

    # -----------------------------------
    # Medications
    # -----------------------------------

    medication_docs = frappe.get_all(
        "Medication",
        filters={"patient": patient},
        fields=[
            "name",
            "prescribed_by",
            "adherence_status",
            "notes",
            "creation"
        ],
        order_by="creation desc",
        limit_page_length=10
    )

    medications = []

    for med in medication_docs:

        med_doc = frappe.get_doc("Medication", med.name)

        medications.append({
            "prescribed_by": med_doc.prescribed_by,
            "adherence_status": med_doc.adherence_status,
            "notes": med_doc.notes,
            "creation": med_doc.creation,
            "medication_items": med_doc.medication_items
        })

    # -----------------------------------
    # Medical Documents
    # -----------------------------------

    medical_documents = frappe.get_all(
        "Medical Document",
        filters={"patient": patient},
        fields=[
            "document_type",
            "loinc_code",
            "file",
            "uploader"
        ],
        limit_page_length=10
    )



    return {
        "vitals": vitals,
        "medical_history": medical_history,
        "risk_flags": risk_flags,
        "nurse_visits": nurse_visits,
        "reviews": reviews,
        "medications": medications,
        "medical_documents": medical_documents
    }

# =========================================
# Vital Trend API
# =========================================

@frappe.whitelist()
def get_vital_trend(patient, vital_type):

    normal_ranges = {
        "BP": "120 systolic",
        "SPO2": "95 - 100 %",
        "Heart Rate": "60 - 100 bpm",
        "Temperature": "97 - 99 °F",
        "Sugar": "80 - 140 mg/dL",
        "Weight": "60 - 75 kg",
        "Respiratory Rate": "12 - 20 breaths/min"
    }

    vitals = frappe.get_all(
        "Vitals",
        filters={"patient": patient},
        fields=[
            "name",
            "recorded_on"
        ],
        order_by="recorded_on asc"
    )

    trend_data = []

    previous_value = None

    latest_value = None

    for v in vitals:

        doc = frappe.get_doc("Vitals", v.name)

        for row in doc.vital_reading:

            if row.vital_type == vital_type:

                change = "Initial Reading"

                current_value = str(row.value)

                latest_value = current_value

                # -----------------------------------
                # Chart Numeric Value
                # -----------------------------------

                chart_value = 0

                try:

                    if vital_type == "BP":

                        chart_value = float(current_value.split('/')[0])

                    else:

                        chart_value = float(current_value)

                except:

                    chart_value = 0

                # -----------------------------------
                # Change Logic
                # -----------------------------------

                if previous_value:

                    try:

                        if vital_type == "BP":

                            current_num = float(current_value.split('/')[0])
                            previous_num = float(previous_value.split('/')[0])

                        else:

                            current_num = float(current_value)
                            previous_num = float(previous_value)

                        if current_num > previous_num:

                            change = f"Increased from {previous_value} to {current_value}"

                        elif current_num < previous_num:

                            change = f"Decreased from {previous_value} to {current_value}"

                        else:

                            change = "No Change"

                    except:

                        if current_value != previous_value:

                            change = f"Changed from {previous_value} to {current_value}"

                        else:

                            change = "No Change"

                trend_data.append({
                    "date": str(v.recorded_on),
                    "value": current_value,
                    "chart_value": chart_value,
                    "unit": row.unit,
                    "change": change
                })

                previous_value = current_value

    # -----------------------------------
    # Observation Logic
    # -----------------------------------

    observation = "No significant observation."

    try:

        if vital_type == "Weight":

            latest_num = float(latest_value)

            if latest_num > 75:

                observation = "Weight is above the normal range."

            elif latest_num < 60:

                observation = "Weight is below the normal range."

            else:

                observation = "Weight is within the normal range."

        elif vital_type == "SPO2":

            latest_num = float(latest_value)

            if latest_num < 95:

                observation = "SPO2 is below normal range."

            else:

                observation = "SPO2 is within normal range."

        elif vital_type == "Heart Rate":

            latest_num = float(latest_value)

            if latest_num > 100:

                observation = "Heart rate is elevated."

            elif latest_num < 60:

                observation = "Heart rate is lower than expected."

            else:

                observation = "Heart rate is normal."

        elif vital_type == "Temperature":

            latest_num = float(latest_value)

            if latest_num > 99:

                observation = "Temperature is above normal range."

            elif latest_num < 97:

                observation = "Temperature is below normal range."

            else:

                observation = "Temperature is normal."

        elif vital_type == "Sugar":

            latest_num = float(latest_value)

            if latest_num > 140:

                observation = "Sugar level is above normal range."

            elif latest_num < 80:

                observation = "Sugar level is below normal range."

            else:

                observation = "Sugar level is normal."

        elif vital_type == "Respiratory Rate":

            latest_num = float(latest_value)

            if latest_num > 20:

                observation = "Respiratory rate is elevated."

            elif latest_num < 12:

                observation = "Respiratory rate is below normal range."

            else:

                observation = "Respiratory rate is normal."

        elif vital_type == "BP":

            latest_num = float(latest_value.split('/')[0])

            if latest_num > 120:

                observation = "Blood pressure is above normal range."

            elif latest_num < 90:

                observation = "Blood pressure is below normal range."

            else:

                observation = "Blood pressure is within normal range."

    except:
        pass

    return {
        "trend_data": trend_data,
        "normal_range": normal_ranges.get(vital_type, "-"),
        "observation": observation
    }

    
@frappe.whitelist()
def get_doctor_patient_details(patient, appointment=None):
    """Return patient profile and consultation details for the logged-in doctor."""

    if not frappe.session.user or frappe.session.user == "Guest":
        frappe.throw("Please log in to access patient details.")

    if not patient:
        frappe.throw("Patient ID is required.")

    # Identify the logged-in doctor's Practitioner record.
    practitioner = frappe.db.get_value(
        "Practitioner",
        {"user_id": frappe.session.user},
        "name",
    )

    if not practitioner:
        frappe.throw("Practitioner not found.")

    # Verify that this patient has an appointment with the logged-in doctor.
    filters = {
        "patient": patient,
        "practitioner": practitioner,
    }

    if appointment:
        filters["name"] = appointment

    appointments = frappe.get_all(
        "Patient Appointment",
        filters=filters,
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
        limit_page_length=1,
    )

    if not appointments:
        frappe.throw(
            "You are not authorized to access this patient's details."
        )

    patient_doc = frappe.get_doc("Patient", patient)

    return {
        "id": patient_doc.name,
        "full_name": patient_doc.full_name,
        "date_of_birth": patient_doc.date_of_birth,
        "gender": patient_doc.gender,
        "mobile": patient_doc.mobile,
        "address": patient_doc.address,
        "emergency_contacts": [
            {
                "contact_name": contact.contact_name,
                "relationship": contact.relationship,
                "phone_number": contact.phone_number,
            }
            for contact in patient_doc.get("emergency_contact", [])
        ],
        "appointment": {
            **appointments[0],
            "practitioner_name": frappe.db.get_value(
                "Practitioner",
                appointments[0].practitioner,
                "full_name",
            ),
        },
    }


@frappe.whitelist()
def assign_family_doctor(practitioner):
    """Assign an eligible Family Doctor to the logged-in Patient."""

    if not frappe.session.user or frappe.session.user == "Guest":
        frappe.throw("Please log in to select a Family Doctor.", http_status_code=401)

    if not practitioner:
        frappe.throw("Please select a Family Doctor.")

    from wellnest.api.teleconsult import _get_current_customer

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

    patient_name = primary_patients[0].name

    # Verify that the selected practitioner is eligible.
    doctor = frappe.db.get_value(
        "Practitioner",
        practitioner,
        ["name", "full_name", "is_active", "is_family_doctor"],
        as_dict=True,
    )

    if not doctor:
        frappe.throw("Selected doctor not found.", http_status_code=404)

    if not doctor.is_active or not doctor.is_family_doctor:
        frappe.throw("This doctor is not available as a Family Doctor.")

    # Lock the Patient row to prevent concurrent assignments.
    patient_rows = frappe.db.sql(
        """
        SELECT family_doctor
        FROM `tabPatient`
        WHERE name = %s
        FOR UPDATE
        """,
        patient_name,
        as_dict=True,
    )

    if not patient_rows:
        frappe.throw("Patient record not found.", http_status_code=404)

    if patient_rows[0].family_doctor:
        frappe.throw(
            "You already have a Family Doctor assigned.",
            http_status_code=409,
        )

    patient = frappe.get_doc("Patient", patient_name)
    patient.family_doctor = doctor.name
    patient.save(ignore_permissions=True)

    return {
        "success": True,
        "patient": patient.name,
        "family_doctor": doctor.name,
        "family_doctor_name": doctor.full_name,
        "message": "Family Doctor assigned successfully.",
    }
