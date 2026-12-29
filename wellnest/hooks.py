app_name = "wellnest"
app_title = "WellNest"
app_publisher = "www.careyogis.com"
app_description = "The Web Application for CareYogi home care service"
app_email = "info@careyogis.com"
app_license = "mit"
required_apps = ["frappe/erpnext@version-15", "frappe/payments@version-15", "resilient-tech/india_compliance@version-15"]



website_context = {
	"favicon": "/assets/wellnest/images/favicon/favicon.ico"
}

update_website_context = "wellnest.utils.website.update_website_context"

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/wellnest/css/wellnest.css"
# app_include_js = "/assets/wellnest/js/wellnest.js"

# include js, css files in header of web template
# web_include_css = "/assets/wellnest/css/wellnest.css"
# web_include_js = "/assets/wellnest/js/wellnest.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "wellnest/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "wellnest/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "wellnest.utils.jinja_methods",
# 	"filters": "wellnest.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "wellnest.install.before_install"
# after_install = "wellnest.install.after_install"

after_sync = "wellnest.utils.website_faq.initialize_faq_categories"

after_migrate = "wellnest.utils.website_faq.initialize_faq_categories"

# Uninstallation
# ------------

# before_uninstall = "wellnest.uninstall.before_uninstall"
# after_uninstall = "wellnest.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "wellnest.utils.before_app_install"
# after_app_install = "wellnest.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "wellnest.utils.before_app_uninstall"
# after_app_uninstall = "wellnest.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "wellnest.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
    "Terms and Conditions": {
        "on_update": "wellnest.utils.terms_and_conditions_versioning.validate_terms_immutability",
    },
    "Health Vault": {
        "after_insert": "wellnest.api.appointment_system_tracking.create_health_vault_patient_activity",
    },
    "Website Announcement": {
        "on_update": "wellnest.utils.website_announcement.invalidate_announcement_cache",
        "after_delete": "wellnest.utils.website_announcement.invalidate_announcement_cache",
    },
}

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"wellnest.tasks.all"
# 	],
# 	"daily": [
# 		"wellnest.tasks.daily"
# 	],
# 	"hourly": [
# 		"wellnest.tasks.hourly"
# 	],
# 	"weekly": [
# 		"wellnest.tasks.weekly"
# 	],
# 	"monthly": [
# 		"wellnest.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "wellnest.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "wellnest.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "wellnest.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
before_request = ["wellnest.config_override.inject_db_settings_into_conf"]
# after_request = ["wellnest.utils.after_request"]

# Job Events
# ----------
# before_job = ["wellnest.utils.before_job"]
# after_job = ["wellnest.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"wellnest.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

fixtures = ["State", "City", "Specialization", "Attendant Service", "Nursing Service", "Spoken Language", 
            "Medical Condition", "Lead Status", "Item Activity", "Symptom Specialty Map",
            "Service Mode", "Service Category", "Ownership Type", "Hospital Type", "Association Type", "Medical Degree", 
            "Medical Qualification", "Medical Specialty", "Medical Super Specialty", "Educational Institution",
        {"doctype": "Role", "filters": [["name", "in", ["Caregiver", "Doctor"]]]},
            # export only those records that match the filter from Custom Field table
        {"doctype": "Custom Field", "filters": [["module", "in", ["WellNest", "Health"]]]},
        {"doctype": "Client Script", "filters": [["module", "in", ["WellNest", "Health"]]]},
        {"doctype": "Print Format", "filters": [["name", "=", "Smart Prescription Print"]]},
        {"doctype": "Letter Head", "filters": [["name", "=", "Teleconsultation Prescription"]]},
        {"doctype": "Property Setter", "filters": [["name", "=", "Smart Prescription-workflow_state-options"]]},
        {"doctype": "Web Template", "filters": [["name", "in", [
         "Image and Text",
         "CareYogi Homepage Hero Slider",
         "CareYogi Contact Banner",
         "CareYogi Services Cards Section",
         "CareYogi Approach Section",
         "CareYogi Advantages Section",
         "CareYogi Contact Us Section",
         "CareYogi Blogs Section"
        ]]]}
        ]

website_route_rules = [
    {'from_route': '/caregiver-app/<path:app_path>', 'to_route': 'caregiver-app'},
    {'from_route': '/doctor-app/<path:app_path>', 'to_route': 'doctor-app'},
]

website_redirects = [
    {"source": "/caregiver-attendant", "target": "/home-healthcare"},
    {"source": "/nursing-care", "target": "/home-healthcare"},
    {"source": "/doctor-at-home", "target": "/doctor-consultation"},
    {"source": "/emergency-alert-response", "target": "/emergency-assistance"},
    {"source": "/physiotherapy", "target": "/home-healthcare"},
    {"source": "/speech-therapy", "target": "/home-healthcare"},
    {"source": "/dementia-care", "target": "/home-healthcare"},
    {"source": "/hospice-care", "target": "/home-healthcare"},
    {"source": "/palliative-care", "target": "/home-healthcare"},
    {"source": "/ayurveda", "target": "/home-healthcare"},
]


scheduler_events = {
    "all": [
        "wellnest.health.doctype.app_notification.app_notification.send_scheduled_pushes"
    ],
    "cron": {
        "*/30 * * * *": [
            "wellnest.api.notifications.send_prescription_sla_reminders"
        ],
        "*/10 * * * *": [
            "wellnest.api.notifications.send_doctor_whatsapp_alert",
            "wellnest.api.utils.sweep_unverified_appointments",
            "wellnest.api.notifications.send_patient_waiting_reminders",
        ],
        "0 2 * * 1": [
            "wellnest.services.payout.generate_weekly_payouts"
        ]
    }
}
