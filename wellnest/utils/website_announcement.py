import frappe


def clear_announcement_cache():
    """Invalidate cached website HTML."""
    frappe.cache.delete_value("website_page")


def invalidate_announcement_cache(doc, method=None):
    """Refresh website cache after announcement changes."""
    frappe.db.after_commit.add(clear_announcement_cache)
