
import hashlib
import json
import secrets

import frappe
from frappe import _
import razorpay


CHECKOUT_TOKEN_TTL = 30 * 60

ADDON_PRICES = {
    "annual_health_checkup": 2500,
    "health_monitoring_kit": 2500,
    "drring": 6000,
    "emergency_response": 12000,
    "emergency_medicine_kit": 2000,
}

PER_PERSON_ADDONS = {
    "annual_health_checkup",
    "emergency_response",
}


# ============================================================
# WHITELISTED API FUNCTIONS
# ============================================================

@frappe.whitelist()
def create_family_plan_order(configuration):
    patient = _get_patient()

    if isinstance(configuration, str):
        try:
            configuration = json.loads(configuration)
        except (TypeError, ValueError):
            frappe.throw(_("Invalid Family Plan configuration."))

    if not isinstance(configuration, dict):
        frappe.throw(_("Invalid Family Plan configuration."))

    family_doctor = configuration.get("family_doctor")

    if not isinstance(family_doctor, str) or not family_doctor.strip():
        frappe.throw(_("Please select a Family Doctor."))

    family_doctor = family_doctor.strip()

    valid_family_doctor = frappe.db.exists(
        "Practitioner",
        {
            "name": family_doctor,
            "is_active": 1,
            "is_family_doctor": 1,
        },
    )

    if not valid_family_doctor:
        frappe.throw(
            _("Selected doctor is not available as a Family Doctor.")
        )

    base_amount, final_amount = calculate_family_plan_price(configuration)

    order = frappe.get_doc({
        "doctype": "Family Plan Order",
        "patient": patient.name,
        "customer": patient.customer,
        "family_doctor": family_doctor,
        "configuration": json.dumps(configuration),
        "base_amount": base_amount,
        "final_amount": final_amount,
        "currency": "INR",
        "payment_status": "Pending",
    })

    order.insert(ignore_permissions=True)

    try:
        client = _razorpay_client()

        razorpay_order = client.order.create(data={
            "amount": int(round(final_amount * 100)),
            "currency": "INR",
            "receipt": order.name,
            "notes": {
                "family_plan_order": order.name,
                "patient": patient.name,
            },
        })

        token = secrets.token_urlsafe(32)

        order.db_set("razorpay_order_id", razorpay_order["id"])

        frappe.cache.set_value(
            _cache_key(token),
            order.name,
            expires_in_sec=CHECKOUT_TOKEN_TTL,
        )

        frappe.db.commit()

        return {
            "success": True,
            "family_plan_order": order.name,
            "razorpay_order_id": razorpay_order["id"],
            "amount": int(round(final_amount * 100)),
            "currency": "INR",
            "key_id": frappe.conf.get("razorpay_key_id"),
            "checkout_url": f"/family-plan-checkout?token={token}",
        }

    except Exception:
        frappe.db.rollback()
        frappe.log_error(
            frappe.get_traceback(),
            "Family Plan Razorpay Order Creation Failed",
        )
        raise


@frappe.whitelist(allow_guest=True)
def get_family_plan_checkout_details(token):
    order = _get_order_from_token(token)

    if order.payment_status == "Paid":
        return {
            "success": True,
            "already_paid": True,
            "family_plan_order": order.name,
        }

    patient = frappe.get_doc("Patient", order.patient)

    return {
        "success": True,
        "family_plan_order": order.name,
        "razorpay_order_id": order.razorpay_order_id,
        "amount": int(round(float(order.final_amount) * 100)),
        "currency": order.currency,
        "key_id": frappe.conf.get("razorpay_key_id"),
        "patient_name": patient.get("patient_name") or patient.name,
    }


@frappe.whitelist(allow_guest=True)
def verify_family_plan_payment(
    token,
    razorpay_payment_id,
    razorpay_order_id,
    razorpay_signature,
):
    order = _get_order_from_token(token)

    if order.payment_status == "Paid":
        _create_family_plan_purchase_notification(order.name)

        return {
            "success": True,
            "message": "Payment already verified.",
            "family_plan_order": order.name,
        }

    if order.razorpay_order_id != razorpay_order_id:
        frappe.throw(_("Razorpay order does not match."))

    client = _razorpay_client()

    try:
        client.utility.verify_payment_signature({
            "razorpay_order_id": razorpay_order_id,
            "razorpay_payment_id": razorpay_payment_id,
            "razorpay_signature": razorpay_signature,
        })

        payment = client.payment.fetch(razorpay_payment_id)

        expected_amount = int(round(float(order.final_amount) * 100))

        if payment.get("order_id") != order.razorpay_order_id:
            frappe.throw(_("Payment is linked to a different order."))

        if int(payment.get("amount", 0)) != expected_amount:
            frappe.throw(_("Payment amount does not match the order."))

        if payment.get("currency") != "INR":
            frappe.throw(_("Unexpected payment currency."))

        if payment.get("status") != "captured":
            frappe.throw(_("Payment has not been captured yet."))

        order.reload()

        if order.payment_status == "Paid":
            _create_family_plan_purchase_notification(order.name)

            return {
                "success": True,
                "message": "Payment already verified.",
                "family_plan_order": order.name,
            }

        order.payment_status = "Paid"
        order.razorpay_payment_id = razorpay_payment_id
        order.save(ignore_permissions=True)
        frappe.db.commit()

        _create_family_plan_purchase_notification(order.name)

        return {
            "success": True,
            "message": "Family Plan payment verified successfully.",
            "family_plan_order": order.name,
        }

    except Exception:
        frappe.db.rollback()
        frappe.log_error(
            frappe.get_traceback(),
            "Family Plan Payment Verification Failed",
        )
        raise


@frappe.whitelist()
def get_active_family_plan():
    patient = _get_patient()

    orders = frappe.get_all(
        "Family Plan Order",
        filters={
            "patient": patient.name,
            "payment_status": "Paid",
        },
        fields=["name", "configuration", "family_doctor", "creation"],
        order_by="creation desc",
        limit_page_length=1,
    )

    if not orders:
        return {
            "has_active_plan": False,
            "plan_name": "FREE Plan",
        }

    try:
        configuration = json.loads(orders[0].configuration or "{}")
    except (TypeError, ValueError):
        configuration = {}

    plan_name = configuration.get("package_name") or "Paid Plan"

    return {
        "has_active_plan": True,
        "plan_name": plan_name,
        "family_plan_order": orders[0].name,
        "family_doctor": orders[0].family_doctor,
    }


@frappe.whitelist()
def get_family_plan_order_status(family_plan_order):
    patient = _get_patient()

    if not family_plan_order:
        frappe.throw(_("Family Plan Order ID is required."))

    order = frappe.get_doc("Family Plan Order", family_plan_order)

    if order.patient != patient.name:
        frappe.throw(_("You are not authorized to access this order."))

    try:
        configuration = json.loads(order.configuration or "{}")
    except (TypeError, ValueError):
        configuration = {}

    return {
        "success": True,
        "payment_status": order.payment_status,
        "has_active_plan": order.payment_status == "Paid",
        "plan_name": configuration.get("package_name") or "Paid Plan",
        "family_plan_order": order.name,
        "family_doctor": order.family_doctor,
    }


# ============================================================
# PRIVATE HELPER FUNCTIONS
# ============================================================

def calculate_family_plan_price(config):
    people = int(config.get("people_covered", 0))
    consultations = int(config.get("consultations_per_person", 0))
    digital_records = int(config.get("digital_health_records", 0))

    if not 1 <= people <= 20:
        frappe.throw(_("Invalid number of people covered."))

    if not 1 <= consultations <= 100:
        frappe.throw(_("Invalid consultation quantity."))

    if digital_records != people:
        frappe.throw(
            _("Digital Health Records must match the number of people covered.")
        )

    addons = config.get("addons") or {}

    if not isinstance(addons, dict):
        frappe.throw(_("Invalid add-on configuration."))

    base = (people * consultations * 400) + (people * people)

    for key, unit_price in ADDON_PRICES.items():
        addon = addons.get(key) or {}

        if not isinstance(addon, dict):
            frappe.throw(_("Invalid add-on configuration."))

        selected = addon.get("selected", False)
        quantity = int(addon.get("quantity", 0))

        if not isinstance(selected, bool):
            frappe.throw(_("Invalid add-on selection."))

        expected_quantity = 1 if selected else 0

        if quantity != expected_quantity:
            frappe.throw(_("Invalid add-on quantity."))

        if selected:
            multiplier = people if key in PER_PERSON_ADDONS else 1
            base += multiplier * unit_price

    # Excel formula: H21 = H19 * 1.5 * 0.75
    final_amount = base * 1.5 * 0.75

    return round(base, 2), round(final_amount, 2)


def _get_patient():
    if frappe.session.user == "Guest":
        frappe.throw(
            _("Please log in to purchase a Family Plan."),
            frappe.PermissionError,
        )

    from wellnest.api.patient_chat import _get_current_patient

    patient = frappe.get_doc("Patient", _get_current_patient())

    if not patient.customer:
        frappe.throw(_("No Customer account is linked to this patient."))

    return patient


def _razorpay_client():
    key_id = frappe.conf.get("razorpay_key_id")
    key_secret = frappe.conf.get("razorpay_key_secret")

    if not key_id or not key_secret:
        frappe.throw(_("Razorpay credentials are not configured."))

    return razorpay.Client(auth=(key_id, key_secret))


def _cache_key(token):
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return f"family_plan_checkout:{digest}"


def _get_order_from_token(token):
    if not token or len(token) > 200:
        frappe.throw(_("Invalid or expired checkout link."))

    order_name = frappe.cache.get_value(_cache_key(token))

    if not order_name:
        frappe.throw(
            _("This checkout link has expired. Please create a new order.")
        )

    order = frappe.get_doc("Family Plan Order", order_name)

    if order.payment_status not in ("Pending", "Paid"):
        frappe.throw(_("This order is no longer payable."))

    return order


def _create_family_plan_purchase_notification(order_name):
    """Create one purchase-success notification for a paid Family Plan order."""
    try:
        frappe.db.sql(
            """
            SELECT name
            FROM `tabFamily Plan Order`
            WHERE name = %s
            FOR UPDATE
            """,
            (order_name,),
        )

        order = frappe.get_doc("Family Plan Order", order_name)

        if order.payment_status != "Paid":
            return None

        if order.purchase_notification:
            return order.purchase_notification

        notification = frappe.get_doc({
            "doctype": "App Notification",
            "title": "Family Plan Activated!",
            "body": (
                "Congratulations! Your Family Plan purchase was successful. "
                "Thank you for choosing us. Our team will reach out to you "
                "shortly with the next steps and further details."
            ),
            "target_audience": "Specific Patient",
            "patient": order.patient,
            "scheduled_time": frappe.utils.now_datetime(),
            "send_push_notification": 1,
        })

        notification.insert(ignore_permissions=True)

        order.db_set(
            "purchase_notification",
            notification.name,
            update_modified=False,
        )

        return notification.name

    except Exception:
        frappe.log_error(
            frappe.get_traceback(),
            f"Family Plan Purchase Notification Failed: {order_name}",
        )
        return None
