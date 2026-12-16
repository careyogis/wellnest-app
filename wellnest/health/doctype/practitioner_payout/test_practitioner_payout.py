# Copyright (c) 2026, CareYogi and contributors
# For license information, please see license.txt

from unittest.mock import patch
import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import getdate
from wellnest.services.payout import (
    generate_weekly_payouts,
    get_preceding_week_dates,
)


class TestPractitionerPayout(FrappeTestCase):
    def test_preceding_week_dates(self):
        # Given a fixed reference date, e.g. Monday 2026-10-12
        start, end = get_preceding_week_dates("2026-10-12")
        # Preceding Monday should be 2026-10-05 and Sunday 2026-10-11
        self.assertEqual(start, "2026-10-05")
        self.assertEqual(end, "2026-10-11")

    def test_payout_calculations(self):
        payout = frappe.new_doc("Practitioner Payout")
        payout.cycle_start_date = "2026-10-01"
        payout.cycle_end_date = "2026-10-07"
        payout.status = "Draft"

        # Add items
        payout.append(
            "items",
            {
                "payout_rate": 500,
            },
        )
        payout.append(
            "items",
            {
                "payout_rate": 600,
            },
        )

        payout.calculate_totals()
        self.assertEqual(payout.consultation_count, 2)
        self.assertEqual(payout.gross_amount, 1100.0)
        self.assertEqual(payout.net_payable_amount, 1100.0)

        # Add adjustments
        payout.adjustments = 100
        payout.calculate_totals()
        self.assertEqual(payout.net_payable_amount, 1000.0)

    def test_date_validation(self):
        payout = frappe.new_doc("Practitioner Payout")
        payout.cycle_start_date = "2026-10-10"
        payout.cycle_end_date = "2026-10-05"  # End before start

        self.assertRaises(frappe.ValidationError, payout.validate_dates)

    def test_payment_reference_required_on_paid(self):
        payout = frappe.new_doc("Practitioner Payout")
        payout.cycle_start_date = "2026-10-01"
        payout.cycle_end_date = "2026-10-07"
        payout.status = "Paid"
        payout.payment_reference = None

        self.assertRaises(frappe.ValidationError, payout.validate_payment_info)

    def _create_payout_test_fixtures(self):
        practitioner = frappe.get_doc(
            {
                "doctype": "Practitioner",
                "title": "Dr.",
                "first_name": "Payout",
                "last_name": "Tester",
                "mobile": f"98{frappe.generate_hash(length=8)}",
                "online_charge": 500,
            }
        ).insert(ignore_permissions=True)

        patient = frappe.get_doc(
            {
                "doctype": "Patient",
                "full_name": f"Payout Test Patient {frappe.generate_hash(length=6)}",
            }
        ).insert(ignore_permissions=True)

        return practitioner, patient

    def _create_appointment(
        self,
        practitioner,
        patient,
        scheduled_time,
        payout_status="Accrued",
        payout_rate=0,
    ):
        appt = frappe.get_doc(
            {
                "doctype": "Patient Appointment",
                "patient": patient.name,
                "practitioner": practitioner.name,
                "scheduled_time": scheduled_time,
                "consultation_type": "Online",
                "status": "Completed",
                "payment_status": "Paid",
                "payout_status": payout_status or "Accrued",
                "practitioner_payout_rate": payout_rate,
            }
        ).insert(ignore_permissions=True)

        if payout_status == "" or payout_rate == 0:
            frappe.db.set_value(
                "Patient Appointment",
                appt.name,
                {
                    "payout_status": payout_status,
                    "practitioner_payout_rate": payout_rate,
                },
                update_modified=False,
            )

        return appt

    def test_generate_weekly_payouts_sweeps_all_accrued_up_to_preceding_sunday(self):
        practitioner, patient = self._create_payout_test_fixtures()

        # Reference Monday is 2026-10-12 -> preceding week is 2026-10-05..2026-10-11
        appt_older = self._create_appointment(
            practitioner,
            patient,
            "2026-09-20 10:00:00",
            payout_status="Accrued",
            payout_rate=400,
        )
        appt_last_week = self._create_appointment(
            practitioner,
            patient,
            "2026-10-08 15:30:00",
            payout_status="",
            payout_rate=0,
        )
        appt_current_week = self._create_appointment(
            practitioner,
            patient,
            "2026-10-12 09:00:00",
            payout_status="Accrued",
            payout_rate=500,
        )
        appt_settled = self._create_appointment(
            practitioner,
            patient,
            "2026-09-25 11:00:00",
            payout_status="Settled",
            payout_rate=500,
        )

        with (
            patch("wellnest.services.payout.nowdate", return_value="2026-10-12"),
            patch("wellnest.services.payout.frappe.db.commit"),
        ):
            result = generate_weekly_payouts()
            self.assertTrue(result["success"])

            payouts = frappe.get_all(
                "Practitioner Payout",
                filters={"practitioner": practitioner.name},
                pluck="name",
            )
            self.assertEqual(len(payouts), 1)
            payout = frappe.get_doc("Practitioner Payout", payouts[0])

            self.assertEqual(getdate(payout.cycle_start_date), getdate("2026-09-20"))
            self.assertEqual(getdate(payout.cycle_end_date), getdate("2026-10-11"))
            self.assertEqual(payout.consultation_count, 2)
            self.assertEqual(payout.gross_amount, 900.0)
            self.assertEqual(
                {item.patient_appointment for item in payout.items},
                {appt_older.name, appt_last_week.name},
            )

            # Historical positive rate is preserved; missing rate is backfilled
            older_values = frappe.db.get_value(
                "Patient Appointment",
                appt_older.name,
                ["payout_status", "practitioner_payout", "practitioner_payout_rate"],
                as_dict=True,
            )
            self.assertEqual(older_values.payout_status, "In Payout")
            self.assertEqual(older_values.practitioner_payout, payout.name)
            self.assertEqual(older_values.practitioner_payout_rate, 400.0)

            last_week_values = frappe.db.get_value(
                "Patient Appointment",
                appt_last_week.name,
                ["payout_status", "practitioner_payout", "practitioner_payout_rate"],
                as_dict=True,
            )
            self.assertEqual(last_week_values.payout_status, "In Payout")
            self.assertEqual(last_week_values.practitioner_payout, payout.name)
            self.assertEqual(last_week_values.practitioner_payout_rate, 500.0)

            # Current-week and settled appointments remain untouched
            self.assertEqual(
                frappe.db.get_value("Patient Appointment", appt_current_week.name, "payout_status"),
                "Accrued",
            )
            self.assertEqual(
                frappe.db.get_value("Patient Appointment", appt_settled.name, "payout_status"),
                "Settled",
            )

            # Second run finds no remaining eligible appointments up to preceding Sunday
            second_result = generate_weekly_payouts()
            self.assertEqual(second_result["payouts_created"], 0)

    def test_generate_weekly_payouts_respects_explicit_date_bounds(self):
        practitioner, patient = self._create_payout_test_fixtures()

        appt_older = self._create_appointment(
            practitioner,
            patient,
            "2026-09-20 10:00:00",
            payout_status="Accrued",
            payout_rate=400,
        )
        appt_in_window = self._create_appointment(
            practitioner,
            patient,
            "2026-10-08 15:30:00",
            payout_status="Accrued",
            payout_rate=500,
        )

        with patch("wellnest.services.payout.frappe.db.commit"):
            result = generate_weekly_payouts(start_date="2026-10-05", end_date="2026-10-11")
            self.assertTrue(result["success"])

            payouts = frappe.get_all(
                "Practitioner Payout",
                filters={"practitioner": practitioner.name},
                pluck="name",
            )
            self.assertEqual(len(payouts), 1)
            payout = frappe.get_doc("Practitioner Payout", payouts[0])

            self.assertEqual(getdate(payout.cycle_start_date), getdate("2026-10-05"))
            self.assertEqual(getdate(payout.cycle_end_date), getdate("2026-10-11"))
            self.assertEqual([item.patient_appointment for item in payout.items], [appt_in_window.name])
            self.assertEqual(
                frappe.db.get_value("Patient Appointment", appt_older.name, "payout_status"),
                "Accrued",
            )
