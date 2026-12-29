import frappe
from frappe.model.document import Document


class WebsiteAnnouncement(Document):
    def on_update(self):
        frappe.db.after_commit.add(clear_announcement_cache)

    def after_delete(self):
        frappe.db.after_commit.add(clear_announcement_cache)


def clear_announcement_cache():
    """Invalidate cached website HTML."""
    frappe.cache.delete_value("website_page")