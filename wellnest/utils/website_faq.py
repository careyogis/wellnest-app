import frappe


def initialize_faq_categories():
    """Initialize default FAQ categories only once."""

    key = "wellnest_faq_categories_initialized"

    if frappe.db.get_global(key) == "1":
        return

    categories = (
        ("General", 1),
        ("Consultation", 2),
        ("Family Doctor", 3),
        ("Medicine Delivery", 4),
    )

    for name, order in categories:
        if not frappe.db.exists("CY FAQ Category", name):
            frappe.get_doc({
                "doctype": "CY FAQ Category",
                "category_name": name,
                "display_order": order,
            }).insert(ignore_permissions=True)

    frappe.db.set_global(key, "1")
