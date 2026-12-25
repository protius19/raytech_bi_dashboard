import datetime as dt
import json
import logging

import psycopg2
import pytz
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.osv import expression
from odoo.tools import date_utils, format_date, get_lang
from odoo.tools.safe_eval import datetime as safe_datetime
from odoo.tools.safe_eval import dateutil as safe_dateutil
from odoo.tools.safe_eval import safe_eval
from odoo.tools.safe_eval import time as safe_time

_logger = logging.getLogger(__name__)

GROUPABLE_TYPES = ("many2one", "many2many", "selection", "char", "boolean", "integer", "date", "datetime")
DATE_TYPES = ("date", "datetime")
MEASURE_TYPES = ("integer", "float", "monetary")

INTERVALS = [
    ("day", "Day"),
    ("week", "Week"),
    ("month", "Month"),
    ("quarter", "Quarter"),
    ("year", "Year"),
]
INTERVAL_DAYS = {"day": 1, "week": 7, "month": 28, "quarter": 90, "year": 365}

CHART_TYPES = [
    ("bar", "Bar Chart"),
    ("line", "Line Chart"),
    ("area", "Area Chart"),
    ("combo", "Bar and Line Chart"),
    ("donut", "Donut Chart"),
    ("pie", "Pie Chart"),
    ("polar", "Polar Area Chart"),
    ("radar", "Radar Chart"),
    ("funnel", "Funnel"),
    ("scatter", "Scatter Plot"),
    ("bubble", "Bubble Chart"),
    ("kpi", "Number (KPI)"),
    ("gauge", "Gauge"),
    ("pivot", "Pivot Table"),
    ("heatmap", "Heatmap Table"),
    ("list", "List of Records"),
    ("calendar", "Calendar"),
    ("text", "Text"),
]
# What each type needs. The form shows and hides its fields by the same lists.
GROUPED_TYPES = ("bar", "line", "area", "combo", "donut", "pie", "polar", "radar", "funnel", "scatter", "bubble",
                 "pivot", "heatmap")
SPLIT_TYPES = ("bar", "line", "area", "radar", "pivot", "heatmap")
TABLE_TYPES = ("pivot", "heatmap")
SLICE_TYPES = ("donut", "pie", "polar")
SHARE_TYPES = ("donut", "pie", "funnel")  # parts of a whole, or of the first step
NUMBER_TYPES = ("kpi", "gauge")
SECOND_MEASURE_TYPES = ("combo", "scatter", "bubble")
MEASURED_TYPES = GROUPED_TYPES + NUMBER_TYPES

AGGREGATORS = [
    ("count", "Number of records"), ("sum", "Sum"), ("avg", "Average"), ("min", "Minimum"), ("max", "Maximum")]
LIST_TYPES = ("char", "text", "integer", "float", "monetary", "boolean", "date", "datetime", "selection",
              "many2one", "many2many", "one2many")
MAX_EVENTS = 1000
MAX_EXPORT = 10000

# The chart palette has 8 colours, and colours are never reused for another series.
CHART_SERIES = 8
PIVOT_COLUMNS = 50
MAX_ROWS = 500
ACCESS_FIELDS = {"access_type", "user_ids", "group_ids", "user_id"}


class BiWidget(models.Model):
    _name = "raytech.bi.widget"
    _description = "BI Widget"
    _order = "name, id"

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
    user_id = fields.Many2one(
        "res.users", string="Owner", default=lambda self: self.env.user, required=True, index=True)

    # Data
    model_id = fields.Many2one(
        "ir.model", string="Data Source", ondelete="cascade",
        help="The kind of records this widget reads.")
    model_name = fields.Char(related="model_id.model", string="Model Name")
    domain = fields.Char(
        string="Filter", default="[]", required=True,
        help="Only records that match these conditions are counted.")

    # Presentation
    chart_type = fields.Selection(
        CHART_TYPES, string="Show As", default="bar", required=True)
    aggregator = fields.Selection(
        AGGREGATORS, string="Calculate", default="count", required=True)
    measure_id = fields.Many2one(
        "ir.model.fields", string="Of Field", ondelete="cascade",
        help="The number to add up, average, or compare.")
    groupby_id = fields.Many2one(
        "ir.model.fields", string="Group By", ondelete="cascade",
        help="One bar, slice or row for every value of this field.")
    groupby_type = fields.Selection(related="groupby_id.ttype", string="Group By Type")
    groupby_interval = fields.Selection(INTERVALS, string="Period", default="month")
    column_id = fields.Many2one(
        "ir.model.fields", string="Split By", ondelete="set null",
        help="Optional second field: the coloured series of a bar chart, or the columns of a pivot table.")
    column_type = fields.Selection(related="column_id.ttype", string="Split By Type")
    column_interval = fields.Selection(INTERVALS, string="Split Period", default="month")
    sort_by = fields.Selection(
        [("value_desc", "Highest value first"), ("value_asc", "Lowest value first"), ("label", "By name, date or stage")],
        default="value_desc", required=True)
    row_limit = fields.Integer(
        string="Maximum Groups", default=12, required=True,
        help="How many bars, slices or rows to show. When grouped by date, the most recent periods are kept.")
    stacked = fields.Boolean(default=True, help="Stack the series on top of each other instead of side by side.")
    horizontal = fields.Boolean(help="Draw the bars from left to right. Easier to read with long names.")

    # Second and third number: the line of a combined chart, or the position and size of a point
    aggregator2 = fields.Selection(AGGREGATORS, string="Second Calculation", default="count", required=True)
    measure2_id = fields.Many2one("ir.model.fields", string="Of Second Field", ondelete="cascade")
    aggregator3 = fields.Selection(AGGREGATORS, string="Bubble Size", default="count", required=True)
    measure3_id = fields.Many2one("ir.model.fields", string="Size Of Field", ondelete="cascade")
    second_axis = fields.Boolean(
        string="Separate Axis", help="Give the line its own scale on the right. "
        "Use it only when the two numbers have different units, because the heights can then not be compared.")

    # Number and gauge
    date_id = fields.Many2one(
        "ir.model.fields", string="Date Field", ondelete="cascade",
        help="The date that decides in which period, or on which day, a record belongs.")
    period = fields.Selection(
        [("day", "Today"), ("week", "This week"), ("month", "This month"), ("quarter", "This quarter"),
         ("year", "This year")],
        string="Only Count", help="Counts from the start of the period until now. Leave empty to count everything.")
    higher_is_better = fields.Boolean(
        default=True, help="Shows an increase as good news. Turn it off for numbers such as costs or complaints.")
    target_value = fields.Float(string="Target")

    # List, calendar and text
    field_ids = fields.One2many("raytech.bi.widget.field", "widget_id", string="Columns", copy=True)
    order_id = fields.Many2one("ir.model.fields", string="Order By", ondelete="set null")
    order_desc = fields.Boolean(string="Descending", default=True)
    date_end_id = fields.Many2one(
        "ir.model.fields", string="End Date Field", ondelete="set null",
        help="Optional. Shows records as a bar from start to end.")
    text_content = fields.Text(string="Text", translate=True)

    # Access
    access_type = fields.Selection(
        [("selected", "Owner and selected users or groups"), ("all", "All BI users")],
        string="Who Can Access", default="selected", required=True)
    user_ids = fields.Many2many(
        "res.users", "raytech_bi_widget_users_rel", "widget_id", "user_id", string="Allowed Users",
        domain=lambda self: self._domain_user_ids())
    group_ids = fields.Many2many(
        "res.groups", "raytech_bi_widget_groups_rel", "widget_id", "group_id", string="Allowed Groups",
        help="Everyone in these groups who has a BI Dashboard role can open and update this widget.")
    can_change_access = fields.Boolean(compute="_compute_can_change_access")

    line_ids = fields.One2many("raytech.bi.dashboard.line", "widget_id", string="Dashboards")

    # Choices offered in the form
    available_model_ids = fields.Many2many("ir.model", compute="_compute_available_model_ids")
    available_groupby_ids = fields.Many2many("ir.model.fields", compute="_compute_available_field_ids")
    available_measure_ids = fields.Many2many("ir.model.fields", compute="_compute_available_field_ids")

    available_date_ids = fields.Many2many("ir.model.fields", compute="_compute_available_field_ids")
    available_order_ids = fields.Many2many("ir.model.fields", compute="_compute_available_field_ids")
    available_list_ids = fields.Many2many("ir.model.fields", compute="_compute_available_field_ids")

    _sql_constraints = [
        ("row_limit_range", f"CHECK(row_limit BETWEEN 1 AND {MAX_ROWS})",
         f"Maximum Groups must be between 1 and {MAX_ROWS}."),
    ]

    @api.model
    def _domain_user_ids(self):
        group = self.env.ref("raytech_bi_dashboard.group_bi_user", raise_if_not_found=False)
        return [("groups_id", "in", group.ids)] if group else []

    # ------------------------------------------------------------------
    # Choices and validation
    # ------------------------------------------------------------------

    @api.depends("model_id")
    @api.depends_context("uid")
    def _compute_available_model_ids(self):
        names = [
            name for name, model in self.env.items()
            if not model._abstract and not model._transient
            and model.check_access_rights("read", raise_exception=False)
        ]
        self.available_model_ids = self.env["ir.model"].sudo().search([("model", "in", names)]).ids

    @api.depends("model_id")
    @api.depends_context("uid")
    def _compute_available_field_ids(self):
        for widget in self:
            groupable, measurable = widget._get_usable_fields(widget.model_name)
            Fields = self.env["ir.model.fields"].sudo()
            domain = [("model_id", "=", widget.model_id.id)]
            widget.available_groupby_ids = Fields.search(domain + [("name", "in", groupable)]).ids
            widget.available_measure_ids = Fields.search(domain + [("name", "in", measurable)]).ids
            widget.available_date_ids = Fields.search(
                domain + [("name", "in", groupable), ("ttype", "in", DATE_TYPES)]).ids
            widget.available_order_ids = Fields.search(
                domain + [("name", "in", groupable + measurable), ("ttype", "!=", "many2many")]).ids
            widget.available_list_ids = Fields.search(
                domain + [("name", "in", widget._get_list_field_names(widget.model_name))]).ids

    @api.model
    def _get_usable_fields(self, model_name):
        """Names of the fields of a model that can be grouped by, and that can be calculated with."""
        if not model_name or model_name not in self.env:
            return [], []
        Model = self.env[model_name]
        groupable, measurable = [], []
        # fields_get leaves out the fields the user has no access to
        for name in Model.fields_get(attributes=["type"]):
            field = Model._fields.get(name)  # res.users adds fields that only exist in fields_get
            if not field or not field.base_field.store:
                continue
            base = field.base_field
            if field.type in GROUPABLE_TYPES and (base.column_type or field.type == "many2many") and name != "id":
                groupable.append(name)
            if field.type in MEASURE_TYPES and base.column_type and field.group_operator:
                measurable.append(name)
        return groupable, measurable

    @api.model
    def _get_list_field_names(self, model_name):
        if not model_name or model_name not in self.env:
            return []
        Model = self.env[model_name]
        return [name for name in Model.fields_get(attributes=["type"])
                if name in Model._fields and Model._fields[name].type in LIST_TYPES]

    @api.depends_context("uid")
    @api.depends("user_id")
    def _compute_can_change_access(self):
        is_admin = self._is_bi_admin()
        for widget in self:
            widget.can_change_access = is_admin or not widget._origin or widget._origin.user_id == self.env.user

    @api.model
    def _is_bi_admin(self):
        return self.env.su or self.env.user.has_group("raytech_bi_dashboard.group_bi_admin")

    @api.onchange("model_id")
    def _onchange_model_id(self):
        if self._origin.model_id == self.model_id and self._origin.model_id:
            return
        self.domain = "[]"
        self.measure_id = self.measure2_id = self.measure3_id = self.groupby_id = self.column_id = False
        self.date_id = self.date_end_id = self.order_id = False
        self.field_ids = [(5,)]

    @api.onchange("aggregator")
    def _onchange_aggregator(self):
        if self.aggregator == "count":
            self.measure_id = False

    @api.onchange("aggregator2")
    def _onchange_aggregator2(self):
        if self.aggregator2 == "count":
            self.measure2_id = False

    @api.onchange("aggregator3")
    def _onchange_aggregator3(self):
        if self.aggregator3 == "count":
            self.measure3_id = False

    @api.onchange("groupby_id")
    def _onchange_groupby_id(self):
        if self.groupby_id:
            self.sort_by = "label" if self.groupby_id.ttype in DATE_TYPES else "value_desc"

    @api.constrains("model_id", "groupby_id", "column_id", "measure_id", "aggregator", "chart_type",
                    "groupby_interval", "column_interval", "aggregator2", "measure2_id", "aggregator3", "measure3_id",
                    "date_id", "date_end_id", "period", "target_value", "field_ids", "order_id")
    def _check_configuration(self):
        for widget in self:
            widget._validate_configuration()

    @api.constrains("domain", "model_id")
    def _check_domain(self):
        for widget in self.filtered("model_id"):
            try:
                # Only builds the query. sudo: the owner may filter on more than the editor can read.
                self.env[widget.model_name].sudo()._search(widget._eval_domain())
            except UserError:
                raise
            except Exception as error:
                raise ValidationError(_("The filter of widget %(name)s is not valid: %(error)s",
                                        name=widget.name, error=error)) from error

    def _get_measures(self):
        """The numbers this type of widget uses, as a list of (aggregator, field)."""
        measures = [(self.aggregator, self.measure_id)] if self.chart_type in MEASURED_TYPES else []
        if self.chart_type in SECOND_MEASURE_TYPES:
            measures.append((self.aggregator2, self.measure2_id))
        if self.chart_type == "bubble":
            measures.append((self.aggregator3, self.measure3_id))
        return measures

    def _validate_configuration(self):
        """Check only what the chosen type uses: other fields may keep values of a type chosen before."""
        self.ensure_one()
        kind = self.chart_type
        if kind == "text":
            return
        if not self.model_name or self.model_name not in self.env:
            raise ValidationError(_("Choose a data source first."))
        grouped = kind in GROUPED_TYPES
        groupby = self.groupby_id if grouped else self.groupby_id.browse()
        column = self.column_id if kind in SPLIT_TYPES else self.column_id.browse()
        date = self.date_id if kind == "calendar" or kind in NUMBER_TYPES else self.date_id.browse()
        date_end = self.date_end_id if kind == "calendar" else self.date_end_id.browse()
        listed = (self.field_ids.field_id | self.order_id) if kind == "list" else self.order_id.browse()

        if grouped and not groupby:
            raise ValidationError(_("Choose a field to group by."))
        measured = self.env["ir.model.fields"]
        for aggregator, field in self._get_measures():
            if aggregator == "count":
                continue
            if not field:
                raise ValidationError(_("Choose the field to calculate with."))
            if field.ttype not in MEASURE_TYPES:
                raise ValidationError(_("%s is not a number.", field.field_description))
            measured |= field
        for field in groupby | column | measured | date | date_end | listed:
            if field.model_id != self.model_id:
                raise ValidationError(_("Field %(field)s does not belong to %(model)s.",
                                        field=field.field_description, model=self.model_id.name))
        for field in groupby | column:
            if field.ttype not in GROUPABLE_TYPES:
                raise ValidationError(_("Records cannot be grouped by %s.", field.field_description))
        for field in date | date_end:
            if field.ttype not in DATE_TYPES:
                raise ValidationError(_("%s is not a date.", field.field_description))
        if column and column == groupby:
            raise ValidationError(_("Group By and Split By must be different fields."))
        if groupby.ttype in DATE_TYPES and not self.groupby_interval \
                or column.ttype in DATE_TYPES and not self.column_interval:
            raise ValidationError(_("Choose a period for the date field."))
        if kind in SHARE_TYPES and self.aggregator not in ("count", "sum"):
            raise ValidationError(_("This chart shows parts of a whole, so it needs a number of records or a sum."))
        if kind in NUMBER_TYPES and self.period and not date:
            raise ValidationError(_("Choose the date field for the period."))
        if kind == "calendar" and not date:
            raise ValidationError(_("Choose the date field for the calendar."))
        if kind == "gauge" and self.target_value <= 0:
            raise ValidationError(_("The target of a gauge must be higher than zero."))
        if kind == "list" and not self.field_ids:
            raise ValidationError(_("Add at least one column to the list."))

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        if not self._is_bi_admin():
            for vals in vals_list:
                if vals.get("user_id", self.env.uid) != self.env.uid:
                    raise AccessError(_("Only a BI administrator can create widgets for someone else."))
        return super().create(vals_list)

    def write(self, vals):
        if ACCESS_FIELDS & vals.keys() and not self._is_bi_admin():
            if any(widget.user_id != self.env.user for widget in self):
                raise AccessError(_("Only the owner or a BI administrator can change who has access to a widget."))
            if vals.get("user_id", self.env.uid) != self.env.uid:
                raise AccessError(_("Only a BI administrator can change the owner of a widget."))
        if "model_id" in vals:
            # Filters of dashboards point at fields of the old data source
            changed = self.filtered(lambda widget: widget.model_id.id != vals["model_id"])
            self.env["raytech.bi.dashboard.filter.map"].sudo().search([
                ("line_id.widget_id", "in", changed.ids)]).unlink()
        return super().write(vals)

    def copy(self, default=None):
        copies = self.browse()
        for widget in self:
            vals = {"name": _("%s (copy)", widget.name), "user_id": self.env.uid, **(default or {})}
            copies |= super(BiWidget, widget).copy(vals)
        return copies

    # ------------------------------------------------------------------
    # Data
    # ------------------------------------------------------------------

    def _eval_domain(self):
        """Evaluate the stored filter with the names the Odoo domain editor knows."""
        self.ensure_one()
        today = fields.Date.context_today(self)
        domain = safe_eval(self.domain or "[]", {
            "uid": self.env.uid,
            "context_today": lambda: today,
            "today": fields.Date.to_string(today),
            "current_date": fields.Date.to_string(today),
            "now": fields.Datetime.to_string(fields.Datetime.now()),
            "datetime": safe_datetime,
            "relativedelta": safe_dateutil.relativedelta.relativedelta,
            "time": safe_time,
            "true": True,
            "false": False,
        })
        if not isinstance(domain, (list, tuple)):
            raise ValidationError(_("The filter must be a list of conditions."))
        return expression.normalize_domain(list(domain))

    def _check_can_view(self):
        self.ensure_one()
        self.check_access_rights("read")
        self.check_access_rule("read")

    @api.model
    def _new_for_preview(self, vals):
        self.check_access_rights("create")
        allowed = {
            "name", "model_id", "domain", "chart_type", "aggregator", "measure_id", "groupby_id",
            "groupby_interval", "column_id", "column_interval", "sort_by", "row_limit", "stacked", "horizontal",
            "aggregator2", "measure2_id", "aggregator3", "measure3_id", "second_axis", "date_id", "period",
            "higher_is_better", "target_value", "field_ids", "order_id", "order_desc", "date_end_id", "text_content",
        }
        return self.new({key: value for key, value in vals.items() if key in allowed})

    def get_data(self):
        """Data of a saved widget, read with the rights of the current user."""
        self._check_can_view()
        return self._run_or_error("_get_data")

    @api.model
    def preview_data(self, vals):
        """Data of a widget that is still being edited."""
        return self._new_for_preview(vals)._run_or_error("_get_data")

    def get_events(self, date_from, date_to):
        """Records of a calendar widget between two dates (YYYY-MM-DD, the last one not included)."""
        self._check_can_view()
        return self._run_or_error("_get_events", date_from, date_to)

    @api.model
    def preview_events(self, vals, date_from, date_to):
        return self._new_for_preview(vals)._run_or_error("_get_events", date_from, date_to)

    def _run_or_error(self, method, *args):
        try:
            with self.env.cr.savepoint():
                return method(*args) if callable(method) else getattr(self, method)(*args)
        except AccessError:
            return {"error": _("You do not have access to the records behind this widget.")}
        except UserError as error:
            return {"error": str(error)}
        except ValueError as error:  # raised by the ORM for unknown fields and wrong values in a filter
            return {"error": _("This widget has an invalid filter or field: %s", error)}
        except psycopg2.OperationalError:
            raise  # serialization failures: let Odoo retry the request
        except Exception:
            _logger.warning("BI widget %s could not be computed", self._origin.id or "(preview)", exc_info=True)
            return {"error": _("This widget could not be computed. Check its filter and fields.")}

    def _get_data(self, extra=None):
        """:param extra: what the filters of a dashboard add, see ``_get_filters`` of a dashboard line"""
        self._validate_configuration()
        if self.chart_type == "text":
            return {"chart_type": "text", "text": self.text_content or ""}
        Model = self.env[self.model_name]
        Model.check_access_rights("read")
        extra = extra or {}
        domain = expression.AND([self._eval_domain(), extra.get("domain") or []])
        data = {
            "chart_type": self.chart_type,
            "model": self.model_name,
            "model_label": self.model_id.sudo().name,
            "domain": domain,
        }
        if self.chart_type in NUMBER_TYPES:
            return {**data, **self._get_number_data(Model, domain, extra.get("dates"))}
        if self.chart_type == "list":
            return {**data, **self._get_list_data(Model, domain)}
        if self.chart_type == "calendar":
            return {**data, "row_label": self.date_id.sudo().field_description,
                    "week_start": int(get_lang(self.env).week_start) % 7}
        return {**data, **self._get_grouped_data(Model, domain)}

    def _get_grouped_data(self, Model, domain):
        is_table = self.chart_type in TABLE_TYPES
        additive = self.aggregator in ("count", "sum")
        column_field = self.column_id if self.chart_type in SPLIT_TYPES else self.column_id.browse()

        limit = min(max(self.row_limit, 1), MAX_ROWS)
        if self.chart_type in SLICE_TYPES:
            limit = min(limit, CHART_SERIES - 1)
        rows, more_rows = self._read_axis(Model, domain, self.groupby_id, self.groupby_interval, limit, self.sort_by)
        grand_total = self._read_groups(Model, domain, [])[0]["value"]

        columns, more_columns, cells = [], False, []
        if column_field and rows:
            shown = expression.AND([domain, expression.OR([row["domain"] for row in rows])]) if more_rows else domain
            column_limit = PIVOT_COLUMNS if is_table else CHART_SERIES - 1
            column_sort = "label" if column_field.ttype in DATE_TYPES else "value_desc"
            columns, more_columns = self._read_axis(
                Model, shown, column_field, self.column_interval, column_limit, column_sort)
            # Column totals are about all records, like the grand total, not only about the rows shown.
            if more_rows and columns:
                totals = {
                    group["keys"][0]: group["value"]
                    for group in self._read_groups(
                        Model, expression.AND([domain, expression.OR([col["domain"] for col in columns])]),
                        [(column_field, self.column_interval)])
                }
                for column in columns:
                    column["total"] = totals.get(column["key"])
            cells = self._read_cells(Model, shown, rows, columns, more_columns)

            if not is_table and more_columns and additive and column_field.ttype != "many2many":
                # Fold the small series into one, so the bars keep their real height.
                for row, values in zip(rows, cells):
                    values.append((row["total"] or 0) - sum(value or 0 for value in values))
                columns.append({
                    "key": "__other__", "label": _("Other"), "domain": None, "other": True,
                    "total": (grand_total or 0) - sum(column["total"] or 0 for column in columns),
                })
                more_columns = False

        if self.chart_type in SLICE_TYPES and more_rows and additive and self.groupby_id.ttype != "many2many":
            rows.append({
                "key": "__other__", "label": _("Other"), "domain": None, "other": True,
                "total": (grand_total or 0) - sum(row["total"] or 0 for row in rows),
            })
            more_rows = False

        measures = self._get_measures()
        extra_totals = []
        for measure in measures[1:]:
            values = {}
            if rows:
                shown = expression.AND([domain, expression.OR([row["domain"] for row in rows if row["domain"]])])
                values = {
                    group["keys"][0]: group["value"]
                    for group in self._read_groups(
                        Model, shown, [(self.groupby_id, self.groupby_interval)], measure=measure)
                }
            for row in rows:
                row.setdefault("extra", []).append(values.get(row["key"], 0 if measure[0] in ("count", "sum") else None))
            extra_totals.append(self._read_groups(Model, domain, [], measure=measure)[0]["value"])

        return {
            "additive": additive,
            "stacked": self.stacked and additive,
            "horizontal": self.horizontal,
            "second_axis": self.second_axis,
            "row_label": self._get_axis_label(self.groupby_id, self.groupby_interval),
            "column_label": self._get_axis_label(column_field, self.column_interval) if columns else False,
            "measures": [self._describe_measure(Model, *measure) for measure in measures],
            "rows": rows,
            "columns": columns,
            "cells": cells,
            "grand_total": grand_total,
            "extra_totals": extra_totals,
            "more_rows": more_rows,
            "more_columns": more_columns,
        }

    # Number and gauge

    def _get_number_data(self, Model, domain, dates=None):
        periods = dict(self._fields["period"]._description_selection(self.env))
        data = {
            "measures": [self._describe_measure(Model, self.aggregator, self.measure_id)],
            "period": self.period,
            "period_label": periods[self.period] if self.period else False,
            "target": self.target_value if self.chart_type == "gauge" else False,
            "higher_is_better": self.higher_is_better,
            "previous": False,
        }
        if dates or self.period:
            base_domain = domain
            if dates:  # the date filter of the dashboard takes the place of the widget's own period
                current, previous = self._get_range_domains(dates)
                data["period"] = "custom"
                data["period_label"] = self._describe_dates(dates)
            else:
                current, previous = self._get_period_domains()
            domain = expression.AND([domain, current])
            if self.chart_type == "kpi" and previous:
                before = expression.AND([base_domain, previous])
                data["previous"] = {"value": self._read_groups(Model, before, [])[0]["value"]}
        data["domain"] = domain
        data["value"] = self._read_groups(Model, domain, [])[0]["value"]
        return data

    def _get_period_domains(self):
        """Domains of the running period until now, and of the same stretch of the period before it.

        Comparing half a month with a whole one would always look like a drop.
        """
        name, is_datetime = self.date_id.name, self.date_id.ttype == "datetime"
        today = fields.Date.context_today(self)
        start = date_utils.start_of(today, self.period)
        if self.period == "week":
            start = today - relativedelta(days=(today.isoweekday() - int(get_lang(self.env).week_start)) % 7)
        step = relativedelta(months=3) if self.period == "quarter" else date_utils.get_timedelta(1, self.period)
        previous_start = start - step
        if is_datetime:
            start, previous_start = self._local_midnight(start), self._local_midnight(previous_start)
            end = fields.Datetime.now() + relativedelta(seconds=1)
        else:
            end = today + relativedelta(days=1)
        previous_end = min(previous_start + (end - start), start)
        to_string = fields.Datetime.to_string if is_datetime else fields.Date.to_string
        return (
            [(name, ">=", to_string(start)), (name, "<", to_string(end))],
            [(name, ">=", to_string(previous_start)), (name, "<", to_string(previous_end))],
        )

    def _get_range_domains(self, dates):
        """Domains of a chosen range of days, and of the range before it (None when there is nothing to compare)."""
        name, ttype = self.date_id.name, self.date_id.ttype
        first, last, step = dates["first"], dates["last"], dates["step"]
        current = self._get_dates_domain(name, ttype, first, last)
        today = fields.Date.context_today(self)
        if not first or not last or first > today:
            return current, None
        previous_first, previous_last = first - step, first - relativedelta(days=1)
        if last > today:  # still running: compare with the same number of days
            previous_last = min(previous_last, previous_first + (today - first))
        return current, self._get_dates_domain(name, ttype, previous_first, previous_last)

    def _describe_dates(self, dates):
        first, last = (format_date(self.env, dates[key]) if dates[key] else "" for key in ("first", "last"))
        return first if first == last else f"{first} – {last}"

    @api.model
    def _get_dates_domain(self, path, ttype, first, last):
        """Domain for the days from ``first`` up to and including ``last``, both optional."""
        def bound(day):
            return fields.Datetime.to_string(self._local_midnight(day)) if ttype == "datetime" \
                else fields.Date.to_string(day)

        domain = []
        if first:
            domain.append((path, ">=", bound(first)))
        if last:
            domain.append((path, "<", bound(last + relativedelta(days=1))))
        return expression.normalize_domain(domain)

    def _local_midnight(self, day):
        """UTC time at which a day starts for the current user."""
        tz = pytz.timezone(self.env.context.get("tz") or self.env.user.tz or "UTC")
        return tz.localize(dt.datetime.combine(day, dt.time.min)).astimezone(pytz.utc).replace(tzinfo=None)

    # List and calendar

    def _get_list_data(self, Model, domain, maximum=None):
        order = None
        if self.order_id:
            order = f"{self.order_id.name} {'desc nulls last' if self.order_desc else 'asc'}, id"
        limit = maximum or min(max(self.row_limit, 1), MAX_ROWS)
        records = Model.search(domain, order=order, limit=limit + 1)
        more = len(records) > limit
        records = records[:limit]
        columns = []
        for field in self.field_ids.field_id._origin or self.field_ids.field_id:
            definition = Model._fields[field.name]
            column = {"name": field.name, "label": field.sudo().field_description, "type": field.ttype}
            if field.ttype == "float":
                column["digits"] = self._get_digits(Model, field)
            elif field.ttype == "selection":
                column["selection"] = dict(definition._description_selection(self.env))
            elif field.ttype == "monetary":
                column["currency_field"] = definition.get_currency_field(Model)
            columns.append(column)
        names = [column["name"] for column in columns]
        currencies = [column["currency_field"] for column in columns if column.get("currency_field")]
        result = []
        for record, values in zip(records, records.read(list(dict.fromkeys(names + currencies)))):
            for column in columns:
                name = column["name"]
                if column["type"] in ("one2many", "many2many"):
                    linked = record[name].browse(values[name])  # read() leaves out what the user may not see
                    labels = linked[:5].sudo().mapped("display_name")
                    values[name] = ", ".join(labels) + (f" (+{len(linked) - 5})" if len(linked) > 5 else "")
            result.append(values)
        return {"list_columns": columns, "records": result, "more_records": more}

    def _get_events(self, date_from, date_to, extra=None):
        self._validate_configuration()
        Model = self.env[self.model_name]
        first, last = fields.Date.to_date(date_from), fields.Date.to_date(date_to)
        start, end = self.date_id, self.date_end_id

        def bound(field, day):
            return fields.Datetime.to_string(self._local_midnight(day)) if field.ttype == "datetime" \
                else fields.Date.to_string(day)

        in_range = [(start.name, ">=", bound(start, first)), (start.name, "<", bound(start, last))]
        if end:
            overlaps = [(start.name, "<", bound(start, last)), (end.name, ">=", bound(end, first))]
            in_range = expression.OR([in_range, overlaps])
        records = Model.search(
            expression.AND([self._eval_domain(), (extra or {}).get("domain") or [], in_range]), order=f"{start.name}, id", limit=MAX_EVENTS + 1)
        to_string = {"date": fields.Date.to_string, "datetime": fields.Datetime.to_string}
        return {
            "more": len(records) > MAX_EVENTS,
            "start_type": start.ttype,
            "end_type": end.ttype,
            "events": [{
                "id": record.id,
                "title": record.display_name or "",
                "start": to_string[start.ttype](record[start.name]),
                "end": to_string[end.ttype](record[end.name]) if end and record[end.name] else False,
            } for record in records[:MAX_EVENTS]],
        }

    # Export

    def _get_table(self, extra=None):
        """The data of the widget as a plain table.

        :return: (labels of the columns, rows); a cell is a text, a number, a date, a datetime or None
        """
        if self.chart_type in ("text", "calendar"):
            raise UserError(_("This type of widget has no table to export."))
        if self.chart_type == "list":
            self._validate_configuration()
            Model = self.env[self.model_name]
            Model.check_access_rights("read")
            domain = expression.AND([self._eval_domain(), (extra or {}).get("domain") or []])
            data = self._get_list_data(Model, domain, maximum=MAX_EXPORT)
            columns = data["list_columns"]
            rows = [[self._get_cell(column, record[column["name"]]) for column in columns]
                    for record in data["records"]]
            if data["more_records"]:
                rows.append([_("Only the first %s records are exported.", MAX_EXPORT)])
            return [column["label"] for column in columns], rows
        data = self._get_data(extra)
        labels = [measure["label"] for measure in data["measures"]]
        if self.chart_type in NUMBER_TYPES:
            row = [data["value"]]
            if data["previous"]:
                labels.append(_("Previous period"))
                row.append(data["previous"]["value"])
            if self.chart_type == "gauge":
                labels.append(_("Target"))
                row.append(data["target"])
            return labels, [row]
        if data["columns"]:
            header = [data["row_label"], *(column["label"] for column in data["columns"]), _("Total")]
            return header, [
                [row["label"], *cells, row["total"]] for row, cells in zip(data["rows"], data["cells"])]
        return [data["row_label"], *labels], [
            [row["label"], row["total"], *row.get("extra", [])] for row in data["rows"]]

    def _get_cell(self, column, value):
        """One value of a list as text, number or date."""
        if column["type"] == "boolean":
            return _("Yes") if value else _("No")
        if value is False or value is None:
            return None
        if column["type"] == "many2one":
            return value[1]
        if column["type"] == "selection":
            return column["selection"].get(value, value)
        if column["type"] == "datetime":
            return fields.Datetime.context_timestamp(self, value).replace(tzinfo=None)
        return value

    # Descriptions

    def _describe_measure(self, Model, aggregator, field):
        is_integer = aggregator == "count" or (field.ttype == "integer" and aggregator != "avg")
        return {
            "label": self._get_measure_label(aggregator, field),
            "is_integer": is_integer,
            "digits": False if is_integer else self._get_digits(Model, field),
        }

    @api.model
    def _get_digits(self, Model, measure):
        digits = Model._fields[measure.name].get_digits(self.env) if measure.ttype == "float" else None
        return list(digits) if digits else [16, 2]

    @api.model
    def _get_measure_label(self, aggregator, field):
        if aggregator == "count":
            return _("Number of records")
        labels = dict(self._fields["aggregator"]._description_selection(self.env))
        return f"{field.sudo().field_description} ({labels[aggregator]})"

    def _get_axis_label(self, field, interval):
        label = field.sudo().field_description
        if field.ttype in DATE_TYPES:
            intervals = dict(self._fields["groupby_interval"]._description_selection(self.env))
            return f"{label} ({intervals[interval]})"
        return label

    @api.model
    def _get_groupby_spec(self, field, interval):
        return f"{field.name}:{interval}" if field.ttype in DATE_TYPES else field.name

    def _read_groups(self, Model, domain, axes, order=None, limit=None, fill=False, measure=None):
        """Read one value per combination of ``axes``, a list of (field, interval).

        ``measure`` is a pair (aggregator, field), by default the first number of the widget.

        :return: list of {"keys", "labels", "domains", "froms", "value"}, the lists having one item per axis
        """
        specs = [self._get_groupby_spec(field, interval) for field, interval in axes]
        aggregator, measure_field = measure or (self.aggregator, self.measure_id)
        if aggregator == "count":
            aggregates, value_key = [], "__count"
        else:
            aggregates, value_key = [f"bi_value:{aggregator}({measure_field.name})"], "bi_value"
        if order:
            order = order.replace("$value", value_key)
        if fill:
            Model = Model.with_context(fill_temporal=True)
        else:
            Model = Model.with_context(fill_temporal=False)
        groups = Model.read_group(domain, aggregates, specs, limit=limit, orderby=order or False, lazy=False)

        additive = aggregator in ("count", "sum")
        result = []
        for group in groups:
            value = group.get(value_key)
            if value is None or value is False:
                value = 0 if additive else None
            item = {"value": value, "keys": [], "labels": [], "domains": [], "froms": []}
            for (field, _interval), spec in zip(axes, specs):
                key, label, axis_domain, date_from = self._parse_group(Model, group, field, spec)
                item["keys"].append(key)
                item["labels"].append(label)
                item["domains"].append(axis_domain)
                item["froms"].append(date_from)
            result.append(item)
        return result

    def _parse_group(self, Model, group, field, spec):
        """:return: (key, label, domain, start date) of one group for one of its fields"""
        value, name = group[spec], field.name
        if field.ttype in DATE_TYPES:
            bounds = group.get("__range", {}).get(spec)
            if not bounds:
                return "false", _("None"), [(name, "=", False)], None
            return bounds["from"], value, [(name, ">=", bounds["from"]), (name, "<", bounds["to"])], bounds["from"]
        if field.ttype in ("many2one", "many2many"):
            if not value:
                return "false", _("None"), [(name, "=", False)], None
            return json.dumps(value[0]), value[1] or _("Unnamed"), [(name, "=", value[0])], None
        if field.ttype == "boolean":
            # NULL and false are the same thing to a user, and Odoo groups them together
            return json.dumps(bool(value)), _("Yes") if value else _("No"), [(name, "=", bool(value))], None
        domain = [(name, "=", value)]
        if field.ttype == "integer":
            return json.dumps(value), str(value or 0), domain, None
        if field.ttype == "selection" and value:
            selection = dict(Model._fields[name]._description_selection(self.env))
            return json.dumps(value), selection.get(value, value), domain, None
        return json.dumps(value or False), value or _("None"), domain, None

    def _read_axis(self, Model, domain, field, interval, limit, sort_by):
        """Read the groups of one field with their totals.

        :return: (groups, whether there are more groups than ``limit``)
        """
        axes = [(field, interval)]
        by_period = field.ttype in DATE_TYPES and sort_by == "label"
        if by_period:
            order = f"{field.name} desc nulls last"
        elif sort_by == "label":
            order = field.name
        else:
            direction = "desc" if sort_by == "value_desc" else "asc"
            order = f"$value {direction} nulls last, {field.name}"
        if field.ttype == "selection" and sort_by == "label":
            # In the order of the options, which is the order of the steps for a status
            options = [key for key, _label in Model._fields[field.name]._description_selection(self.env)]
            positions = {json.dumps(key): position for position, key in enumerate(options)}
            groups = self._read_groups(Model, domain, axes)
            groups.sort(key=lambda group: positions.get(group["keys"][0], len(options)))
            groups = groups[:limit + 1]
        else:
            groups = self._read_groups(Model, domain, axes, order=order, limit=limit + 1)
        more = len(groups) > limit
        groups = groups[:limit]

        if by_period:
            groups.reverse()
            groups = self._fill_periods(Model, domain, field, interval, groups, limit)
        return [{
            "key": group["keys"][0],
            "label": group["labels"][0],
            "domain": group["domains"][0],
            "total": group["value"],
        } for group in groups], more

    def _fill_periods(self, Model, domain, field, interval, groups, limit):
        """Add the periods without records, so that a gap in time is visible as a gap."""
        dated = [group for group in groups if group["froms"][0]]
        if len(dated) < 2:
            return groups
        first, last = (fields.Datetime.to_datetime(dated[i]["froms"][0]) for i in (0, -1))
        # One wrong date, such as the year 0202, must not produce thousands of empty periods.
        if (last - first) / dt.timedelta(days=INTERVAL_DAYS[interval]) > 2 * MAX_ROWS:
            return groups
        filled = self._read_groups(
            Model, expression.AND([domain, [(field.name, ">=", dated[0]["froms"][0])]]),
            [(field, interval)], fill=True)
        undated = [group for group in groups if not group["froms"][0]]
        return (undated + filled)[-limit:]

    def _read_cells(self, Model, domain, rows, columns, more_columns):
        if more_columns:
            domain = expression.AND([domain, expression.OR([column["domain"] for column in columns])])
        values = {
            tuple(group["keys"]): group["value"]
            for group in self._read_groups(Model, domain, [
                (self.groupby_id, self.groupby_interval), (self.column_id, self.column_interval)])
        }
        return [[values.get((row["key"], column["key"])) for column in columns] for row in rows]


class BiWidgetField(models.Model):
    _name = "raytech.bi.widget.field"
    _description = "Column of a BI List Widget"
    _order = "sequence, id"
    _rec_name = "field_id"

    widget_id = fields.Many2one("raytech.bi.widget", required=True, ondelete="cascade", index=True)
    field_id = fields.Many2one("ir.model.fields", string="Field", required=True, ondelete="cascade")
    sequence = fields.Integer(default=10)

    _sql_constraints = [
        ("field_once", "UNIQUE(widget_id, field_id)", "A list can show each field only once."),
    ]
