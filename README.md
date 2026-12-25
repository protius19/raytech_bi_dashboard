# BI Dashboard for Odoo 19

Build dashboards with 18 widget types from any Odoo model, and filter them at once.

| Odoo | Branch |
| --- | --- |
| 17 | [`17.0`](https://github.com/protius19/raytech_bi_dashboard/tree/17.0) |
| 18 | [`18.0`](https://github.com/protius19/raytech_bi_dashboard/tree/18.0) |
| 19 | [`19.0`](https://github.com/protius19/raytech_bi_dashboard/tree/19.0) |
| 20 | [`20.0`](https://github.com/protius19/raytech_bi_dashboard/tree/20.0) |

![Dashboard](raytech_bi_dashboard/static/description/dashboard.png)

- Bar, line and area charts, and bars combined with a line
- Donut, pie, polar area and radar charts, and funnels
- Scatter plots and bubble charts
- Numbers (KPI) compared with the previous period, and gauges with a target
- Pivot tables and heatmaps
- Lists of records, month calendars and text
- Dashboard filters by date, number and text, each connected to a field of every widget
- Download as Excel, CSV or image, and print or save the dashboard as PDF
- Automatic refresh
- Export a dashboard as a JSON file and import it in another database or Odoo version
- Widgets are built with the standard Odoo domain editor and a live preview.
- Every widget has its own allowed users and groups. Data follows the viewer's own access rights.
- Dashboards can be placed in any Odoo menu.
- Two roles: **User** (create and update) and **Administrator** (also delete, and manage menus).

![Filters](raytech_bi_dashboard/static/description/filter_text.png)

## Install

1. Clone the branch of your Odoo version and add the folder to `addons_path`.
2. Update the apps list and install **BI Dashboard**.
3. Give people a role in Settings > Users, under BI Dashboard.

## Tests

```
odoo-bin -d <test database> -i raytech_bi_dashboard --test-tags post_install/raytech_bi_dashboard --stop-after-init
```

License: LGPL-3. Support: mail@raytech.id
