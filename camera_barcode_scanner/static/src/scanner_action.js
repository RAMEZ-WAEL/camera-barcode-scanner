/** @odoo-module **/

import { Component, onWillStart, onMounted, onWillUnmount, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { loadJS } from "@web/core/assets";
import { _t } from "@web/core/l10n/translation";

const LIB_URL = "/camera_barcode_scanner/static/lib/html5-qrcode.min.js";
const READER_ID = "cbs-reader";
const MODEL = "product.product";

export class CameraBarcodeScanner extends Component {
    static template = "camera_barcode_scanner.Scanner";
    static props = { "*": true };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");

        this.state = useState({
            libLoaded: false,
            scanning: false,
            insecure: false,
            busy: false,
            error: "",
            lastCode: "",
            manualCode: "",
            product: null,
            notFound: false,
            // panel: "" | "deliver" | "receive" | "assign"
            panel: "",
            qty: 1,
            note: "",
            // deliver
            recipient: "",
            recipientId: false,
            recipientEmail: "",
            recipientResults: [],
            // receive
            locations: [],
            locationId: false,
            // assign
            assignQuery: "",
            assignResults: [],
            // history
            recent: [],
        });

        this.scanner = null;
        this._audio = null;
        this._acTimer = null;
        this._assignTimer = null;

        onWillStart(async () => {
            try {
                await loadJS(LIB_URL);
                this.state.libLoaded = true;
            } catch {
                this.state.error = _t("Could not load the barcode library.");
            }
        });

        onMounted(() => this.startScanner());
        onWillUnmount(() => {
            if (this._acTimer) clearTimeout(this._acTimer);
            if (this._assignTimer) clearTimeout(this._assignTimer);
            this.stopScanner();
        });
    }

    // ------------------------------------------------------------------
    // Camera
    // ------------------------------------------------------------------
    async startScanner() {
        this.state.error = "";
        this.state.insecure = false;
        if (!window.isSecureContext) {
            this.state.insecure = true;
            return;
        }
        if (!this.state.libLoaded || !window.Html5Qrcode) {
            this.state.error = _t("The barcode library is not available.");
            return;
        }
        try {
            this.scanner = new window.Html5Qrcode(READER_ID, false);
            await this.scanner.start(
                { facingMode: "environment" },
                { fps: 10, qrbox: { width: 260, height: 160 } },
                (decodedText) => this.onScanSuccess(decodedText),
                () => {}
            );
            this.state.scanning = true;
        } catch (err) {
            this.state.error = this._errMsg(err);
            this.state.scanning = false;
        }
    }

    async stopScanner() {
        if (!this.scanner) return;
        try {
            if (this.state.scanning) {
                await this.scanner.stop();
            }
            await this.scanner.clear();
        } catch {
            // ignore teardown errors
        }
        this.scanner = null;
        this.state.scanning = false;
    }

    onScanSuccess(decodedText) {
        if (decodedText === this.state.lastCode && (this.state.product || this.state.notFound)) {
            return;
        }
        this.state.lastCode = decodedText;
        try {
            if (this.scanner) this.scanner.pause(true);
        } catch {
            // pausing is best-effort
        }
        this.lookup(decodedText);
    }

    feedback(success) {
        try {
            const AC = window.AudioContext || window.webkitAudioContext;
            if (AC) {
                this._audio = this._audio || new AC();
                if (this._audio.state === "suspended") this._audio.resume();
                const osc = this._audio.createOscillator();
                const gain = this._audio.createGain();
                osc.type = "sine";
                osc.frequency.value = success ? 880 : 300;
                gain.gain.value = 0.12;
                osc.connect(gain).connect(this._audio.destination);
                osc.start();
                osc.stop(this._audio.currentTime + (success ? 0.12 : 0.22));
            }
        } catch {
            // audio is a nice-to-have
        }
        try {
            navigator.vibrate?.(success ? 60 : [40, 40, 40]);
        } catch {
            // vibration is a nice-to-have
        }
    }

    // ------------------------------------------------------------------
    // Manual entry + lookup
    // ------------------------------------------------------------------
    onManualKeydown(ev) {
        if (ev.key === "Enter") this.searchManual();
    }

    searchManual() {
        const code = (this.state.manualCode || "").trim();
        if (code) {
            this.state.lastCode = code;
            this.lookup(code);
        }
    }

    async lookup(code) {
        this.state.notFound = false;
        this.state.product = null;
        this.state.error = "";
        this.state.panel = "";
        try {
            const res = await this.orm.call(MODEL, "scanner_find_by_barcode", [code]);
            if (res && res.found) {
                this.state.product = res;
                this.state.manualCode = "";
                this.feedback(true);
            } else {
                this.state.notFound = true;
                this.feedback(false);
            }
        } catch (err) {
            this.state.error = this._errMsg(err);
        }
    }

    async refreshProduct() {
        if (!this.state.product) return;
        try {
            const res = await this.orm.call(MODEL, "scanner_find_by_barcode", [this.state.product.barcode]);
            if (res && res.found) this.state.product = res;
        } catch {
            // keep previous figures if refresh fails
        }
    }

    openProduct() {
        if (!this.state.product) return;
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: MODEL,
            res_id: this.state.product.id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    // ------------------------------------------------------------------
    // Panels
    // ------------------------------------------------------------------
    async openPanel(panel) {
        this.state.panel = panel;
        this.state.qty = 1;
        this.state.note = "";
        this.state.recipient = "";
        this.state.recipientId = false;
        this.state.recipientEmail = "";
        this.state.recipientResults = [];
        if (panel === "receive") {
            await this.loadLocations();
        }
    }

    closePanel() {
        this.state.panel = "";
        this.state.recipientResults = [];
    }

    stepQty(delta) {
        const next = Math.round(((Number(this.state.qty) || 0) + delta) * 100) / 100;
        this.state.qty = next < 0 ? 0 : next;
    }

    // ---- Deliver: people autocomplete ----
    onRecipientInput() {
        this.state.recipientId = false;
        this.state.recipientEmail = "";
        if (this._acTimer) clearTimeout(this._acTimer);
        this._acTimer = setTimeout(() => this.searchPartners(), 200);
    }

    async searchPartners() {
        const q = (this.state.recipient || "").trim();
        if (!q) {
            this.state.recipientResults = [];
            return;
        }
        try {
            this.state.recipientResults = await this.orm.call(MODEL, "scanner_search_partners", [q]);
        } catch {
            this.state.recipientResults = [];
        }
    }

    pickRecipient(p) {
        this.state.recipient = p.name;
        this.state.recipientId = p.id;
        this.state.recipientEmail = p.email || "";
        this.state.recipientResults = [];
    }

    async confirmDeliver() {
        if (this.state.busy || !this.state.product) return;
        const qty = Number(this.state.qty) || 0;
        if (qty <= 0) {
            this.notification.add(_t("Enter a quantity greater than zero."), { type: "warning" });
            return;
        }
        this.state.busy = true;
        try {
            const res = await this.orm.call(
                MODEL,
                "scanner_deliver",
                [[this.state.product.id], qty, this.state.recipientId || false,
                 this.state.recipient || false, this.state.note || false]
            );
            this.state.product = res;
            const to = res.recipient ? ` → ${res.recipient}` : "";
            this.notification.add(`${res.moved} × ${res.name}${to}`, { type: "success", title: _t("Delivered") });
            if (res.email_sent) {
                this.notification.add(`✉ ${res.recipient_email}`, { type: "info", title: _t("Email sent") });
            } else if (res.recipient && !res.recipient_email) {
                this.notification.add(_t("No email on file for this person."), { type: "warning" });
            }
            if (res.warning) {
                this.notification.add(res.warning, { type: "warning" });
            }
            this.pushRecent("deliver", res);
            this.feedback(true);
            this.closePanel();
        } catch (err) {
            this.notification.add(this._errMsg(err), { type: "danger", title: _t("Could not deliver") });
        } finally {
            this.state.busy = false;
        }
    }

    // ---- Receive: location picker ----
    async loadLocations() {
        try {
            const res = await this.orm.call(MODEL, "scanner_get_locations", []);
            this.state.locations = res.locations || [];
            this.state.locationId = res.default_id || (this.state.locations[0] && this.state.locations[0].id) || false;
        } catch {
            this.state.locations = [];
            this.state.locationId = false;
        }
    }

    async confirmReceive() {
        if (this.state.busy || !this.state.product) return;
        const qty = Number(this.state.qty) || 0;
        if (qty <= 0) {
            this.notification.add(_t("Enter a quantity greater than zero."), { type: "warning" });
            return;
        }
        this.state.busy = true;
        try {
            const res = await this.orm.call(
                MODEL,
                "scanner_receive",
                [[this.state.product.id], qty, Number(this.state.locationId) || false, this.state.note || false]
            );
            this.state.product = res;
            const at = res.location ? ` @ ${res.location}` : "";
            this.notification.add(`${res.moved} × ${res.name}${at}`, { type: "success", title: _t("Received") });
            if (res.warning) {
                this.notification.add(res.warning, { type: "warning" });
            }
            this.pushRecent("receive", res);
            this.feedback(true);
            this.closePanel();
        } catch (err) {
            this.notification.add(this._errMsg(err), { type: "danger", title: _t("Could not receive") });
        } finally {
            this.state.busy = false;
        }
    }

    // ---- Assign barcode ----
    openAssign() {
        this.state.panel = "assign";
        this.state.assignQuery = "";
        this.state.assignResults = [];
        this.doAssignSearch();
    }

    onAssignInput() {
        if (this._assignTimer) clearTimeout(this._assignTimer);
        this._assignTimer = setTimeout(() => this.doAssignSearch(), 250);
    }

    async doAssignSearch() {
        try {
            this.state.assignResults = await this.orm.call(MODEL, "scanner_search_products", [this.state.assignQuery || ""]);
        } catch (err) {
            this.notification.add(this._errMsg(err), { type: "danger" });
        }
    }

    async assignTo(productId) {
        if (this.state.busy) return;
        this.state.busy = true;
        try {
            const res = await this.orm.call(MODEL, "scanner_assign_barcode", [[productId], this.state.lastCode]);
            this.state.notFound = false;
            this.state.panel = "";
            this.state.product = res;
            this.notification.add(`${this.state.lastCode} → ${res.name}`, { type: "success", title: _t("Barcode assigned") });
            this.feedback(true);
        } catch (err) {
            this.notification.add(this._errMsg(err), { type: "danger", title: _t("Could not assign") });
        } finally {
            this.state.busy = false;
        }
    }

    // ------------------------------------------------------------------
    // Recent + scan again
    // ------------------------------------------------------------------
    pushRecent(action, res) {
        this.state.recent.unshift({
            id: Date.now(),
            action,
            name: res.name,
            qty: res.moved,
            recipient: res.recipient || "",
            location: res.location || "",
            reference: res.reference || "",
        });
        this.state.recent = this.state.recent.slice(0, 8);
    }

    async scanAgain() {
        this.state.product = null;
        this.state.notFound = false;
        this.state.panel = "";
        this.state.lastCode = "";
        this.state.manualCode = "";
        if (this.scanner && this.state.scanning) {
            try {
                this.scanner.resume();
                return;
            } catch {
                // fall through and restart
            }
        }
        await this.startScanner();
    }

    _errMsg(err) {
        if (!err) return _t("Something went wrong.");
        if (typeof err === "string") return err;
        return (
            err.data?.message ||
            err.message?.data?.message ||
            err.message ||
            String(err)
        );
    }
}

registry.category("actions").add("camera_barcode_scanner.main", CameraBarcodeScanner);
