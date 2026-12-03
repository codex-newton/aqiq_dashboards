app_name = "aqiq_dashboards"
app_title = "Aqiq Dashboards"
app_publisher = "Aqiq Solutions Limited"
app_description = "Professional Executive, Sales, Procurement, Stock and Accounting dashboards for ERPNext"
app_email = "info@aqiqsolutions.com"
app_license = "mit"

required_apps = ["frappe/erpnext"]

# dashboard roles (Executive Dashboard, Sales Dashboard, ...)
after_install = "aqiq_dashboards.setup.after_install"
after_migrate = ["aqiq_dashboards.setup.after_migrate"]

# No app_include_js / app_include_css: like the harvesting dashboard, every page ships its
# own .js and .css with the page (generated from page_src/ by build_pages.py).
