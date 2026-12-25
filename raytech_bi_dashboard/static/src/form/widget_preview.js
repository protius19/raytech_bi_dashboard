/** @odoo-module **/

import { Component, proxy, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { KeepLast } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { useDebounced } from "@web/core/utils/timing";
import { useRecordObserver } from "@web/model/relational_model/utils";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";
import { BiWidgetView } from "../widget_view/widget_view";

const PREVIEW_FIELDS = [
    "model_id", "domain", "chart_type", "aggregator", "measure_id", "groupby_id", "groupby_interval",
    "column_id", "column_interval", "sort_by", "row_limit", "stacked", "horizontal",
    "aggregator2", "measure2_id", "aggregator3", "measure3_id", "second_axis", "date_id", "period", "higher_is_better",
    "target_value", "order_id", "order_desc", "date_end_id", "text_content",
];
const NUMBER_TYPES = ["kpi", "gauge"];
const UNGROUPED_TYPES = [...NUMBER_TYPES, "list", "calendar", "text"];

/** A many2one is [id, name] or {id, display_name}, depending on the version of Odoo. */
const getId = (value) => (Array.isArray(value) ? value[0] : value?.id ?? value);

/** Shows the widget as it will look, while its form is being filled in. */
export class BiWidgetPreview extends Component {
    static template = "raytech_bi_dashboard.WidgetPreview";
    static components = { BiWidgetView };
    props = useProps(standardWidgetProps);

    setup() {
        this.orm = useService("orm");
        this.keepLast = new KeepLast();
        this.state = proxy({ data: null, hint: "" });
        this.lastValues = null;
        this.loadSoon = useDebounced((values) => this.load(values), 300);
        useRecordObserver((record) => {
            const values = {};
            for (const name of PREVIEW_FIELDS) {
                values[name] = getId(record.data[name]);
            }
            values.field_ids = record.data.field_ids.records
                .filter((line) => line.data.field_id)
                .map((line) => [0, 0, { field_id: getId(line.data.field_id), sequence: line.data.sequence }]);
            const serialized = JSON.stringify(values);
            if (serialized === this.lastValues) {
                return;
            }
            this.lastValues = serialized;
            this.state.hint = this.getHint(values);
            if (!this.state.hint) {
                this.loadSoon(values);
            }
        });
    }

    getHint(values) {
        const type = values.chart_type;
        if (type === "text") {
            return values.text_content ? "" : _t("Write the text to show.");
        }
        if (!values.model_id) {
            return _t("Choose a data source to see a preview.");
        }
        if (!UNGROUPED_TYPES.includes(type) && !values.groupby_id) {
            return _t("Choose a field to group by.");
        }
        const needsMeasure =
            (!["list", "calendar"].includes(type) && values.aggregator !== "count" && !values.measure_id) ||
            (["combo", "scatter", "bubble"].includes(type) && values.aggregator2 !== "count" && !values.measure2_id) ||
            (type === "bubble" && values.aggregator3 !== "count" && !values.measure3_id);
        if (needsMeasure) {
            return _t("Choose the field to calculate with.");
        }
        if ((type === "calendar" || (NUMBER_TYPES.includes(type) && values.period)) && !values.date_id) {
            return _t("Choose the date field.");
        }
        if (type === "gauge" && !(values.target_value > 0)) {
            return _t("Set a target above zero.");
        }
        if (type === "list" && !values.field_ids.length) {
            return _t("Add at least one column.");
        }
        return "";
    }

    fetchEvents(dateFrom, dateTo) {
        return this.orm.silent.call("raytech.bi.widget", "preview_events", [
            JSON.parse(this.lastValues),
            dateFrom,
            dateTo,
        ]);
    }

    async load(values) {
        const data = await this.keepLast.add(
            this.orm.silent.call("raytech.bi.widget", "preview_data", [values])
        );
        this.state.data = data;
    }
}

registry.category("view_widgets").add("raytech_bi_preview", { component: BiWidgetPreview });
