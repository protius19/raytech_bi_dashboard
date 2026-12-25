import datetime as dt
import json
import logging

import psycopg2

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.osv import expression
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

# The chart palette has 8 colours, and colours are never reused for another series.
CHART_SERIES = 8
PIVOT_COLUMNS = 50
MAX_ROWS = 500
ACCESS_FIELDS = {"access_type", "user_ids", "user_id"}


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
        "ir.model", string="Data Source", required=True, ondelete="cascade",
        help="The kind of records this widget reads.")
    model_name = fields.Char(related="model_id.model", string="Model Name")
    domain = fields.Char(
        string="Filter", default="[]", required=True,
        help="Only records that match these conditions are counted.")

    # Presentation
    chart_type = fields.Selection(
        [("bar", "Bar Chart"), ("donut", "Donut Chart"), ("pivot", "Pivot Table")],
        string="Show As", default="bar", required=True)
    aggregator = fields.Selection(
        [("count", "Number of records"), ("sum", "Sum"), ("avg", "Average"), ("min", "Minimum"), ("max", "Maximum")],
        string="Calculate", default="count", required=True)
    measure_id = fields.Many2one(
        "ir.model.fields", string="Of Field", ondelete="cascade",
        help="The number to add up, average, or compare.")
    groupby_id = fields.Many2one(
        "ir.model.fields", string="Group By", required=True, ondelete="cascade",
        help="One bar, slice or row for every value of this field.")
    groupby_type = fields.Selection(related="groupby_id.ttype", string="Group By Type")
    groupby_interval = fields.Selection(INTERVALS, string="Period", default="month")
    column_id = fields.Many2one(
        "ir.model.fields", string="Split By", ondelete="set null",
        help="Optional second field: the coloured series of a bar chart, or the columns of a pivot table.")
    column_type = fields.Selection(related="column_id.ttype", string="Split By Type")
    column_interval = fields.Selection(INTERVALS, string="Split Period", default="month")
    sort_by = fields.Selection(
        [("value_desc", "Highest value first"), ("value_asc", "Lowest value first"), ("label", "By name or date")],
        default="value_desc", required=True)
    row_limit = fields.Integer(
        string="Maximum Groups", default=12, required=True,
        help="How many bars, slices or rows to show. When grouped by date, the most recent periods are kept.")
    stacked = fields.Boolean(default=True, help="Stack the series on top of each other instead of side by side.")
    horizontal = fields.Boolean(help="Draw the bars from left to right. Easier to read with long names.")

    # Access
    access_type = fields.Selection(
        [("selected", "Owner and selected users"), ("all", "All BI users")],
        string="Who Can Access", default="selected", required=True)
    user_ids = fields.Many2many(
        "res.users", "raytech_bi_widget_users_rel", "widget_id", "user_id", string="Allowed Users",
        domain=lambda self: self._domain_user_ids())
    can_change_access = fields.Boolean(compute="_compute_can_change_access")

    line_ids = fields.One2many("raytech.bi.dashboard.line", "widget_id", string="Dashboards")

    # Choices offered in the form
    available_model_ids = fields.Many2many("ir.model", compute="_compute_available_model_ids")
    available_groupby_ids = fields.Many2many("ir.model.fields", compute="_compute_available_field_ids")
    available_measure_ids = fields.Many2many("ir.model.fields", compute="_compute_available_field_ids")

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
        self.measure_id = self.groupby_id = self.column_id = False

    @api.onchange("aggregator")
    def _onchange_aggregator(self):
        if self.aggregator == "count":
            self.measure_id = False

    @api.onchange("groupby_id")
    def _onchange_groupby_id(self):
        if self.groupby_id:
            self.sort_by = "label" if self.groupby_id.ttype in DATE_TYPES else "value_desc"

    @api.constrains("model_id", "groupby_id", "column_id", "measure_id", "aggregator", "chart_type",
                    "groupby_interval", "column_interval")
    def _check_configuration(self):
        for widget in self:
            widget._validate_configuration()

    @api.constrains("domain", "model_id")
    def _check_domain(self):
        for widget in self:
            try:
                # Only builds the query. sudo: the owner may filter on more than the editor can read.
                self.env[widget.model_name].sudo()._search(widget._eval_domain())
            except UserError:
                raise
            except Exception as error:
                raise ValidationError(_("The filter of widget %(name)s is not valid: %(error)s",
                                        name=widget.name, error=error)) from error

    def _validate_configuration(self):
        self.ensure_one()
        if not self.model_name or self.model_name not in self.env:
            raise ValidationError(_("Choose a data source first."))
        if not self.groupby_id:
            raise ValidationError(_("Choose a field to group by."))
        for field in self.groupby_id | self.column_id | self.measure_id:
            if field.model_id != self.model_id:
                raise ValidationError(_("Field %(field)s does not belong to %(model)s.",
                                        field=field.field_description, model=self.model_id.name))
        for field in self.groupby_id | self.column_id:
            if field.ttype not in GROUPABLE_TYPES:
                raise ValidationError(_("Records cannot be grouped by %s.", field.field_description))
        if self.column_id and self.column_id == self.groupby_id:
            raise ValidationError(_("Group By and Split By must be different fields."))
        if self.groupby_id.ttype in DATE_TYPES and not self.groupby_interval \
                or self.column_id.ttype in DATE_TYPES and not self.column_interval:
            raise ValidationError(_("Choose a period for the date field."))
        if self.aggregator != "count":
            if not self.measure_id:
                raise ValidationError(_("Choose the field to calculate with."))
            if self.measure_id.ttype not in MEASURE_TYPES:
                raise ValidationError(_("%s is not a number.", self.measure_id.field_description))
        if self.chart_type == "donut" and self.aggregator not in ("count", "sum"):
            raise ValidationError(_("A donut shows parts of a whole, so it needs a number of records or a sum."))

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
        return super().write(vals)

    def copy(self, default=None):
        self.ensure_one()
        default = dict(default or {})
        default.setdefault("name", _("%s (copy)", self.name))
        default.setdefault("user_id", self.env.uid)
        return super().copy(default)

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

    def get_data(self):
        """Data of a saved widget, read with the rights of the current user."""
        self.ensure_one()
        self.check_access_rights("read")
        self.check_access_rule("read")
        return self._get_data_or_error()

    @api.model
    def preview_data(self, vals):
        """Data of a widget that is still being edited."""
        self.check_access_rights("create")
        allowed = {
            "name", "model_id", "domain", "chart_type", "aggregator", "measure_id", "groupby_id",
            "groupby_interval", "column_id", "column_interval", "sort_by", "row_limit", "stacked", "horizontal",
        }
        return self.new({key: value for key, value in vals.items() if key in allowed})._get_data_or_error()

    def _get_data_or_error(self):
        try:
            with self.env.cr.savepoint():
                return self._get_data()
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

    def _get_data(self):
        self._validate_configuration()
        Model = self.env[self.model_name]
        Model.check_access_rights("read")
        domain = self._eval_domain()
        is_chart = self.chart_type != "pivot"
        additive = self.aggregator in ("count", "sum")

        limit = min(max(self.row_limit, 1), MAX_ROWS)
        if self.chart_type == "donut":
            limit = min(limit, CHART_SERIES - 1)
        rows, more_rows = self._read_axis(Model, domain, self.groupby_id, self.groupby_interval, limit, self.sort_by)
        grand_total = self._read_groups(Model, domain, [])[0]["value"]

        columns, more_columns, cells = [], False, []
        if self.column_id and self.chart_type != "donut" and rows:
            shown = expression.AND([domain, expression.OR([row["domain"] for row in rows])]) if more_rows else domain
            column_limit = CHART_SERIES - 1 if is_chart else PIVOT_COLUMNS
            column_sort = "label" if self.column_id.ttype in DATE_TYPES else "value_desc"
            columns, more_columns = self._read_axis(
                Model, shown, self.column_id, self.column_interval, column_limit, column_sort)
            # Column totals are about all records, like the grand total, not only about the rows shown.
            if more_rows and columns:
                totals = {
                    group["keys"][0]: group["value"]
                    for group in self._read_groups(
                        Model, expression.AND([domain, expression.OR([col["domain"] for col in columns])]),
                        [(self.column_id, self.column_interval)])
                }
                for column in columns:
                    column["total"] = totals.get(column["key"])
            cells = self._read_cells(Model, shown, rows, columns, more_columns)

            if is_chart and more_columns and additive and self.column_id.ttype != "many2many":
                # Fold the small series into one, so the bars keep their real height.
                for row, values in zip(rows, cells):
                    values.append((row["total"] or 0) - sum(value or 0 for value in values))
                columns.append({
                    "key": "__other__", "label": _("Other"), "domain": None, "other": True,
                    "total": (grand_total or 0) - sum(column["total"] or 0 for column in columns),
                })
                more_columns = False

        if self.chart_type == "donut" and more_rows and self.groupby_id.ttype != "many2many":
            rows.append({
                "key": "__other__", "label": _("Other"), "domain": None, "other": True,
                "total": (grand_total or 0) - sum(row["total"] or 0 for row in rows),
            })
            more_rows = False

        measure = self.measure_id if self.aggregator != "count" else None
        is_integer = not measure or (measure.ttype == "integer" and self.aggregator != "avg")
        return {
            "chart_type": self.chart_type,
            "stacked": self.stacked,
            "horizontal": self.horizontal,
            "model": self.model_name,
            "model_label": self.model_id.sudo().name,
            "domain": domain,
            "row_label": self._get_axis_label(self.groupby_id, self.groupby_interval),
            "column_label": self._get_axis_label(self.column_id, self.column_interval) if columns else False,
            "measure_label": self._get_measure_label(),
            "is_integer": is_integer,
            "digits": self._get_digits(Model, measure) if not is_integer else False,
            "rows": rows,
            "columns": columns,
            "cells": cells,
            "grand_total": grand_total,
            "more_rows": more_rows,
            "more_columns": more_columns,
        }

    @api.model
    def _get_digits(self, Model, measure):
        digits = Model._fields[measure.name].get_digits(self.env) if measure.ttype == "float" else None
        return list(digits) if digits else [16, 2]

    def _get_measure_label(self):
        if self.aggregator == "count":
            return _("Number of records")
        aggregator = dict(self._fields["aggregator"]._description_selection(self.env))[self.aggregator]
        return f"{self.measure_id.sudo().field_description} ({aggregator})"

    def _get_axis_label(self, field, interval):
        label = field.sudo().field_description
        if field.ttype in DATE_TYPES:
            intervals = dict(self._fields["groupby_interval"]._description_selection(self.env))
            return f"{label} ({intervals[interval]})"
        return label

    @api.model
    def _get_groupby_spec(self, field, interval):
        return f"{field.name}:{interval}" if field.ttype in DATE_TYPES else field.name

    def _read_groups(self, Model, domain, axes, order=None, limit=None, fill=False):
        """Read one value per combination of ``axes``, a list of (field, interval).

        :return: list of {"keys", "labels", "domains", "froms", "value"}, the lists having one item per axis
        """
        specs = [self._get_groupby_spec(field, interval) for field, interval in axes]
        if self.aggregator == "count":
            aggregates, value_key = [], "__count"
        else:
            aggregates, value_key = [f"bi_value:{self.aggregator}({self.measure_id.name})"], "bi_value"
        if order:
            order = order.replace("$value", value_key)
        if fill:
            Model = Model.with_context(fill_temporal=True)
        else:
            Model = Model.with_context(fill_temporal=False)
        groups = Model.read_group(domain, aggregates, specs, limit=limit, orderby=order or False, lazy=False)

        additive = self.aggregator in ("count", "sum")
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
