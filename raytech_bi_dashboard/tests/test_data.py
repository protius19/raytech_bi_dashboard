from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import BiCommon


@tagged("post_install", "-at_install")
class TestData(BiCommon):

    def rows(self, data):
        self.assertNotIn("error", data)
        return [(row["label"], row["total"]) for row in data["rows"]]

    def test_bar_count(self):
        data = self.make().get_data()
        self.assertEqual(self.rows(data), [("Indonesia", 2), ("Singapore", 1), ("None", 1)])
        self.assertEqual(data["grand_total"], 4)
        self.assertTrue(data["measures"][0]["is_integer"])

    def test_sum_and_order(self):
        self.assertEqual(self.rows(self.make(**self.lat()).get_data()),
                         [("Singapore", 40), ("Indonesia", 30), ("None", 5)])
        self.assertEqual(self.rows(self.make(sort_by="value_asc", **self.lat()).get_data()),
                         [("None", 5), ("Indonesia", 30), ("Singapore", 40)])

    def test_average_total_is_not_a_sum_of_averages(self):
        data = self.make(**self.lat("avg")).get_data()
        self.assertEqual(dict(self.rows(data))["Indonesia"], 15)
        self.assertEqual(data["grand_total"], 18.75)

    def test_pivot(self):
        data = self.make(chart_type="pivot", column_id=self.field("type"), **self.lat()).get_data()
        labels = [column["label"] for column in data["columns"]]
        table = {row["label"]: dict(zip(labels, cells)) for row, cells in zip(data["rows"], data["cells"])}
        contact = dict(self.env["res.partner"]._fields["type"]._description_selection(self.env))["contact"]
        invoice = dict(self.env["res.partner"]._fields["type"]._description_selection(self.env))["invoice"]
        self.assertEqual(table["Indonesia"], {contact: 10, invoice: 20})
        self.assertEqual(table["Singapore"], {contact: 40, invoice: None})
        self.assertEqual({c["label"]: c["total"] for c in data["columns"]}, {contact: 55, invoice: 20})

    def test_pivot_totals_include_hidden_rows(self):
        data = self.make(chart_type="pivot", column_id=self.field("type"), row_limit=1, **self.lat()).get_data()
        self.assertEqual(len(data["rows"]), 1)
        self.assertTrue(data["more_rows"])
        self.assertEqual(data["columns"][0]["total"], 55)
        self.assertEqual(data["grand_total"], 75)

    def test_periods_without_records_are_shown(self):
        data = self.make(groupby_id=self.field("x_date"), sort_by="label",
                         domain="[('ref', '=', 'bi-test'), ('x_date', '!=', False)]").get_data()
        self.assertEqual([row["total"] for row in data["rows"]], [2, 0, 0, 1])

    def test_date_limit_keeps_latest(self):
        data = self.make(groupby_id=self.field("x_date"), sort_by="label", row_limit=2,
                         domain="[('ref', '=', 'bi-test'), ('x_date', '!=', False)]").get_data()
        self.assertEqual([row["total"] for row in data["rows"]], [0, 1])

    def test_wrong_date_does_not_explode(self):
        self.partners[0].x_date = "0202-01-01"
        data = self.make(groupby_id=self.field("x_date"), groupby_interval="day", sort_by="label", row_limit=500).get_data()
        self.assertLess(len(data["rows"]), 10)

    def test_date_as_columns(self):
        data = self.make(chart_type="pivot", column_id=self.field("x_date"), column_interval="quarter").get_data()
        self.assertEqual(sum(sum(v or 0 for v in cells) for cells in data["cells"]), 4)

    def test_donut_folds_small_slices(self):
        data = self.make(chart_type="donut", row_limit=1, **self.lat()).get_data()
        self.assertEqual(self.rows(data), [("Singapore", 40), ("Other", 35)])

    def test_series_fold_keeps_height(self):
        names = [f"City {i:02d}" for i in range(12)]
        self.env["res.partner"].create([
            {"name": n, "city": n, "ref": "bi-many", "country_id": self.country_id.id} for n in names])
        data = self.make(domain="[('ref', '=', 'bi-many')]", column_id=self.field("city")).get_data()
        self.assertEqual(len(data["columns"]), 8)
        self.assertEqual(sum(data["cells"][0]), 12)
        self.assertEqual(data["cells"][0][-1], 5)

    def test_many2many_group(self):
        data = self.make(groupby_id=self.field("category_id")).get_data()
        self.assertEqual(dict(self.rows(data)), {"BI Red": 2, "BI Blue": 1, "None": 2})
        self.assertEqual(data["grand_total"], 4)

    def test_group_domains_match_their_totals(self):
        """Opening the records behind a bar gives exactly the counted records."""
        for name in ("country_id", "category_id", "type", "x_date", "create_date", "is_company", "city", "color"):
            data = self.make(groupby_id=self.field(name)).get_data()
            self.assertNotIn("error", data, name)
            for row in data["rows"]:
                count = self.env["res.partner"].search_count(data["domain"] + row["domain"])
                self.assertEqual(count, row["total"], f"{name}: {row['label']}")

    def test_dynamic_domain(self):
        widget = self.make(domain="[('ref', '=', 'bi-test'), ('create_uid', '=', uid), "
                                  "('create_date', '>=', (context_today() - relativedelta(days=2)).strftime('%Y-%m-%d'))]")
        self.assertEqual(widget.get_data()["grand_total"], 4)

    def test_empty(self):
        for chart_type in ("bar", "donut", "pivot"):
            data = self.make(domain="[('id', '=', 0)]", chart_type=chart_type).get_data()
            self.assertEqual(data["rows"], [])

    def test_validation(self):
        for vals in (
            {"domain": "[('no_such_field', '=', 1)]"},
            {"domain": "__import__('os')"},
            {"aggregator": "sum"},
            {"chart_type": "donut", **self.lat("avg")},
            {"column_id": self.field("country_id")},
            {"groupby_id": self.env["ir.model.fields"]._get("res.users", "login").id},
        ):
            with self.subTest(vals=vals), self.assertRaises(ValidationError):
                self.make(**vals)

    def test_preview(self):
        Widget = self.env["raytech.bi.widget"].with_user(self.user_a)
        data = Widget.preview_data(self.widget_vals(chart_type="bar", row_limit=10, sort_by="value_desc", aggregator="count"))
        self.assertEqual(data["grand_total"], 4)
        self.assertIn("error", Widget.preview_data({"model_id": self.model.id}))
        self.assertIn("error", Widget.preview_data(self.widget_vals(domain="[('nope', '=', 1)]")))

    def test_available_fields(self):
        widget = self.make(self.user_a)
        names = widget.available_groupby_ids.mapped("name")
        self.assertIn("country_id", names)
        self.assertNotIn("contact_address", names)
        self.assertIn("partner_latitude", widget.available_measure_ids.mapped("name"))
        self.assertIn(self.model, widget.available_model_ids)
        self.assertNotIn("ir.config_parameter", widget.available_model_ids.mapped("model"))
        # fields inherited from another model can be used too
        groupable, _measures = self.env["raytech.bi.widget"]._get_usable_fields("res.users")
        self.assertIn("country_id", groupable)
        self.assertNotIn("password", groupable)
