import json
from datetime import datetime, timedelta

from freezegun import freeze_time

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged

from odoo.addons.raytech_bi_dashboard.models.bi_widget import CHART_TYPES

from .common import BiCommon


@tagged("post_install", "-at_install")
class TestTypes(BiCommon):

    def second(self, aggregator="sum", number=2):
        return {f"aggregator{number}": aggregator, f"measure{number}_id": self.field("partner_latitude")}

    def columns(self, *names):
        return [(0, 0, {"field_id": self.field(name), "sequence": i}) for i, name in enumerate(names)]

    def test_every_type_gives_data(self):
        needs = {
            "gauge": {"target_value": 10},
            "list": {"field_ids": self.columns("name")},
            "calendar": {"date_id": self.field("x_date")},
            "text": {"text_content": "Hello"},
        }
        for chart_type, _label in CHART_TYPES:
            with self.subTest(chart_type=chart_type):
                data = self.make(chart_type=chart_type, **needs.get(chart_type, {})).get_data()
                self.assertNotIn("error", data)
                self.assertEqual(data["chart_type"], chart_type)

    def test_types_without_group_or_model(self):
        Widget = self.env["raytech.bi.widget"]
        self.assertEqual(Widget.create({"name": "T", "chart_type": "text", "text_content": "Hi"}).get_data()["text"], "Hi")
        kpi = Widget.create({"name": "K", "chart_type": "kpi", "model_id": self.model.id})
        self.assertGreaterEqual(kpi.get_data()["value"], 4)
        for vals in ({}, {"model_id": self.model.id}):
            with self.assertRaises(ValidationError):
                Widget.create({"name": "B", "chart_type": "bar", **vals})

    def test_required_settings(self):
        for vals in (
            {"chart_type": "gauge"},
            {"chart_type": "list"},
            {"chart_type": "calendar"},
            {"chart_type": "calendar", "date_id": self.field("name")},
            {"chart_type": "kpi", "period": "month"},
            {"chart_type": "combo", "aggregator2": "sum"},
            {"chart_type": "bubble", "aggregator3": "sum"},
            {"chart_type": "funnel", **self.lat("avg")},
            {"chart_type": "pie", **self.lat("max")},
        ):
            with self.subTest(vals=vals), self.assertRaises(ValidationError):
                self.make(**vals)

    def test_leftovers_of_another_type_are_ignored(self):
        widget = self.make(chart_type="bar", **self.lat("avg"))
        widget.write({"chart_type": "calendar", "date_id": self.field("x_date")})
        self.assertNotIn("error", widget.get_data())

    def test_selection_keeps_the_order_of_its_options(self):
        for partner, kind in zip(self.partners, ("private", "invoice", "delivery", "invoice")):
            partner.type = kind if kind != "private" else "other"
        data = self.make(chart_type="funnel", groupby_id=self.field("type"), sort_by="label").get_data()
        options = [key for key, _label in self.env["res.partner"]._fields["type"]._description_selection(self.env)]
        self.assertEqual([json.loads(row["key"]) for row in data["rows"]],
                         [key for key in options if key in ("other", "invoice", "delivery")])

    def test_combo_and_bubble_measures(self):
        data = self.make(chart_type="bubble", **self.second("sum"), **self.second("avg", 3)).get_data()
        rows = {row["label"]: [row["total"], *row["extra"]] for row in data["rows"]}
        self.assertEqual(rows, {"Indonesia": [2, 30, 15], "Singapore": [1, 40, 40], "None": [1, 5, 5]})
        self.assertEqual(data["extra_totals"], [75, 18.75])
        self.assertEqual(len(data["measures"]), 3)

    def test_combo_keeps_empty_periods(self):
        data = self.make(chart_type="combo", groupby_id=self.field("x_date"), sort_by="label", **self.second(),
                         domain="[('ref', '=', 'bi-test'), ('x_date', '!=', False)]").get_data()
        self.assertEqual([(row["total"], row["extra"][0]) for row in data["rows"]], [(2, 30), (0, 0), (0, 0), (1, 40)])

    @freeze_time("2026-04-11 10:00:00")
    def test_kpi_compares_the_same_stretch(self):
        P = self.env["res.partner"]
        P.create([{"name": day, "ref": "bi-kpi", "x_date": day} for day in (
            "2026-04-01", "2026-04-11", "2026-04-12", "2026-03-01", "2026-03-11", "2026-03-12", "2026-03-31")])
        widget = self.make(chart_type="kpi", period="month", date_id=self.field("x_date"), domain="[('ref', '=', 'bi-kpi')]")
        data = widget.get_data()
        self.assertEqual((data["value"], data["previous"]["value"]), (2, 2))
        self.assertEqual(P.search_count(data["domain"]), 2)
        for period, value in (("day", 1), ("quarter", 2), ("year", 6)):
            widget.period = period
            self.assertEqual(widget.get_data()["value"], value, period)

    def test_kpi_uses_local_midnight(self):
        with freeze_time("2026-04-10 18:00:00"):  # 01:00 on the 11th in Jakarta
            partners = self.env["res.partner"].create([{"name": n, "ref": "bi-tz"} for n in "ab"])
            for partner, moment in zip(partners, ("2026-04-10 16:59:00", "2026-04-10 17:01:00")):
                self.env.cr.execute("UPDATE res_partner SET create_date = %s WHERE id = %s", [moment, partner.id])
            widget = self.make(chart_type="kpi", period="day", date_id=self.field("create_date"),
                               domain="[('ref', '=', 'bi-tz')]").with_context(tz="Asia/Jakarta")
            self.assertEqual(widget.get_data()["value"], 1)

    def test_gauge_counts_only_the_period(self):
        with freeze_time("2026-01-15"):
            data = self.make(chart_type="gauge", target_value=60, period="month", date_id=self.field("x_date"),
                             **self.lat()).get_data()
        self.assertEqual((data["value"], data["target"]), (10, 60))

    def test_list(self):
        widget = self.make(chart_type="list", row_limit=3, order_id=self.field("partner_latitude"), order_desc=True,
                           field_ids=self.columns("name", "country_id", "category_id", "type", "x_date"))
        data = widget.get_data()
        self.assertEqual([column["name"] for column in data["list_columns"]],
                         ["name", "country_id", "category_id", "type", "x_date"])
        self.assertEqual([record["name"] for record in data["records"]], ["P3", "P2", "P1"])
        self.assertTrue(data["more_records"])
        self.assertEqual(data["records"][2]["category_id"], "BI Blue, BI Red")
        self.assertEqual(data["records"][0]["country_id"], (self.country_sg.id, "Singapore"))
        self.assertEqual(len(widget.copy().field_ids), 5)

    def test_list_follows_viewer_rights(self):
        params = self.env["ir.model"]._get("ir.config_parameter")
        widget = self.env["raytech.bi.widget"].create({
            "name": "S", "chart_type": "list", "model_id": params.id, "access_type": "all",
            "field_ids": [(0, 0, {"field_id": self.env["ir.model.fields"]._get("ir.config_parameter", "value").id})]})
        self.assertTrue(widget.get_data()["records"])
        self.assertEqual(list(widget.with_user(self.user_b).get_data()), ["error"])

    def test_calendar(self):
        widget = self.make(self.user_a, chart_type="calendar", date_id=self.field("x_date"))
        events = widget.get_events("2026-01-01", "2026-02-01")["events"]
        self.assertEqual([(e["title"], e["start"]) for e in events], [("P1", "2026-01-10"), ("P2", "2026-01-20")])
        self.assertEqual(widget.get_events("2026-02-01", "2026-03-01")["events"], [])
        with self.assertRaises(AccessError):
            widget.with_user(self.user_b).get_events("2026-01-01", "2026-02-01")

    def test_calendar_with_end_date(self):
        today = datetime.now()
        widget = self.make(chart_type="calendar", date_id=self.field("x_date"), date_end_id=self.field("create_date"))
        first = (today - timedelta(days=1)).strftime("%Y-%m-%d")
        last = (today + timedelta(days=2)).strftime("%Y-%m-%d")
        titles = [event["title"] for event in widget.get_events(first, last)["events"]]
        expected = self.partners.filtered(lambda p: p.x_date and p.x_date <= today.date()).sorted("x_date").mapped("name")
        self.assertEqual(titles, expected)

    def test_columns_follow_widget_access(self):
        widget = self.make(self.user_a, chart_type="list", field_ids=self.columns("name"))
        column = widget.field_ids.with_user(self.user_b)
        with self.assertRaises(AccessError):
            column.unlink()
        widget.user_ids = [(4, self.user_b.id)]
        widget.with_user(self.user_b).write({"field_ids": [(2, column.id), *self.columns("city")]})
        self.assertEqual(widget.field_ids.field_id.name, "city")

    def test_preview(self):
        Widget = self.env["raytech.bi.widget"].with_user(self.user_a)
        vals = self.widget_vals(chart_type="list", row_limit=10, field_ids=self.columns("name", "city"))
        data = Widget.preview_data(vals)
        self.assertEqual([column["name"] for column in data["list_columns"]], ["name", "city"])
        vals = self.widget_vals(chart_type="calendar", date_id=self.field("x_date"))
        self.assertEqual(len(Widget.preview_events(vals, "2026-01-01", "2026-02-01")["events"]), 2)
        self.assertIn("error", Widget.preview_events({"chart_type": "calendar"}, "2026-01-01", "2026-02-01"))
