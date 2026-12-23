# Copyright (c) 2026, www.careyogis.com and Contributors
# See license.txt

import frappe
from frappe.tests.utils import FrappeTestCase
from wellnest.api.teleconsult import check_free_follow_up_eligibility
from wellnest.wellnest.doctype.patient_appointment.patient_appointment import (
    _get_agora_uid,
    end_consultation,
    start_consultation,
)


class TestPatientAppointment(FrappeTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        cls.test_user_email = "test.teleconsult.lifecycle@example.com"

        if frappe.db.exists("User", cls.test_user_email):
            cls.user = frappe.get_doc("User", cls.test_user_email)
        else:
            cls.user = frappe.get_doc({
                "doctype": "User",
                "email": cls.test_user_email,
                "first_name": "Teleconsult",
                "last_name": "Test",
                "enabled": 1,
                "roles": [
                    {
                        "role": "System Manager",
                    }
                ],
            })
            cls.user.insert(ignore_permissions=True)

        if not any(
            role.role == "System Manager"
            for role in cls.user.roles
        ):
            cls.user.append(
                "roles",
                {
                    "role": "System Manager",
                },
            )
            cls.user.save(ignore_permissions=True)

        if frappe.db.exists(
            "Practitioner",
            {"user_id": cls.test_user_email},
        ):
            cls.practitioner = frappe.get_doc(
                "Practitioner",
                {"user_id": cls.test_user_email},
            )
        else:
            cls.practitioner = frappe.get_doc({
                "doctype": "Practitioner",
                "title": "Dr.",
                "first_name": "Teleconsult",
                "last_name": "Test",
                "mobile": "9999999998",
                "user_id": cls.test_user_email,
            })
            cls.practitioner.insert(ignore_permissions=True)

        if frappe.db.exists(
            "Patient",
            {"full_name": "Teleconsult Test Patient"},
        ):
            cls.patient = frappe.get_doc(
                "Patient",
                {"full_name": "Teleconsult Test Patient"},
            )
        else:
            cls.patient = frappe.get_doc({
                "doctype": "Patient",
                "full_name": "Teleconsult Test Patient",
            })
            cls.patient.insert(ignore_permissions=True)

        frappe.db.commit()

    def setUp(self):
        frappe.set_user(self.test_user_email)

        self.appointment = frappe.get_doc({
            "doctype": "Patient Appointment",
            "patient": self.patient.name,
            "practitioner": self.practitioner.name,
            "scheduled_time": frappe.utils.now_datetime(),
            "consultation_type": "Online",
            "status": "Scheduled",
        })
        self.appointment.insert(ignore_permissions=True)
        frappe.db.commit()

    def tearDown(self):
        frappe.set_user("Administrator")

        if getattr(self, "appointment", None):
            frappe.db.delete(
                "Patient Appointment",
                {"name": self.appointment.name},
            )

        frappe.db.commit()

    @classmethod
    def tearDownClass(cls):
        frappe.set_user("Administrator")

        if getattr(cls, "patient", None):
            frappe.db.delete(
                "Patient",
                {"name": cls.patient.name},
            )

        if getattr(cls, "practitioner", None):
            frappe.db.delete(
                "Practitioner",
                {"name": cls.practitioner.name},
            )

        if getattr(cls, "user", None):
            frappe.db.delete(
                "User",
                {"name": cls.user.name},
            )

        frappe.db.commit()
        super().tearDownClass()

    def test_agora_uid_is_stable(self):
        uid_first = _get_agora_uid(self.test_user_email)
        uid_second = _get_agora_uid(self.test_user_email)

        self.assertEqual(uid_first, uid_second)
        self.assertIsInstance(uid_first, int)
        self.assertGreater(uid_first, 0)

    def test_agora_uid_is_unique_for_different_users(self):
        first_uid = _get_agora_uid(
            "test.teleconsult.lifecycle@example.com"
        )
        second_uid = _get_agora_uid(
            "test.other.practitioner@example.com"
        )

        self.assertNotEqual(first_uid, second_uid)
        self.assertGreaterEqual(first_uid, 1)
        self.assertLessEqual(first_uid, 99999)
        self.assertGreaterEqual(second_uid, 1)
        self.assertLessEqual(second_uid, 99999)

    def test_agora_uid_is_different_for_different_users(self):
        first_uid = _get_agora_uid("doctor.one@example.com")
        second_uid = _get_agora_uid("doctor.two@example.com")

        self.assertNotEqual(first_uid, second_uid)

    def test_start_consultation(self):
        result = start_consultation(self.appointment.name)

        appointment = frappe.get_doc(
            "Patient Appointment",
            self.appointment.name,
        )

        self.assertEqual(
            appointment.status,
            "In-Progress",
        )

        self.assertEqual(
            result["channel_name"],
            appointment.name,
        )
        self.assertEqual(
            result["uid"],
            _get_agora_uid(self.test_user_email),
        )
        self.assertIn("rtcToken", result)
        self.assertEqual(
            result["status"],
            "In-Progress",
        )

    def test_end_consultation(self):
        start_consultation(self.appointment.name)

        result = end_consultation(self.appointment.name)

        appointment = frappe.get_doc(
            "Patient Appointment",
            self.appointment.name,
        )

        self.assertEqual(
            appointment.status,
            "Completed",
        )
        self.assertEqual(
            result["appointment"],
            appointment.name,
        )
        self.assertEqual(
            result["status"],
            "Completed",
        )

    def test_first_free_consultation_records_marketing_expense(self):
        self.appointment.db_set({
            "is_first_free_consultation": 1,
            "original_consultation_fee": 1000,
            "consultation_fee": 0,
        })

        start_consultation(self.appointment.name)
        end_consultation(self.appointment.name)

        appointment = frappe.get_doc(
            "Patient Appointment",
            self.appointment.name,
        )

        self.assertEqual(appointment.status, "Completed")
        self.assertEqual(appointment.marketing_expense_amount, 1000)
        self.assertEqual(appointment.payout_status, "Accrued")

    def test_cancelled_first_free_consultation_has_no_marketing_expense(self):
        self.appointment.status = "Cancelled"
        self.appointment.consultation_type = "Online"
        self.appointment.is_first_free_consultation = 1
        self.appointment.original_consultation_fee = 1000

        self.appointment.set_marketing_expense_amount()

        self.assertEqual(self.appointment.marketing_expense_amount, 0)

    def test_paid_consultation_has_no_marketing_expense(self):
        self.appointment.status = "Completed"
        self.appointment.consultation_type = "Online"
        self.appointment.is_first_free_consultation = 0
        self.appointment.original_consultation_fee = 1000

        self.appointment.set_marketing_expense_amount()

        self.assertEqual(self.appointment.marketing_expense_amount, 0)

    def test_cannot_start_non_online_appointment(self):
        self.appointment.db_set("consultation_type", "In Clinic")

        with self.assertRaises(frappe.ValidationError):
            start_consultation(self.appointment.name)


    def test_follow_up_eligibility_within_seven_days(self):
        patient_user_email = "test.teleconsult.patient@example.com"

        customer = None
        contact = None
        patient_user = None
        prior_appointment = None
        original_customer = self.patient.customer

        try:
            patient_user = frappe.get_doc({
                "doctype": "User",
                "email": patient_user_email,
                "first_name": "Teleconsult",
                "last_name": "Patient",
                "enabled": 1,
            })
            patient_user.insert(ignore_permissions=True)

            customer = frappe.get_doc({
                "doctype": "Customer",
                "customer_name": "Teleconsult Follow-up Test Customer",
                "customer_type": "Individual",
                "customer_group": "Individual",
                "territory": "All Territories",
                "gst_category": "Unregistered",
            })
            customer.insert(ignore_permissions=True)

            contact = frappe.get_doc({
                "doctype": "Contact",
                "first_name": "Teleconsult",
                "last_name": "Patient",
                "user": patient_user_email,
                "links": [
                    {
                        "link_doctype": "Customer",
                        "link_name": customer.name,
                    }
                ],
            })
            contact.insert(ignore_permissions=True)

            self.patient.customer = customer.name
            self.patient.save(ignore_permissions=True)

            prior_appointment = frappe.get_doc({
                "doctype": "Patient Appointment",
                "patient": self.patient.name,
                "practitioner": self.practitioner.name,
                "scheduled_time": frappe.utils.add_days(
                    frappe.utils.now_datetime(), -3
                ),
                "consultation_type": "Online",
                "consultation_fee": 1000,
                "payment_status": "Paid",
                "status": "Completed",
            })
            prior_appointment.insert(ignore_permissions=True)

            frappe.db.commit()

            frappe.set_user(patient_user_email)

            result = check_free_follow_up_eligibility(
                self.practitioner.name,
                self.patient.name,
            )

            self.assertTrue(result["eligible"])
            self.assertEqual(
                result["previous_appointment_id"],
                prior_appointment.name,
            )
            self.assertLessEqual(
                result["days_since_consultation"],
                7,
            )

        finally:
            frappe.set_user("Administrator")

            if prior_appointment and frappe.db.exists(
                "Patient Appointment", prior_appointment.name
            ):
                frappe.delete_doc(
                    "Patient Appointment",
                    prior_appointment.name,
                    ignore_permissions=True,
                    force=True,
                )

            if frappe.db.exists("Patient", self.patient.name):
                frappe.db.set_value(
                    "Patient",
                    self.patient.name,
                    "customer",
                    original_customer,
                )

            if contact and frappe.db.exists("Contact", contact.name):
                frappe.delete_doc(
                    "Contact",
                    contact.name,
                    ignore_permissions=True,
                    force=True,
                )

            if customer and frappe.db.exists("Customer", customer.name):
                frappe.delete_doc(
                    "Customer",
                    customer.name,
                    ignore_permissions=True,
                    force=True,
                )

            if patient_user and frappe.db.exists(
                "User", patient_user_email
            ):
                frappe.delete_doc(
                    "User",
                    patient_user_email,
                    ignore_permissions=True,
                    force=True,
                )

            frappe.db.commit()
            frappe.set_user(self.test_user_email)


    def test_cannot_start_completed_consultation(self):
        self.appointment.db_set(
            "status",
            "Completed",
        )

        with self.assertRaises(frappe.ValidationError):
            start_consultation(self.appointment.name)

    def test_cannot_end_scheduled_consultation(self):
         with self.assertRaises(frappe.ValidationError):
            end_consultation(self.appointment.name)

    def test_practitioner_cannot_start_another_practitioners_appointment(self):
        other_email = "test.other.practitioner@example.com"

        if frappe.db.exists("User", other_email):
            other_user = frappe.get_doc("User", other_email)
        else:
            other_user = frappe.get_doc({
                "doctype": "User",
                "email": other_email,
                "first_name": "Other",
                "last_name": "Practitioner",
                "enabled": 1,
                "roles": [
                    {
                        "role": "System Manager",
                    }
                ],
            })
            other_user.insert(ignore_permissions=True)

        if frappe.db.exists(
            "Practitioner",
            {"user_id": other_email},
        ):
            other_practitioner = frappe.get_doc(
                "Practitioner",
                {"user_id": other_email},
            )
        else:
            other_practitioner = frappe.get_doc({
                "doctype": "Practitioner",
                "title": "Dr.",
                "first_name": "Other",
                "last_name": "Practitioner",
                "mobile": "9999999997",
                "user_id": other_email,
            })
            other_practitioner.insert(ignore_permissions=True)

        try:
            frappe.set_user(other_email)

            with self.assertRaises(frappe.ValidationError):
                start_consultation(self.appointment.name)

        finally:
            frappe.set_user(self.test_user_email)

            frappe.db.delete(
                "Practitioner",
                {"name": other_practitioner.name},
            )
            frappe.db.delete(
                "User",
                {"name": other_user.name},
            )
            frappe.db.commit()

    def test_sweep_unverified_appointments(self):
        from datetime import timedelta
        from wellnest.api.utils import sweep_unverified_appointments

        now = frappe.utils.now_datetime()
        older_than_30m = now - timedelta(minutes=35)

        # 1. Create an Unverified appointment older than 30 mins
        stale_unverified = frappe.get_doc({
            "doctype": "Patient Appointment",
            "patient": self.patient.name,
            "practitioner": self.practitioner.name,
            "scheduled_time": now,
            "consultation_type": "Online",
            "status": "Unverified",
            "payment_status": "Unpaid",
        })
        stale_unverified.insert(ignore_permissions=True)
        frappe.db.sql(
            "UPDATE `tabPatient Appointment` SET creation = %s WHERE name = %s",
            (older_than_30m, stale_unverified.name),
        )

        # 2. Create a recent Unverified appointment (< 30 mins old)
        recent_unverified = frappe.get_doc({
            "doctype": "Patient Appointment",
            "patient": self.patient.name,
            "practitioner": self.practitioner.name,
            "scheduled_time": now,
            "consultation_type": "Online",
            "status": "Unverified",
            "payment_status": "Unpaid",
        })
        recent_unverified.insert(ignore_permissions=True)

        # 3. Create a Scheduled appointment older than 30 mins (should NOT be deleted)
        stale_scheduled = frappe.get_doc({
            "doctype": "Patient Appointment",
            "patient": self.patient.name,
            "practitioner": self.practitioner.name,
            "scheduled_time": now,
            "consultation_type": "Online",
            "status": "Scheduled",
            "payment_status": "Paid",
        })
        stale_scheduled.insert(ignore_permissions=True)
        frappe.db.sql(
            "UPDATE `tabPatient Appointment` SET creation = %s WHERE name = %s",
            (older_than_30m, stale_scheduled.name),
        )
        frappe.db.commit()

        try:
            # Run the sweep method
            result = sweep_unverified_appointments(older_than_minutes=30)

            self.assertTrue(result["success"])
            self.assertIn(stale_unverified.name, result["deleted_appointments"])

            # Verify DB state
            self.assertFalse(frappe.db.exists("Patient Appointment", stale_unverified.name))
            self.assertTrue(frappe.db.exists("Patient Appointment", recent_unverified.name))
            self.assertTrue(frappe.db.exists("Patient Appointment", stale_scheduled.name))
        finally:
            # Cleanup any remaining test docs
            for doc_name in [recent_unverified.name, stale_scheduled.name]:
                if frappe.db.exists("Patient Appointment", doc_name):
                    frappe.delete_doc("Patient Appointment", doc_name, ignore_permissions=True, force=True)
            frappe.db.commit()

