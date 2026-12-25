{
    "name": "BI Dashboard",
    "version": "19.0.1.3.0",
    "summary": "Dashboards from any Odoo model: 18 widget types, filters per dashboard, Excel, CSV and PDF, export and import between databases",
    "author": "Raytech Consultant",
    "website": "https://raytech.id",
    "support": "mail@raytech.id",
    "category": "Productivity",
    "license": "LGPL-3",
    "images": ["static/description/main_screenshot.png"],
    "depends": ["web"],
    "data": [
        "security/bi_security.xml",
        "security/ir.model.access.csv",
        "views/bi_widget_views.xml",
        "views/bi_transfer_views.xml",
        "views/bi_dashboard_views.xml",
        "views/bi_menus.xml",
    ],
    "demo": ["demo/bi_demo.xml"],
    "assets": {
        "web.assets_backend": [
            "raytech_bi_dashboard/static/src/**/*",
        ],
    },
    "uninstall_hook": "uninstall_hook",
    "installable": True,
    "application": True,
}
