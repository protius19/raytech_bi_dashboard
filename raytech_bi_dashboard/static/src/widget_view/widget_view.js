/** @odoo-module **/

import { Component, onWillStart, signal, t, useProps } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { cookie } from "@web/core/browser/cookie";
import { Domain } from "@web/core/domain";
import { _t } from "@web/core/l10n/translation";
import { deserializeDate, deserializeDateTime, formatDate, formatDateTime } from "@web/core/l10n/dates";
import { useService } from "@web/core/utils/hooks";
import { formatFloat, formatInteger, formatMonetary } from "@web/views/fields/formatters";
import { useLayoutEffect } from "@web/owl2/utils";
import { BiCalendar } from "./calendar";

const SLICES = ["donut", "pie", "polar"];
const NO_NEGATIVES = [...SLICES, "funnel"];
const PREVIOUS_LABELS = {
    day: _t("than yesterday"),
    week: _t("than at this point last week"),
    month: _t("than at this point last month"),
    quarter: _t("than at this point last quarter"),
    year: _t("than at this point last year"),
    custom: _t("than the period before"),
};

// Eight colours in an order that stays distinguishable for colour-blind readers.
const THEMES = {
    light: {
        series: ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"],
        other: "#a6a6a6",
        surface: "#ffffff",
        text: "#666666",
        grid: "#e8e8e8",
    },
    dark: {
        series: ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
        other: "#7d7d7d",
        surface: "#262a36",
        text: "#b5b5b5",
        grid: "#3c3f4c",
    },
};

// From the lowest to the highest value; the text turns white on the dark half.
const HEAT = [
    "#cce3fd", "#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1", "#519ced", "#338ced",
    "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e",
];

function shorten(label, length = 24) {
    return label.length > length ? `${label.slice(0, length - 1)}…` : label;
}

function alpha(color, opacity) {
    return color + Math.round(opacity * 255).toString(16).padStart(2, "0");
}

/** Draws the data of one widget. */
export class BiWidgetView extends Component {
    static template = "raytech_bi_dashboard.WidgetView";
    static components = { BiCalendar };
    props = useProps({
        data: t.object(),
        fetchEvents: t.function().optional(),
        showTable: t.boolean().optional(),
        // Receives getImage(), for the download button of a dashboard
        api: t.object().optional(),
    });

    setup() {
        this.action = useService("action");
        this.canvasRef = signal.ref();
        this.theme = THEMES[cookie.get("color_scheme") === "dark" ? "dark" : "light"];
        this.chart = null;
        if (this.props.api) {
            this.props.api.getImage = (title, subtitle) => this.getImage(title, subtitle);
        }
        onWillStart(() => loadBundle("web.chartjs_lib"));
        useLayoutEffect(
            () => {
                this.renderChart();
                return () => this.destroyChart();
            },
            () => [this.props.data, this.props.showTable]
        );
    }

    get data() {
        return this.props.data;
    }

    get kind() {
        return this.data.chart_type;
    }

    get isTable() {
        return ["pivot", "heatmap"].includes(this.kind) || (this.props.showTable && Boolean(this.data.rows));
    }

    get isSlices() {
        return SLICES.includes(this.kind);
    }

    get isEmpty() {
        return (this.data.rows && !this.data.rows.length) || (this.data.records && !this.data.records.length);
    }

    /** Why the values cannot be drawn as parts of a whole, or false. */
    get shareProblem() {
        if (!NO_NEGATIVES.includes(this.kind) || this.isTable) {
            return false;
        }
        if (this.data.rows.some((row) => row.total < 0)) {
            return _t("Some values are negative, so this chart cannot show them. Use a bar chart instead.");
        }
        return this.sliceTotal ? false : _t("All values are zero.");
    }

    get overallLabel() {
        return _t("Total");
    }

    get sliceTotal() {
        return this.data.rows.reduce((sum, row) => sum + (row.total || 0), 0);
    }

    get truncatedMessage() {
        const { more_rows, more_columns, more_records, records, rows, columns } = this.data;
        const parts = [];
        if (more_records) {
            parts.push(_t("Showing %s records; there are more.", records.length));
        }
        if (more_rows) {
            parts.push(_t("Showing %s groups; there are more.", rows.length));
        }
        if (more_columns) {
            parts.push(_t("Showing %s columns; there are more.", columns.length));
        }
        if (parts.length && this.isTable) {
            parts.push(_t("Totals include everything."));
        }
        return parts.join(" ");
    }

    /** Format a value of the first, second or third number of the widget. */
    format(value, position = 0) {
        if (value === null || value === undefined || value === false) {
            return "";
        }
        const { is_integer, digits } = this.data.measures[position];
        return is_integer ? formatInteger(value) : formatFloat(value, { digits });
    }

    formatTick(value, position = 0) {
        if (Math.abs(value) >= 10000) {
            // 800k instead of 800.0k
            return formatFloat(value, { humanReadable: true, decimals: 1 }).replace(/[.,]0(?=\D*$)/, "");
        }
        const digits = this.data.measures[position].digits || [16, 2];
        return Number.isInteger(value) ? formatInteger(value) : formatFloat(value, { digits });
    }

    percentage(value) {
        return this.share(value, this.sliceTotal);
    }

    share(value, whole) {
        return whole ? `${formatFloat((100 * (value || 0)) / whole, { digits: [16, 1] })}%` : "";
    }

    color(item, index) {
        return item.other ? this.theme.other : this.theme.series[index % this.theme.series.length];
    }

    // ---------------------------------------------------------------------
    // Chart
    // ---------------------------------------------------------------------

    destroyChart() {
        if (this.chart) {
            this.chart.destroy();
            this.chart = null;
        }
    }

    renderChart() {
        this.destroyChart();
        if (!this.canvasRef()) {
            return;
        }
        const config = {
            donut: () => this.sliceConfig("doughnut"),
            pie: () => this.sliceConfig("pie"),
            polar: () => this.sliceConfig("polarArea"),
            radar: () => this.radarConfig(),
            scatter: () => this.pointConfig(),
            bubble: () => this.pointConfig(),
            gauge: () => this.gaugeConfig(),
        }[this.kind]?.() || this.barConfig();
        this.chart = new window.Chart(this.canvasRef(), config);
    }

    baseOptions() {
        return {
            responsive: true,
            maintainAspectRatio: false,
            animation: false,
            onHover: (ev, elements) => {
                ev.native.target.style.cursor = elements.length ? "pointer" : "default";
            },
        };
    }

    /** Datasets of a bar, line, area or radar chart: one per series, or a single one. */
    seriesDatasets(style) {
        const { rows, columns, cells, measures, additive } = this.data;
        if (!columns.length) {
            return [{
                label: measures[0].label,
                data: rows.map((row) => row.total),
                ...style(this.theme.series[0], 0),
            }];
        }
        return columns.map((column, index) => ({
            label: column.label,
            // No records means zero for a count or a sum, and nothing at all for an average
            data: cells.map((values) => values[index] ?? (additive ? 0 : null)),
            ...style(this.color(column, index), index),
        }));
    }

    lineStyle(color) {
        return {
            borderColor: color,
            backgroundColor: color,
            borderWidth: 2,
            borderJoinStyle: "round",
            pointRadius: this.data.rows.length > 40 ? 0 : 3,
            pointHoverRadius: 5,
        };
    }

    /** Bar, line, area, and bars combined with a line. */
    barConfig() {
        const { rows, columns, measures, second_axis } = this.data;
        const isLine = ["line", "area"].includes(this.kind);
        const isCombo = this.kind === "combo";
        const horizontal = this.kind === "bar" && this.data.horizontal;
        const isStacked = columns.length > 0 && this.data.stacked && this.kind !== "line";
        const datasets = this.seriesDatasets((color, index) => {
            if (isLine) {
                return {
                    ...this.lineStyle(color),
                    ...(this.kind === "area" && {
                        backgroundColor: alpha(color, isStacked ? 0.45 : 0.12),
                        pointBackgroundColor: color,
                        fill: isStacked && index ? "-1" : "origin",
                    }),
                };
            }
            return {
                maxBarThickness: 24,
                borderRadius: isStacked ? 0 : 4,
                borderColor: this.theme.surface,
                borderWidth: isStacked ? 1 : 0,
                backgroundColor: color,
                order: 1,
            };
        });
        if (isCombo) {
            datasets.push({
                ...this.lineStyle(this.theme.series[1]),
                type: "line",
                label: measures[1].label,
                data: rows.map((row) => row.extra[0]),
                yAxisID: second_axis ? "y2" : "y",
                order: 0,
            });
        }
        const position = (item) => (isCombo && item.datasetIndex === 1 ? 1 : 0);
        const ticks = { color: this.theme.text };
        const categoryAxis = {
            stacked: isStacked,
            grid: { display: false },
            border: { color: this.theme.grid },
            ticks: {
                ...ticks,
                autoSkip: !horizontal || rows.length > 40,
                callback: (value, index) => shorten(rows[index]?.label ?? ""),
            },
        };
        const valueAxis = {
            stacked: isStacked,
            beginAtZero: true,
            grid: { color: this.theme.grid },
            border: { display: false },
            ticks: { ...ticks, maxTicksLimit: 6, callback: (value) => this.formatTick(value) },
        };
        const scales = horizontal ? { x: valueAxis, y: categoryAxis } : { x: categoryAxis, y: valueAxis };
        if (isCombo && second_axis) {
            scales.y.title = { display: true, text: shorten(measures[0].label, 40), color: this.theme.text };
            scales.y2 = {
                ...valueAxis,
                position: "right",
                grid: { display: false },
                title: { display: true, text: shorten(measures[1].label, 40), color: this.theme.text },
                ticks: { ...valueAxis.ticks, callback: (value) => this.formatTick(value, 1) },
            };
        }
        return {
            type: isLine ? "line" : "bar",
            data: { labels: rows.map((row) => row.label), datasets },
            options: {
                ...this.baseOptions(),
                indexAxis: horizontal ? "y" : "x",
                interaction: { mode: "nearest", axis: horizontal ? "y" : "x", intersect: false },
                scales,
                plugins: {
                    legend: this.legend(datasets.length > 1),
                    tooltip: {
                        mode: "index",
                        filter: (item) => item.raw !== null,
                        callbacks: {
                            label: (item) => ` ${item.dataset.label}: ${this.format(item.raw, position(item))}`,
                            footer: (items) =>
                                columns.length && items.length > 1 && rows[items[0].dataIndex].total !== null
                                    ? `${_t("Total")}: ${this.format(rows[items[0].dataIndex].total)}`
                                    : "",
                        },
                    },
                },
                onClick: (ev, elements, chart) => {
                    const [element] = chart.getElementsAtEventForMode(ev, "nearest", { intersect: true }, false);
                    if (element) {
                        this.openRecords(rows[element.index], columns[element.datasetIndex]);
                    }
                },
            },
        };
    }

    /** Donut, pie and polar area chart. */
    sliceConfig(type) {
        const { rows } = this.data;
        return {
            type,
            data: {
                labels: rows.map((row) => row.label),
                datasets: [
                    {
                        data: rows.map((row) => row.total),
                        backgroundColor: rows.map((row, index) => this.color(row, index)),
                        borderColor: this.theme.surface,
                        borderWidth: rows.length > 1 ? 2 : 0,
                    },
                ],
            },
            options: {
                ...this.baseOptions(),
                ...(type === "doughnut" && { cutout: "62%" }),
                ...(type === "polarArea" && {
                    scales: { r: { grid: { color: this.theme.grid }, ticks: { display: false } } },
                }),
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: (item) => ` ${this.format(item.raw)} (${this.percentage(item.raw)})`,
                        },
                    },
                },
                onClick: (ev, elements) => {
                    if (elements.length) {
                        this.openRecords(rows[elements[0].index]);
                    }
                },
            },
        };
    }

    legend(display) {
        return {
            display,
            position: "top",
            align: "start",
            labels: {
                color: this.theme.text,
                boxWidth: 10,
                boxHeight: 10,
                sort: (a, b) => a.datasetIndex - b.datasetIndex,
                generateLabels: (chart) =>
                    window.Chart.defaults.plugins.legend.labels.generateLabels(chart).map((item) => ({
                        ...item,
                        text: shorten(item.text, 40),
                        fillStyle: chart.data.datasets[item.datasetIndex].pointBackgroundColor || item.fillStyle,
                        lineWidth: 0,
                    })),
            },
        };
    }

    radarConfig() {
        const { rows, columns } = this.data;
        const datasets = this.seriesDatasets((color) => ({
            ...this.lineStyle(color),
            backgroundColor: alpha(color, 0.12),
            pointBackgroundColor: color,
        }));
        return {
            type: "radar",
            data: { labels: rows.map((row) => shorten(row.label)), datasets },
            options: {
                ...this.baseOptions(),
                scales: {
                    r: {
                        beginAtZero: true,
                        grid: { color: this.theme.grid },
                        angleLines: { color: this.theme.grid },
                        pointLabels: { color: this.theme.text },
                        ticks: {
                            color: this.theme.text,
                            backdropColor: "transparent",
                            maxTicksLimit: 5,
                            callback: (value) => this.formatTick(value),
                        },
                    },
                },
                plugins: {
                    legend: this.legend(datasets.length > 1),
                    tooltip: {
                        callbacks: {
                            title: (items) => rows[items[0].dataIndex].label,
                            label: (item) => ` ${item.dataset.label}: ${this.format(item.raw)}`,
                        },
                    },
                },
                onClick: (ev, elements) => {
                    if (elements.length) {
                        this.openRecords(rows[elements[0].index], columns[elements[0].datasetIndex]);
                    }
                },
            },
        };
    }

    /** Scatter plot and bubble chart: one point per group. */
    pointConfig() {
        const { measures } = this.data;
        const isBubble = this.kind === "bubble";
        const rows = this.data.rows.filter((row) => row.total !== null && row.extra[0] !== null);
        const largest = Math.max(...rows.map((row) => row.extra[1] || 0), 0);
        const points = rows.map((row) => ({
            x: row.total,
            y: row.extra[0],
            // The area, not the radius, stands for the value
            ...(isBubble && { r: 3 + 22 * Math.sqrt(largest ? Math.max(row.extra[1] || 0, 0) / largest : 0) }),
        }));
        const axis = (position) => ({
            grid: { color: this.theme.grid },
            border: { color: this.theme.grid },
            title: { display: true, text: shorten(measures[position].label, 40), color: this.theme.text },
            ticks: {
                color: this.theme.text,
                maxTicksLimit: 7,
                callback: (value) => this.formatTick(value, position),
            },
        });
        const color = this.theme.series[0];
        return {
            type: isBubble ? "bubble" : "scatter",
            data: {
                datasets: [{
                    data: points,
                    backgroundColor: isBubble ? alpha(color, 0.45) : color,
                    borderColor: isBubble ? color : this.theme.surface,
                    borderWidth: 1,
                    ...(!isBubble && { pointRadius: 5, pointHoverRadius: 7 }),
                }],
            },
            options: {
                ...this.baseOptions(),
                layout: { padding: isBubble ? 16 : 6 },
                scales: { x: axis(0), y: axis(1) },
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            title: (items) => rows[items[0].dataIndex].label,
                            label: (item) => {
                                const row = rows[item.dataIndex];
                                return [row.total, ...row.extra].map(
                                    (value, position) => ` ${measures[position].label}: ${this.format(value, position)}`
                                );
                            },
                        },
                    },
                },
                onClick: (ev, elements) => {
                    if (elements.length) {
                        this.openRecords(rows[elements[0].index]);
                    }
                },
            },
        };
    }

    gaugeConfig() {
        const { value, target } = this.data;
        const reached = Math.min(Math.max((value || 0) / target, 0), 1);
        return {
            type: "doughnut",
            data: {
                datasets: [{
                    data: [reached, 1 - reached],
                    backgroundColor: [this.theme.series[0], this.theme.grid],
                    borderWidth: 0,
                }],
            },
            options: {
                ...this.baseOptions(),
                onHover: undefined,
                rotation: -90,
                circumference: 180,
                cutout: "75%",
                plugins: { legend: { display: false }, tooltip: { enabled: false } },
            },
        };
    }

    // ---------------------------------------------------------------------
    // Number, funnel, heatmap and list
    // ---------------------------------------------------------------------

    /** Change of a number compared with the period before. */
    get change() {
        const { value, previous, period, higher_is_better } = this.data;
        if (!previous) {
            return false;
        }
        const label = PREVIOUS_LABELS[period];
        const difference = (value || 0) - (previous.value || 0);
        if (!previous.value) {
            return { text: _t("Previous period: %s", this.format(previous.value || 0)), label: "", className: "text-muted" };
        }
        if (!difference) {
            return { text: _t("No change"), label, icon: "remove", className: "text-muted" };
        }
        const percentage = formatFloat(Math.abs((100 * difference) / previous.value), { digits: [16, 1] });
        return {
            text: difference > 0 ? _t("%s% more", percentage) : _t("%s% less", percentage),
            label,
            icon: difference > 0 ? "arrow_upward" : "arrow_downward",
            className: difference > 0 === higher_is_better ? "text-success" : "text-danger",
        };
    }

    funnelWidth(row) {
        const largest = Math.max(...this.data.rows.map((item) => item.total || 0));
        return (100 * (row.total || 0)) / largest;
    }

    /** One hue, from light for the lowest to dark for the highest value. */
    heatStyle(value) {
        if (this.kind !== "heatmap" || !(value > 0)) {
            return "";
        }
        const { cells, columns, rows } = this.data;
        const values = columns.length ? cells.flat() : rows.map((row) => row.total);
        const share = value / Math.max(...values.map((item) => item || 0));
        const step = Math.min(Math.floor(share * HEAT.length), HEAT.length - 1);
        return `background-color: ${HEAT[step]}; color: ${step > 6 ? "#ffffff" : "#111827"};`;
    }

    isNumeric(column) {
        return ["integer", "float", "monetary"].includes(column.type);
    }

    formatCell(record, column) {
        const value = record[column.name];
        if (column.type === "boolean") {
            return value ? _t("Yes") : _t("No");
        }
        if (value === false || value === null) {
            return "";
        }
        switch (column.type) {
            case "integer":
                return formatInteger(value);
            case "float":
                return formatFloat(value, { digits: column.digits });
            case "monetary":
                return formatMonetary(value, { currencyId: record[column.currency_field]?.[0] });
            case "date":
                return formatDate(deserializeDate(value));
            case "datetime":
                return formatDateTime(deserializeDateTime(value), { showSeconds: false });
            case "selection":
                return column.selection[value] ?? value;
            case "many2one":
                return value[1];
        }
        return value;
    }

    openRecord(resId) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: this.data.model,
            res_id: resId,
            views: [[false, "form"]],
        });
    }

    // ---------------------------------------------------------------------
    // Image
    // ---------------------------------------------------------------------

    /** The chart with its title and legend as a PNG data URL. */
    getImage(title, subtitle) {
        if (!this.chart) {
            return "";
        }
        const { canvas, currentDevicePixelRatio: ratio, width, height } = this.chart;
        const legend = this.isSlices ? this.data.rows : [];
        const [margin, head, line] = [20, 56, 22];
        const legendWidth = legend.length ? 320 : 0;
        const bodyHeight = Math.max(height + (this.kind === "gauge" ? 30 : 0), legend.length * line);
        const image = document.createElement("canvas");
        image.width = (Math.max(width + legendWidth, 360) + 2 * margin) * ratio;
        image.height = (head + bodyHeight + 2 * margin) * ratio;
        const context = image.getContext("2d");
        const font = getComputedStyle(document.body).fontFamily;
        const write = (text, x, y, { size = 13, weight = 400, align = "left", color = this.theme.text } = {}) => {
            context.font = `${weight} ${size}px ${font}`;
            context.textAlign = align;
            context.fillStyle = color;
            context.fillText(text, x, y);
        };
        const strong = this.theme === THEMES.dark ? "#ffffff" : "#1f2937";
        context.scale(ratio, ratio);
        context.textBaseline = "middle";
        context.fillStyle = this.theme.surface;
        context.fillRect(0, 0, image.width, image.height);
        write(title, margin, margin + 10, { size: 18, weight: 600, color: strong });
        write(subtitle, margin, margin + 32);
        const top = margin + head;
        context.drawImage(canvas, margin, top, width, height);
        const middle = margin + width / 2;
        if (this.kind === "donut") {
            write(this.formatTick(this.sliceTotal), middle, top + height / 2 - 6, {
                size: 20, weight: 600, align: "center", color: strong,
            });
            write(this.overallLabel.toString(), middle, top + height / 2 + 14, { size: 11, align: "center" });
        } else if (this.kind === "gauge") {
            const { value, target } = this.data;
            write(this.share(value, target), middle, top + height - 12, {
                size: 20, weight: 600, align: "center", color: strong,
            });
            write(`${this.format(value)} / ${this.format(target)}`, middle, top + height + 16, { align: "center" });
        }
        legend.forEach((row, index) => {
            const y = top + (bodyHeight - legend.length * line) / 2 + (index + 0.5) * line;
            context.fillStyle = this.color(row, index);
            context.fillRect(margin + width + 20, y - 5, 10, 10);
            write(shorten(row.label, 26), margin + width + 38, y, { color: strong });
            write(this.format(row.total), margin + width + legendWidth, y, { align: "right" });
        });
        return image.toDataURL("image/png");
    }

    // ---------------------------------------------------------------------
    // Records behind a number
    // ---------------------------------------------------------------------

    openRecords(row, column) {
        if (row?.other || column?.other) {
            return; // "Other" is a remainder of many groups, there is no single filter for it
        }
        const parts = [row, column].filter(Boolean);
        this.action.doAction({
            type: "ir.actions.act_window",
            name: parts.length ? parts.map((part) => part.label).join(" / ") : this.data.model_label,
            res_model: this.data.model,
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain: Domain.and([this.data.domain, ...parts.map((part) => part.domain)]).toList(),
            context: { create: false },
        });
    }
}
