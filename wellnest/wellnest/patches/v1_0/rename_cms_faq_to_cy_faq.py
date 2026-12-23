import frappe


def execute():
    old_name = "CMS FAQ Test"
    new_name = "CY FAQ"

    old_exists = frappe.db.exists("DocType", old_name)
    new_exists = frappe.db.exists("DocType", new_name)

    if not old_exists:
        return

    if new_exists:
        frappe.throw(
            "Cannot rename CMS FAQ Test to CY FAQ: "
            "both DocTypes already exist."
        )

    frappe.rename_doc(
        "DocType",
        old_name,
        new_name,
        force=True,
        merge=False,
        ignore_permissions=True,
        show_alert=False,
        rebuild_search=False,
    )