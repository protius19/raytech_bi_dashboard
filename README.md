# BI Dashboard for Odoo 17

Build dashboards with 18 widget types from any Odoo model.

![Dashboard](raytech_bi_dashboard/static/description/dashboard.png)

- Bar, line and area charts, and bars combined with a line
- Donut, pie, polar area and radar charts, and funnels
- Scatter plots and bubble charts
- Numbers (KPI) compared with the previous period, and gauges with a target
- Pivot tables and heatmaps
- Lists of records, month calendars and text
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
