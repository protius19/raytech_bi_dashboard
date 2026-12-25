/** @odoo-module **/

import { Component, onWillUnmount, onWillStart, useEffect, useRef, useState } from "@odoo/owl";
import { loadCSS, loadJS } from "@web/core/assets";
import { deserializeDate, deserializeDateTime } from "@web/core/l10n/dates";
import { localization } from "@web/core/l10n/localization";

const LIB = "/web/static/lib/fullcalendar";
const { DateTime } = luxon;

/** Month calendar of one widget. Loads the records of the month on screen. */
export class BiCalendar extends Component {
    static template = "raytech_bi_dashboard.Calendar";
    static props = {
        data: Object,
        fetchEvents: Function,
        onOpen: Function,
    };

    setup() {
        this.ref = useRef("calendar");
        this.state = useState({ title: "", error: "", more: false });
        this.calendar = null;
        onWillStart(async () => {
            await loadJS(`${LIB}/core/main.js`);
            await Promise.all([
                loadJS(`${LIB}/daygrid/main.js`),
                loadCSS(`${LIB}/core/main.css`),
                loadCSS(`${LIB}/daygrid/main.css`),
            ]);
        });
        useEffect(
            () => {
                this.renderCalendar();
                return () => this.destroyCalendar();
            },
            () => [this.props.data]
        );
        onWillUnmount(() => this.destroyCalendar());
    }

    destroyCalendar() {
        this.calendar?.destroy();
        this.calendar = null;
    }

    renderCalendar() {
        // Dates are passed as the user's local time without a zone, so the calendar shows them unchanged.
        this.calendar = new window.FullCalendar.Calendar(this.ref.el, {
            plugins: ["dayGrid"],
            defaultView: "dayGridMonth",
            header: false,
            height: "parent",
            timeZone: "UTC",
            now: DateTime.local().toISO({ includeOffset: false }),
            locale: luxon.Settings.defaultLocale,
            dir: localization.direction,
            firstDay: this.props.data.week_start,
            eventLimit: true,
            fixedWeekCount: false,
            displayEventTime: false,
            datesRender: ({ view }) => {
                this.state.title = DateTime.fromJSDate(view.currentStart, { zone: "utc" }).toFormat("LLLL yyyy");
            },
            events: async (info, success) => success(await this.loadEvents(info)),
            eventClick: ({ event }) => this.props.onOpen(Number(event.id)),
        });
        this.calendar.render();
    }

    async loadEvents({ startStr, endStr }) {
        const data = await this.props.fetchEvents(startStr.slice(0, 10), endStr.slice(0, 10));
        this.state.error = data.error || "";
        this.state.more = data.more || false;
        const read = (value, type) => (type === "date" ? deserializeDate(value) : deserializeDateTime(value));
        return (data.events || []).map((event) => {
            const start = read(event.start, data.start_type);
            // The calendar leaves out the last day, Odoo includes it
            const end = event.end && read(event.end, data.end_type).plus({ days: 1 });
            return {
                id: String(event.id),
                title: event.title,
                start: start.toISODate(),
                end: end && end > start ? end.toISODate() : undefined,
                allDay: true,
            };
        });
    }

    move(direction) {
        this.calendar[direction]();
    }
}
