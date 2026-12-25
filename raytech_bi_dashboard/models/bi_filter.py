from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import date_utils, get_lang

from . import domain_utils

MAX_OPTIONS = 100

# Which fields each type of filter can be connected to
FIELD_TYPES = {
    "date": ("date", "datetime"),
    "number": ("integer", "float", "monetary"),
    "text": ("char", "text", "selection", "boolean", "many2one", "many2many", "one2many"),
}
RELATIONAL = ("many2one", "many2many", "one2many")
PRESETS = ("today", "yesterday", "last_7_days", "last_30_days", "last_90_days", "this_week", "last_week", "this_month",
           "last_month", "this_quarter", "last_quarter", "this_year", "last_year")
NUMBER_OPERATORS = ("=", "!=", ">=", "<=", "between")
TEXT_OPERATORS = ("in", "not_in", "contains", "not_contains", "starts")


class BiDashboardFilter(models.Model):
    _name = "raytech.bi.dashboard.filter"
    _description = "Filter of a BI Dashboard"
    _order = "sequence, id"

    dashboard_id = fields.Many2one("raytech.bi.dashboard", required=True, ondelete="cascade", index=True)
    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    filter_type = fields.Selection(
        [("date", "Date"), ("number", "Number"), ("text", "Text")], string="Type", required=True, default="date")
    default_value = fields.Json(help="The value the filter has when somebody opens the dashboard.")
    map_ids = fields.One2many("raytech.bi.dashboard.filter.map", "filter_id", string="Connected Widgets")

    @api.constrains("filter_type", "default_value")
    def _check_default_value(self):
        for item in self:
            item._clean_value(item.filter_type, item.default_value)

    # ------------------------------------------------------------------
    # Values
    #
    # date:   {"preset": "this_month"} or {"from": "2026-01-01", "to": "2026-01-31"}, one of them optional
    # number: {"op": ">=", "value": 10} or {"op": "between", "value": 10, "value2": 20}
    # text:   {"op": "in", "values": ["A", "B"]} or {"op": "contains", "text": "A"}
    # ------------------------------------------------------------------

    @api.model
    def _clean_value(self, filter_type, value):
        """Check a value that came from a browser.

        :return: the value, or None when it does not filter anything
        """
        if not value:
            return None
        try:
            if filter_type == "date":
                if value.get("preset"):
                    if value["preset"] not in PRESETS:
                        raise ValueError(value["preset"])
                    return {"preset": value["preset"]}
                first, last = (fields.Date.to_date(value.get(key) or False) or None for key in ("from", "to"))
                return {"from": first, "to": last} if first or last else None
            if filter_type == "number":
                operator, numbers = value["op"], [value.get("value"), value.get("value2")]
                if operator not in NUMBER_OPERATORS:
                    raise ValueError(operator)
                numbers = [None if number in (None, "", False) else float(number) for number in numbers]
                if operator != "between":
                    return None if numbers[0] is None else {"op": operator, "value": numbers[0]}
                return None if numbers == [None, None] else {"op": operator, "value": numbers[0], "value2": numbers[1]}
            operator = value["op"]
            if operator not in TEXT_OPERATORS:
                raise ValueError(operator)
            if operator in ("in", "not_in"):
                values = [str(item) for item in value.get("values") or []][:MAX_OPTIONS]
                return {"op": operator, "values": values} if values else None
            text = str(value.get("text") or "").strip()
            return {"op": operator, "text": text} if text else None
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise ValidationError(_("The value of a filter is not valid.")) from error

    def _get_dates(self, value):
        """:return: first and last day, and the time between this range and the one to compare it with"""
        if not value.get("preset"):
            first, last = value["from"], value["to"]
            step = relativedelta(days=(last - first).days + 1) if first and last else None
            return {"first": first, "last": last, "step": step}
        preset, today = value["preset"], fields.Date.context_today(self)
        if preset in ("today", "yesterday"):
            day = today - relativedelta(days=int(preset == "yesterday"))
            return {"first": day, "last": day, "step": relativedelta(days=1)}
        which, unit = preset.split("_", 1)
        if unit.endswith("_days"):
            days = int(unit.split("_")[0])
            return {"first": today - relativedelta(days=days - 1), "last": today, "step": relativedelta(days=days)}
        if unit == "week":
            start = today - relativedelta(days=(today.isoweekday() - int(get_lang(self.env).week_start)) % 7)
        else:
            start = date_utils.start_of(today, unit)
        step = {
            "week": relativedelta(weeks=1), "month": relativedelta(months=1),
            "quarter": relativedelta(months=3), "year": relativedelta(years=1),
        }[unit]
        if which == "last":
            start -= step
        return {"first": start, "last": start + step - relativedelta(days=1), "step": step}

    # ------------------------------------------------------------------
    # Fields
    # ------------------------------------------------------------------

    @api.model
    def _resolve_path(self, model_name, path):
        """Follow a path such as ``partner_id.country_id`` with the rights of the current user.

        :return: (model that has the last field, the last field)
        """
        Model = self.env[model_name]
        names = (path or "").split(".")
        for position, name in enumerate(names):
            Model.check_access("read")
            description = Model.fields_get([name], ["type", "searchable"]).get(name)
            field = Model._fields.get(name)
            if not field or not description or not description.get("searchable"):
                raise UserError(_("The filter uses field %s, which does not exist or which you cannot read.", path))
            if position == len(names) - 1:
                return Model, field
            if field.type not in RELATIONAL:
                raise UserError(_("The filter uses field %s, which does not exist or which you cannot read.", path))
            Model = self.env[field.comodel_name]

    def _get_domain(self, model_name, path, value):
        """Conditions on the records of a model for a value checked by ``_clean_value``."""
        self.ensure_one()
        Model, field = self._resolve_path(model_name, path)
        if field.type not in FIELD_TYPES[self.filter_type]:
            raise UserError(_("Filter %(name)s cannot be used with field %(field)s.", name=self.name, field=path))
        if self.filter_type == "date":
            dates = self._get_dates(value)
            return self.env["raytech.bi.widget"]._get_dates_domain(path, field.type, dates["first"], dates["last"])
        if self.filter_type == "number":
            if value["op"] != "between":
                return [(path, value["op"], value["value"])]
            bounds = ((">=", value["value"]), ("<=", value["value2"]))
            return domain_utils.normalize_domain([(path, op, number) for op, number in bounds if number is not None])
        return self._get_text_domain(Model, field, path, value)

    @api.model
    def _get_text_domain(self, Model, field, path, value):
        operator = value["op"]
        negative = operator.startswith("not_")
        kind = operator.removeprefix("not_")
        if field.type in ("selection", "boolean"):
            keys = self._match_labels(self._get_labels(Model, field), kind, value)
            if negative:
                keys = [key for key, _label in self._get_labels(Model, field) if key not in keys]
            if field.type == "boolean":
                # One condition per value, because a checkbox that was never set counts as No
                return domain_utils.OR([[(path, "=", key)] for key in keys]) if keys else domain_utils.FALSE_DOMAIN
            if negative:
                keys.append(False)  # records without a value do not have the unwanted one either
            return [(path, "in", keys)]
        if field.type in RELATIONAL:
            ids = self._find_records(self.env[field.comodel_name], kind, value)
            return [(path, "not in" if negative else "in", ids)]
        if kind == "in":
            return [(path, "not in" if negative else "in", value["values"])]
        if kind == "contains":
            return [(path, "not ilike" if negative else "ilike", value["text"])]
        return [(path, "=ilike", self._escape(value["text"]) + "%")]

    @api.model
    def _escape(self, text):
        return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    @api.model
    def _get_labels(self, Model, field):
        """:return: list of (key, label) of a selection or a checkbox"""
        if field.type == "boolean":
            return [(True, _("Yes")), (False, _("No"))]
        return field._description_selection(self.env)

    @api.model
    def _match_labels(self, labels, kind, value):
        if kind == "in":
            return [key for key, label in labels if label in value["values"]]
        text = value["text"].lower()
        return [key for key, label in labels
                if (label.lower().startswith(text) if kind == "starts" else text in label.lower())]

    @api.model
    def _find_records(self, Comodel, kind, value):
        """Ids of the records whose name matches."""
        Comodel = Comodel.with_context(active_test=False)
        if kind != "in":
            pattern = (value["text"], "ilike") if kind == "contains" else (self._escape(value["text"]) + "%", "=ilike")
            return [item[0] for item in Comodel.name_search(pattern[0], operator=pattern[1], limit=None)]
        ids = []
        for label in value["values"]:
            # Names can be put together from several fields, and then only the wider search finds them.
            for operator in ("=", "ilike"):
                found = [item[0] for item in Comodel.name_search(label, operator=operator, limit=None)
                         if item[1] == label]
                if found:
                    ids += found
                    break
        return ids

    @api.model
    def _get_options(self, widget, path, search):
        """Labels that occur in a field, for the list in a text filter."""
        def load():
            Model, field = self._resolve_path(widget.model_name, path)
            if field.type in ("selection", "boolean"):
                return [label for _key, label in self._get_labels(Model, field) if search.lower() in label.lower()]
            if field.type not in FIELD_TYPES["text"]:
                return []
            stored = field.base_field.store
            if not stored or field.type in ("text", "one2many"):
                if field.type not in RELATIONAL:
                    return []
                return [item[1] for item in self.env[field.comodel_name].name_search(search, limit=MAX_OPTIONS)]
            domain = [(field.name, "!=", False)]
            if Model._name == widget.model_name:
                domain = domain_utils.AND([domain, widget._eval_domain()])
            if search:
                domain = domain_utils.AND([domain, [(field.name, "ilike", search)]])
            record = self.env["ir.model.fields"].sudo()._get(Model._name, field.name)
            groups = widget._read_groups(
                Model, domain, [(record, None)], order=field.name, limit=MAX_OPTIONS,
                measure=("count", self.env["ir.model.fields"]))
            return [group["labels"][0] for group in groups if group["keys"][0] != "false"]

        options = widget._run_or_error(load)
        return options if isinstance(options, list) else []


class BiDashboardFilterMap(models.Model):
    _name = "raytech.bi.dashboard.filter.map"
    _description = "Field a BI Dashboard Filter Applies To"
    _rec_name = "field_path"

    filter_id = fields.Many2one("raytech.bi.dashboard.filter", required=True, ondelete="cascade", index=True)
    line_id = fields.Many2one(
        "raytech.bi.dashboard.line", string="Widget", required=True, ondelete="cascade", index=True)
    field_path = fields.Char(string="Field", required=True, help="For example partner_id.country_id")

    _line_once = models.Constraint(
        "UNIQUE(filter_id, line_id)",
        "A filter can use only one field of each widget.",
    )

    @api.constrains("filter_id", "line_id", "field_path")
    def _check_field_path(self):
        for link in self:
            item = link.filter_id
            if link.line_id.dashboard_id != item.dashboard_id:
                raise ValidationError(_("The filter and the widget are on different dashboards."))
            model_name = link.line_id.widget_id.model_name
            if not model_name:
                raise ValidationError(_("A widget without data cannot be filtered."))
            _Model, field = item._resolve_path(model_name, link.field_path)
            if field.type not in FIELD_TYPES[item.filter_type]:
                raise ValidationError(_("Filter %(name)s cannot be used with field %(field)s.",
                                        name=item.name, field=link.field_path))
