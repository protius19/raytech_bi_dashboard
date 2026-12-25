/** @odoo-module **/

import { Component, onWillStart, onWillUpdateProps, useRef, useState } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { KeepLast } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { useSortable } from "@web/core/utils/sortable_owl";
import { Layout } from "@web/search/layout";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { SelectCreateDialog } from "@web/views/view_dialogs/select_create_dialog";
import { BiWidgetView } from "../widget_view/widget_view";

const WIDTHS = [
    ["3", _t("One quarter")],
    ["4", _t("One third")],
    ["6", _t("Half")],
    ["8", _t("Two thirds")],
    ["12", _t("Full width")],
];
const HEIGHTS = [
    ["tiny", _t("Very low")],
    ["small", _t("Low")],
    ["medium", _t("Medium")],
    ["large", _t("High")],
];

/** One widget on a dashboard. Loads its own data, so a slow widget does not hold up the others. */
export class BiWidgetCard extends Component {
    static template = "raytech_bi_dashboard.WidgetCard";
    static components = { BiWidgetView };
    static props = {
        line: Object,
        editing: Boolean,
        refreshKey: Number,
        onChange: Function,
        onRemove: Function,
    };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.keepLast = new KeepLast();
        this.state = useState({ data: null, loading: false, showTable: false });
        this.widths = WIDTHS;
        this.heights = HEIGHTS;
        // Not awaited: the dashboard appears first, the numbers follow.
        onWillStart(() => {
            this.load();
        });
        onWillUpdateProps((nextProps) => {
            if (nextProps.refreshKey !== this.props.refreshKey) {
                this.load();
            }
        });
    }

    get canToggle() {
        const { data } = this.state;
        return Boolean(data?.rows) && !["pivot", "heatmap"].includes(data.chart_type);
    }

    get subtitle() {
        const { data } = this.state;
        return data ? [...(data.measures || []).map((measure) => measure.label), data.row_label].filter(Boolean).join(" · ") : "";
    }

    fetchEvents(dateFrom, dateTo) {
        return this.orm.silent.call("raytech.bi.widget", "get_events", [[this.props.line.widget_id], dateFrom, dateTo]);
    }

    async load() {
        this.state.loading = true;
        try {
            this.state.data = await this.keepLast.add(
                this.orm.silent.call("raytech.bi.widget", "get_data", [[this.props.line.widget_id]])
            );
        } catch (error) {
            this.state.data = { error: _t("This widget could not be loaded.") };
            throw error;
        } finally {
            this.state.loading = false;
        }
    }

    toggleTable() {
        this.state.showTable = !this.state.showTable;
    }

    openWidget() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "raytech.bi.widget",
            res_id: this.props.line.widget_id,
            views: [[false, "form"]],
        });
    }
}

export class BiDashboard extends Component {
    static template = "raytech_bi_dashboard.Dashboard";
    static components = { Layout, BiWidgetCard };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.dialog = useService("dialog");
        this.gridRef = useRef("grid");
        this.state = useState({ dashboard: null, editing: false, refreshKey: 0 });

        const { params, context } = this.props.action;
        // A menu item carries the dashboard in its params, the "Open" button in the context.
        this.dashboardId = params?.dashboard_id || Number(context?.active_id) || false;

        onWillStart(() => this.load());

        useSortable({
            enable: () => this.state.editing,
            ref: this.gridRef,
            elements: ".o_bi_card",
            handle: ".o_bi_handle",
            cursor: "grabbing",
            onDrop: ({ element, previous }) => this.moveLine(element, previous),
        });
    }

    async load() {
        if (!this.dashboardId) {
            return;
        }
        this.state.dashboard = await this.orm.call("raytech.bi.dashboard", "get_dashboard", [[this.dashboardId]]);
        this.env.config.setDisplayName(this.state.dashboard.name);
    }

    get lines() {
        return this.state.dashboard ? this.state.dashboard.lines : [];
    }

    async saveLines(commands) {
        await this.orm.write("raytech.bi.dashboard", [this.dashboardId], { line_ids: commands });
    }

    async refresh() {
        await this.load();
        this.state.refreshKey++;
    }

    toggleEditing() {
        this.state.editing = !this.state.editing;
    }

    async moveLine(element, previous) {
        const lines = [...this.lines];
        const id = Number(element.dataset.id);
        const [line] = lines.splice(lines.findIndex((item) => item.id === id), 1);
        const position = previous ? lines.findIndex((item) => item.id === Number(previous.dataset.id)) + 1 : 0;
        lines.splice(position, 0, line);
        this.state.dashboard.lines = lines;
        await this.saveLines(lines.map((item, index) => [1, item.id, { sequence: index + 1 }]));
    }

    async changeLine(line, values) {
        Object.assign(line, values);
        await this.saveLines([[1, line.id, values]]);
    }

    removeLine(line) {
        this.dialog.add(ConfirmationDialog, {
            title: _t("Remove from dashboard"),
            body: _t("%s is taken off this dashboard. The widget itself is kept.", line.name),
            confirmLabel: _t("Remove"),
            confirm: async () => {
                await this.saveLines([[2, line.id]]);
                await this.load();
            },
            cancel: () => {},
        });
    }

    addWidgets() {
        this.dialog.add(SelectCreateDialog, {
            title: _t("Add Widgets"),
            resModel: "raytech.bi.widget",
            domain: [["id", "not in", this.lines.map((line) => line.widget_id)]],
            context: {},
            onSelected: async (widgetIds) => {
                const last = this.lines.length;
                await this.saveLines(
                    widgetIds.map((widgetId, index) => [0, 0, { widget_id: widgetId, sequence: last + index + 1 }])
                );
                await this.load();
            },
        });
    }

    openSettings() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "raytech.bi.dashboard",
            res_id: this.dashboardId,
            views: [[false, "form"]],
        });
    }
}

registry.category("actions").add("raytech_bi_dashboard.dashboard", BiDashboard);
