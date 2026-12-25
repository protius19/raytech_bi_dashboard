/** @odoo-module **/

import { Component, proxy, signal, t, useListener, useProps } from "@odoo/owl";
import { useLayoutEffect } from "@web/owl2/utils";

/** A button that opens a small panel below it. */
export class BiPopover extends Component {
    static template = "raytech_bi_dashboard.Popover";
    props = useProps({
        buttonClass: t.string().optional(),
        title: t.string().optional(),
        slots: t.object(),
    });

    setup() {
        this.rootRef = signal.ref();
        this.panelRef = signal.ref();
        this.state = proxy({ open: false });
        this.close = () => {
            this.state.open = false;
        };
        useListener(
            window,
            "pointerdown",
            (ev) => {
                if (this.state.open && !this.rootRef().contains(ev.target)) {
                    this.close();
                }
            },
            { capture: true }
        );
        useLayoutEffect(
            (open) => {
                if (open) {
                    // Keep the panel inside the window
                    const { left, right } = this.panelRef().getBoundingClientRect();
                    const overflow = Math.max(right - document.documentElement.clientWidth + 8, 0);
                    this.panelRef().style.transform = `translateX(-${Math.min(overflow, Math.max(left - 8, 0))}px)`;
                    this.panelRef().querySelector("input, select, button")?.focus();
                }
            },
            () => [this.state.open]
        );
    }

    toggle() {
        this.state.open = !this.state.open;
    }

    onKeydown(ev) {
        if (ev.key === "Escape" && this.state.open) {
            ev.stopPropagation();
            this.close();
        }
    }
}
