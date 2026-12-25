/** @odoo-module **/

import { deserializeDate, formatDate } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { formatFloat } from "@web/views/fields/formatters";

export const TYPES = [
    ["date", _t("Date")],
    ["number", _t("Number")],
    ["text", _t("Text")],
];
export const FIELD_TYPES = {
    date: ["date", "datetime"],
    number: ["integer", "float", "monetary"],
    text: ["char", "text", "selection", "boolean", "many2one", "many2many", "one2many"],
};
export const PRESETS = [
    ["today", _t("Today")],
    ["yesterday", _t("Yesterday")],
    ["last_7_days", _t("Last 7 days")],
    ["last_30_days", _t("Last 30 days")],
    ["last_90_days", _t("Last 90 days")],
    ["this_week", _t("This week")],
    ["last_week", _t("Last week")],
    ["this_month", _t("This month")],
    ["last_month", _t("Last month")],
    ["this_quarter", _t("This quarter")],
    ["last_quarter", _t("Last quarter")],
    ["this_year", _t("This year")],
    ["last_year", _t("Last year")],
];
export const NUMBER_OPERATORS = [
    ["=", _t("Equal to")],
    ["!=", _t("Not equal to")],
    [">=", _t("At least")],
    ["<=", _t("At most")],
    ["between", _t("Between")],
];
export const TEXT_OPERATORS = [
    ["in", _t("Is")],
    ["not_in", _t("Is not")],
    ["contains", _t("Contains")],
    ["not_contains", _t("Does not contain")],
    ["starts", _t("Starts with")],
];

const isNumber = (value) => typeof value === "number" && !Number.isNaN(value);

/** Whether a value filters anything. The server checks it again. */
export function hasValue(type, value) {
    if (!value) {
        return false;
    }
    if (type === "date") {
        return Boolean(value.preset || value.from || value.to);
    }
    if (type === "number") {
        return isNumber(value.value) || (value.op === "between" && isNumber(value.value2));
    }
    return Boolean(value.values?.length || value.text?.trim());
}

function describeRange(from, to) {
    if (from && to) {
        return from === to ? from : `${from} – ${to}`;
    }
    return from ? _t("From %s", from) : _t("Until %s", to);
}

/** Short text of a value, for the button of the filter. */
export function describeValue(type, value) {
    if (!hasValue(type, value)) {
        return "";
    }
    if (type === "date") {
        if (value.preset) {
            return PRESETS.find(([key]) => key === value.preset)?.[1].toString() || "";
        }
        const [from, to] = [value.from, value.to].map((day) => day && formatDate(deserializeDate(day)));
        return describeRange(from, to);
    }
    if (type === "number") {
        const [first, second] = [value.value, value.value2].map((number) =>
            isNumber(number)
                ? formatFloat(number, { digits: [16, Number.isInteger(number) ? 0 : 2] })
                : ""
        );
        return value.op === "between"
            ? describeRange(first, second)
            : `${{ "=": "=", "!=": "≠", ">=": "≥", "<=": "≤" }[value.op]} ${first}`;
    }
    const operator = TEXT_OPERATORS.find(([key]) => key === value.op)[1].toString().toLowerCase();
    if (value.values) {
        const [first, ...others] = value.values;
        const names = others.length ? `${first} +${others.length}` : first;
        return value.op === "in" ? names : `${operator} ${names}`;
    }
    return `${operator} "${value.text}"`;
}
