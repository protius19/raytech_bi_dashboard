/** @odoo-module **/

import { Component, onMounted, proxy, t, useProps } from "@odoo/owl";
import { KeepLast } from "@web/core/utils/concurrency";
import { useDebounced } from "@web/core/utils/timing";
import { NUMBER_OPERATORS, PRESETS, TEXT_OPERATORS } from "./filter_value";

/** Inputs for the value of one filter. Reports every change; the parent decides when to apply it. */
export class BiFilterEditor extends Component {
    static template = "raytech_bi_dashboard.FilterEditor";
    props = useProps({
        type: t.string(),
        value: t.or([t.object(), t.literal(null)]).optional(),
        loadOptions: t.function(),
        // (value, done): done is true when the choice needs no further input
        onChange: t.function(),
    });

    setup() {
        this.presets = PRESETS;
        this.operators = { number: NUMBER_OPERATORS, text: TEXT_OPERATORS }[this.props.type];
        const value = this.props.value || {};
        this.state = proxy({
            preset: value.preset || "",
            from: value.from || "",
            to: value.to || "",
            op: value.op || this.operators?.[0][0],
            value: value.value ?? "",
            value2: value.value2 ?? "",
            values: [...(value.values || [])],
            text: value.text || "",
            search: "",
            options: [],
            loading: false,
        });
        this.keepLast = new KeepLast();
        this.searchSoon = useDebounced(() => this.load(), 250);
        onMounted(() => {
            if (this.isList) {
                this.load();
            }
        });
    }

    get isList() {
        return this.props.type === "text" && ["in", "not_in"].includes(this.state.op);
    }

    /** Chosen values first, so they stay visible while searching. */
    get options() {
        const { values, options } = this.state;
        return [...values, ...options.filter((option) => !values.includes(option))];
    }

    async load() {
        this.state.loading = true;
        try {
            this.state.options = await this.keepLast.add(this.props.loadOptions(this.state.search.trim()));
        } finally {
            this.state.loading = false;
        }
    }

    report(done = false) {
        const { preset, from, to, op, value, value2, values, text } = this.state;
        const number = (input) => (input === "" ? null : Number(input));
        const result = {
            date: () => (preset ? { preset } : { from: from || null, to: to || null }),
            number: () =>
                op === "between"
                    ? { op, value: number(value), value2: number(value2) }
                    : { op, value: number(value) },
            text: () => (this.isList ? { op, values: [...values] } : { op, text }),
        }[this.props.type]();
        this.props.onChange(result, done);
    }

    choosePreset(preset) {
        Object.assign(this.state, { preset, from: "", to: "" });
        this.report(true);
    }

    setDate(name, value) {
        Object.assign(this.state, { [name]: value, preset: "" });
        this.report();
    }

    set(name, value) {
        const wasList = this.isList;
        this.state[name] = value;
        if (this.isList && !wasList) {
            this.load();
        }
        this.report();
    }

    onSearch(value) {
        this.state.search = value;
        this.searchSoon();
    }

    onSearchKeydown(ev) {
        // A text that is not in the list can be added as it is
        const text = this.state.search.trim();
        if (ev.key === "Enter" && text) {
            ev.preventDefault();
            ev.stopPropagation();
            const known = this.state.options.find((option) => option.toLowerCase() === text.toLowerCase());
            this.toggleOption(known || text, true);
            this.state.search = "";
            this.load();
        }
    }

    toggleOption(option, checked) {
        const values = this.state.values.filter((value) => value !== option);
        this.state.values = checked ? [...values, option] : values;
        this.report();
    }
}
