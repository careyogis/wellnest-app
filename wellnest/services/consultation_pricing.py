
import math

import frappe
from frappe.utils import flt, nowdate


FIRST_FREE_CONSULTATION_COUPON_NAME = "First Free Consultation"


def get_first_free_consultation_offer():
    """
    Return the active first-free offer configured through ERPNext
    Coupon Code and its linked Pricing Rule.

    The offer is available only while its global usage limit has
    not been reached. Patient-level one-time eligibility is checked
    separately during booking.
    """
    if not frappe.db.exists(
        "Coupon Code",
        FIRST_FREE_CONSULTATION_COUPON_NAME,
    ):
        return None

    coupon = frappe.get_doc(
        "Coupon Code",
        FIRST_FREE_CONSULTATION_COUPON_NAME,
    )

    if coupon.coupon_type != "Promotional" or not coupon.pricing_rule:
        return None

    # Require a configured customer-facing coupon code.
    if not coupon.coupon_code:
        return None

    # Check the global redemption limit.
    maximum_use = frappe.utils.cint(coupon.maximum_use)
    used = frappe.utils.cint(coupon.used)

    if maximum_use > 0 and used >= maximum_use:
        return None

    today = frappe.utils.getdate(nowdate())
    end_dates = []

    if coupon.valid_from and frappe.utils.getdate(coupon.valid_from) > today:
        return None

    if coupon.valid_upto:
        coupon_end_date = frappe.utils.getdate(coupon.valid_upto)

        if coupon_end_date < today:
            return None

        end_dates.append(coupon_end_date)

    if not frappe.db.exists("Pricing Rule", coupon.pricing_rule):
        return None

    rule = frappe.get_doc("Pricing Rule", coupon.pricing_rule)

    if (
        rule.disable
        or not rule.selling
        or not rule.coupon_code_based
        or rule.apply_on != "Item Code"
        or rule.price_or_product_discount != "Price"
        or rule.rate_or_discount != "Discount Percentage"
        or rule.applicable_for
        or flt(rule.discount_percentage) != 100
    ):
        return None

    if rule.valid_from and frappe.utils.getdate(rule.valid_from) > today:
        return None

    if rule.valid_upto:
        rule_end_date = frappe.utils.getdate(rule.valid_upto)

        if rule_end_date < today:
            return None

        end_dates.append(rule_end_date)

    item_exists = frappe.db.exists(
        "Pricing Rule Item Code",
        {
            "parent": rule.name,
            "item_code": "Teleconsultation",
        },
    )

    if not item_exists:
        return None

    effective_end_date = min(end_dates) if end_dates else None

    return {
        "coupon_name": coupon.name,
        "discount_pct": 100,
        "offer_end_date": (
            str(effective_end_date) if effective_end_date else None
        ),
    }

def get_active_teleconsultation_discount_pct():
    """
    Return the active Teleconsultation discount percentage.

    Preserves the existing Pricing Rule selection behaviour used by
    the practitioner search API.
    """
    active_discount_rule = frappe.db.sql(
        """
        SELECT pr.discount_percentage
        FROM `tabPricing Rule` pr
        INNER JOIN `tabPricing Rule Item Code` pri
            ON pri.parent = pr.name
        WHERE pri.item_code = %s
            AND pr.disable = 0
            AND pr.selling = 1
            AND IFNULL(pr.coupon_code_based, 0) = 0
            AND pr.apply_on = 'Item Code'
            AND pr.price_or_product_discount = 'Price'
            AND pr.rate_or_discount = 'Discount Percentage'
            AND pr.valid_from <= %s
            AND pr.valid_upto >= %s
        LIMIT 1
        """,
        ("Teleconsultation", nowdate(), nowdate()),
        as_dict=True,
    )

    if not active_discount_rule:
        return 0

    return flt(active_discount_rule[0].discount_percentage)


def validate_teleconsultation_coupon(coupon_code, allow_first_free=False):
    """
    Validate a Coupon Code and its linked Pricing Rule for Teleconsultation.

    The designated First Free Consultation coupon is reserved for the
    first-free booking flow and cannot be redeemed as a normal coupon.

    The Coupon Code row is locked to prevent concurrent redemptions
    from exceeding its configured maximum usage.
    """
    coupon_code = (coupon_code or "").strip()

    if not coupon_code:
        frappe.throw(
            "Please enter a coupon code.",
            frappe.ValidationError,
        )

    coupon_rows = frappe.db.sql(
        """
        SELECT name
        FROM `tabCoupon Code`
        WHERE coupon_code = %s
        FOR UPDATE
        """,
        (coupon_code,),
        as_dict=True,
    )

    if not coupon_rows:
        frappe.throw(
            "Invalid coupon code.",
            frappe.ValidationError,
        )

    coupon = frappe.get_doc("Coupon Code", coupon_rows[0].name)

    if (
        allow_first_free
        and coupon.name != FIRST_FREE_CONSULTATION_COUPON_NAME
    ):
        frappe.throw(
            "Invalid First Free Consultation coupon.",
            frappe.ValidationError,
        )

# Do not allow the first-free coupon through the normal coupon path.
    if (
        coupon.name == FIRST_FREE_CONSULTATION_COUPON_NAME
        and not allow_first_free
    ):
        frappe.throw(
            "This coupon is reserved for the First Free Consultation offer.",
            frappe.ValidationError,
        )

    if coupon.coupon_type != "Promotional":
        frappe.throw(
            "Only promotional coupon codes can be used for consultation discounts.",
            frappe.ValidationError,
        )

    today = frappe.utils.getdate(nowdate())

    if coupon.valid_from and frappe.utils.getdate(coupon.valid_from) > today:
        frappe.throw("This coupon code is not active yet.")

    if coupon.valid_upto and frappe.utils.getdate(coupon.valid_upto) < today:
        frappe.throw("This coupon code has expired.")

    maximum_use = frappe.utils.cint(coupon.maximum_use)
    used = frappe.utils.cint(coupon.used)

    if maximum_use > 0 and used >= maximum_use:
        frappe.throw("This coupon code has reached its usage limit.")

    if not coupon.pricing_rule:
        frappe.throw(
            "This coupon code does not have a linked Pricing Rule.",
            frappe.ValidationError,
        )

    rule = frappe.get_doc("Pricing Rule", coupon.pricing_rule)

    if (
        rule.disable
        or not rule.selling
        or not rule.coupon_code_based
        or rule.apply_on != "Item Code"
        or rule.price_or_product_discount != "Price"
        or rule.rate_or_discount != "Discount Percentage"
        or rule.applicable_for
    ):
        frappe.throw(
            "This coupon is not configured for Teleconsultation discounts.",
            frappe.ValidationError,
        )

    if rule.valid_from and frappe.utils.getdate(rule.valid_from) > today:
        frappe.throw("The Pricing Rule linked to this coupon is not active yet.")

    if rule.valid_upto and frappe.utils.getdate(rule.valid_upto) < today:
        frappe.throw("The Pricing Rule linked to this coupon has expired.")

    item_exists = frappe.db.exists(
        "Pricing Rule Item Code",
        {
            "parent": rule.name,
            "item_code": "Teleconsultation",
        },
    )

    if not item_exists:
        frappe.throw(
            "This coupon is not applicable to Teleconsultations.",
            frappe.ValidationError,
        )

    return {
        "coupon_name": coupon.name,
        "discount_pct": frappe.utils.flt(rule.discount_percentage),
    }


def calculate_consultation_prices(online_charge, discount_pct=0):
    """
    Calculate the original and discounted online consultation prices.

    Uses the existing WellNest pricing formula:
    - 25% markup on Practitioner.online_charge.
    - Round upward to the nearest 0.04.
    - Apply the active Pricing Rule discount and truncate to an integer.

    Returns:
        dict: original_price, discounted_price and discount_pct.
    """
    if online_charge is None:
        frappe.throw(
            "Online consultation fee is not configured for this practitioner.",
            frappe.ValidationError,
        )

    original_price = math.ceil(flt(online_charge) * 1.25 * 25) / 25

    discount_pct = flt(discount_pct)

    discounted_price = int(
        original_price * (1 - discount_pct / 100)
    )

    return {
        "original_price": original_price,
        "discounted_price": discounted_price,
        "discount_pct": discount_pct,
    }


def redeem_teleconsultation_coupon(coupon_name):
    """
    Increment Coupon Code usage for a successfully booked appointment.

    maximum_use = 0 means unlimited usage.
    The Coupon Code row is locked to prevent concurrent over-redemption.
    """
    coupon_rows = frappe.db.sql(
        """
        SELECT name, used, maximum_use
        FROM `tabCoupon Code`
        WHERE name = %s
        FOR UPDATE
        """,
        (coupon_name,),
        as_dict=True,
    )

    if not coupon_rows:
        frappe.throw("Coupon code no longer exists.")

    coupon = coupon_rows[0]
    used = frappe.utils.cint(coupon.used)
    maximum_use = frappe.utils.cint(coupon.maximum_use)

    if maximum_use > 0 and used >= maximum_use:
        frappe.throw("This coupon code has reached its usage limit.")

    frappe.db.set_value(
        "Coupon Code",
        coupon.name,
        "used",
        used + 1,
        update_modified=False,
    )


def release_teleconsultation_coupon(coupon_name):
    """
    Release one appointment redemption when an eligible appointment is cancelled.

    Never decrement the global Coupon Code usage counter below zero.
    """
    coupon_rows = frappe.db.sql(
        """
        SELECT name, used
        FROM `tabCoupon Code`
        WHERE name = %s
        FOR UPDATE
        """,
        (coupon_name,),
        as_dict=True,
    )

    if not coupon_rows:
        frappe.log_error(
            message=f"Coupon Code {coupon_name} was not found while releasing redemption.",
            title="Coupon Redemption Release Failed",
        )
        return

    coupon = coupon_rows[0]
    used = frappe.utils.cint(coupon.used)

    if used > 0:
        frappe.db.set_value(
            "Coupon Code",
            coupon.name,
            "used",
            used - 1,
            update_modified=False,
        )
