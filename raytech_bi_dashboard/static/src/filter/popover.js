/** @odoo-module **/

import { Component, useEffect, useExternalListener, useRef, useState } from "@odoo/owl";

/** A button that opens a small panel below it. */
export class BiPopover extends Component {
    static template = "raytech_bi_dashboard.Popover";
    static props = {
        buttonClass: { type: String, optional: true },
        title: { type: String, optional: true },
        slots: Object,
    };

    setup() {
        this.rootRef = useRef("root");
        this.panelRef = useRef("panel");
        this.state = useState({ open: false });
        this.close = () => {
            this.state.open = false;
        };
        useExternalListener(
            window,
            "pointerdown",
            (ev) => {
                if (this.state.open && !this.rootRef.el.contains(ev.target)) {
                    this.close();
                }
            },
            { capture: true }
        );
        useEffect(
            (open) => {
                if (open) {
                    // Keep the panel inside the window
                    const { left, right } = this.panelRef.el.getBoundingClientRect();
                    const overflow = Math.max(right - document.documentElement.clientWidth + 8, 0);
                    this.panelRef.el.style.transform = `translateX(-${Math.min(overflow, Math.max(left - 8, 0))}px)`;
                    this.panelRef.el.querySelector("input, select, button")?.focus();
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
