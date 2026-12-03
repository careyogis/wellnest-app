import json
import frappe
from frappe.rate_limiter import rate_limit


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=5, seconds=300)
def contactUs():
	data = frappe.form_dict
	email = data.get("email")

	if email and frappe.db.exists("CY Lead", {"email": email}):
		return {"status": "exists", "message": "You are already on the list!"}

	new_doc = frappe.get_doc(
		{
			"doctype": "CY Lead",
			"full_name": data.get("full_name"),
			"phone_number": data.get("phone"),
			"email": data.get("email"),
			"city": data.get("city"),
			"requirement": data.get("requirement"),
			"enquiry_details": data.get("enquiry"),
			"source": data.get("source") or "Website",
		}
	)

	new_doc.insert(ignore_permissions=True)
	return {"status": "success"}



@frappe.whitelist()
def get_customer_for_user(user=None):
    """Resolve the Customer associated with a User, email or mobile."""

    user = user or frappe.session.user

    if not user or user == "Guest":
        frappe.throw("Please log in to continue.")

    contact_name = None

    # First, resolve through the User field on Contact.
    if "@" in user:
        contact_name = frappe.db.get_value(
            "Contact",
            {"user": user},
            "name",
        )

    # Fallback: resolve through Contact Email.
    if not contact_name and "@" in user:
        contact_name = frappe.db.get_value(
            "Contact Email",
            {"email_id": user},
            "parent",
        )

    # Phone-number lookup.
    elif "@" not in user:
        phone = user.strip()
        if not phone.startswith("+91"):
            phone = "+91" + phone

        contact_name = frappe.db.get_value(
            "Contact Phone",
            {"phone": phone},
            "parent",
        )

    if not contact_name:
        return None

    return frappe.db.get_value(
        "Dynamic Link",
        {
            "link_doctype": "Customer",
            "parenttype": "Contact",
            "parent": contact_name,
        },
        "link_name",
    )



@frappe.whitelist()
def update_fcm_token():
	try:
		data = json.loads(frappe.request.data)
		fcm_token = data.get("fcm_token")

		if not fcm_token:
			frappe.throw("Missing fcm_token", title="Validation Error")

		# Use the session user's email so the client never needs to supply it,
		# and there is no risk of one user overwriting another's token.
		email_id = frappe.session.user

		contact_name = frappe.db.get_value(
			"Contact Email", {"email_id": email_id}, "parent"
		)

		if not contact_name:
			frappe.throw(f"Contact not found for {email_id}", title="Not Found")

		# Targeted single-field update — no need to load the full Contact doc.
		frappe.db.set_value("Contact", contact_name, "custom_fcm_token", fcm_token)

		frappe.logger().info(f"FCM Token updated for: {email_id}")
		return {"status": "success", "message": "FCM Token updated successfully"}

	except Exception as e:
		frappe.log_error(f"Exception: {str(e)}", "update_fcm_token")
		return {"status": "error", "message": str(e)}
