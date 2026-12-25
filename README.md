# BI Dashboard for Odoo 17

Build bar charts, donuts and pivot tables from any Odoo model and put them on dashboards.

![Dashboard](raytech_bi_dashboard/static/description/dashboard.png)

- Widgets are built with the standard Odoo domain editor and a live preview.
- Every widget has its own list of allowed users. Data follows the viewer's own access rights.
- Dashboards can be placed in any Odoo menu.
- Two roles: **User** (create and update) and **Administrator** (also delete, and manage menus).

## Install

1. Clone branch `17.0` and add the folder to `addons_path`.
2. Update the apps list and install **BI Dashboard**.
3. Give people a role in Settings > Users, under BI Dashboard.

## Tests

```
odoo-bin -d <test database> -i raytech_bi_dashboard --test-tags post_install/raytech_bi_dashboard --stop-after-init
```

License: LGPL-3. Support: mail@raytech.id
