/** @odoo-module **/
import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const INTENT_COLORS = {
    interested: "#16a34a",
    meeting_request: "#15803d",
    pricing_request: "#0d9488",
    referral: "#0891b2",
    question: "#2563eb",
    objection: "#d97706",
    not_now: "#a16207",
    not_interested: "#dc2626",
    unsubscribe: "#991b1b",
    out_of_office: "#64748b",
    wrong_person: "#7c3aed",
    bounce: "#475569",
    other: "#94a3b8",
};

export class OutreachDashboard extends Component {
    static template = "baramej_ai_outreach.OutreachDashboard";
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ days: 30, campaignId: false, data: null, loading: true });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        this.state.data = await this.orm.call("outreach.dashboard", "get_data", [], {
            days: this.state.days,
            campaign_id: this.state.campaignId || false,
        });
        this.state.loading = false;
    }

    async onPeriod(ev) {
        this.state.days = parseInt(ev.target.value);
        await this.load();
    }

    async onCampaign(ev) {
        this.state.campaignId = parseInt(ev.target.value) || false;
        await this.load();
    }

    get disconnectedGateways() {
        return (this.state.data.gateways || []).filter((g) => g.status !== "WORKING");
    }

    openGateway(id) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "outreach.whatsapp.gateway",
            res_id: id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    openWhatsapp() {
        this.openAction("outreach.message", [["channel", "=", "whatsapp"], ...this.campaignDomain()], "WhatsApp Messages");
    }

    get kpis() {
        return this.state.data.kpis;
    }

    get chart() {
        const t = this.state.data.timeline;
        const width = 720;
        const height = 200;
        const padL = 30;
        const padB = 22;
        const n = t.labels.length || 1;
        const max = Math.max(1, ...t.sent, ...t.replies);
        const slot = (width - padL) / n;
        const barW = Math.max(2, slot * 0.55);
        const scale = (v) => ((height - padB - 10) * v) / max;
        const bars = t.sent.map((v, i) => ({
            x: padL + i * slot + (slot - barW) / 2,
            y: height - padB - scale(v),
            h: scale(v),
            w: barW,
            label: `${t.labels[i]}: ${v} sent, ${t.replies[i]} replies`,
        }));
        const linePoints = t.replies
            .map((v, i) => `${padL + i * slot + slot / 2},${height - padB - scale(v)}`)
            .join(" ");
        const posPoints = t.positive
            .map((v, i) => `${padL + i * slot + slot / 2},${height - padB - scale(v)}`)
            .join(" ");
        const step = Math.ceil(n / 8);
        const ticks = t.labels
            .map((l, i) => ({ label: l, x: padL + i * slot + slot / 2, show: i % step === 0 }))
            .filter((tk) => tk.show);
        const grid = [0, 0.5, 1].map((r) => ({
            y: height - padB - (height - padB - 10) * r,
            value: Math.round(max * r),
        }));
        return { width, height, bars, linePoints, posPoints, ticks, grid, padL, padB };
    }

    get intentRows() {
        const rows = this.state.data.intents;
        const total = rows.reduce((s, r) => s + r.count, 0) || 1;
        return rows.map((r) => ({
            ...r,
            pct: Math.round((r.count / total) * 100),
            color: INTENT_COLORS[r.key] || "#94a3b8",
        }));
    }

    get funnelRows() {
        const rows = this.state.data.funnel;
        const max = Math.max(1, ...rows.map((r) => r.value));
        return rows.map((r, i) => ({
            ...r,
            pct: Math.max(2, Math.round((r.value / max) * 100)),
            conv: i === 0 || !rows[0].value ? null : Math.round((r.value / rows[0].value) * 100),
        }));
    }

    formatDuration(seconds) {
        if (!seconds) {
            return "-";
        }
        return seconds < 90 ? `${seconds}s` : `${Math.round(seconds / 60)} min`;
    }

    formatCost(value) {
        return (value || 0).toFixed(value && value < 1 ? 4 : 2);
    }

    intentColor(key) {
        return INTENT_COLORS[key] || "#94a3b8";
    }

    openAction(model, domain, name, views = [[false, "list"], [false, "form"]]) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name,
            res_model: model,
            domain,
            views,
            target: "current",
        });
    }

    campaignDomain(field = "campaign_id") {
        return this.state.campaignId ? [[field, "=", this.state.campaignId]] : [];
    }

    openPending() {
        this.openAction("outreach.message", [["state", "=", "pending"], ...this.campaignDomain()], "Approval Queue");
    }
    openDrafts() {
        this.openAction(
            "outreach.message",
            [["state", "=", "draft"], ["direction", "=", "out"], ...this.campaignDomain()],
            "Suggested Replies"
        );
    }
    openHandover() {
        this.openAction("outreach.enrollment", [["state", "=", "handover"], ...this.campaignDomain()], "Hot Leads");
    }
    openErrors() {
        this.openAction("outreach.enrollment", [["state", "=", "error"], ...this.campaignDomain()], "Prospects in Error");
    }
    openReplies() {
        this.openAction("outreach.message", [["direction", "=", "in"], ...this.campaignDomain()], "Replies Inbox");
    }
    openSent() {
        this.openAction(
            "outreach.message",
            [["direction", "=", "out"], ["state", "=", "sent"], ...this.campaignDomain()],
            "Sent Emails"
        );
    }
    openActive() {
        this.openAction(
            "outreach.enrollment",
            [["state", "in", ["active", "pending_approval", "replied", "conversing"]], ...this.campaignDomain()],
            "Prospects in Progress"
        );
    }
    openCampaign(id) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "outreach.campaign",
            res_id: id,
            views: [[false, "form"]],
            target: "current",
        });
    }
    openMessage(id) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "outreach.message",
            res_id: id,
            views: [[false, "form"]],
            target: "current",
        });
    }
    openLogs() {
        this.openAction("outreach.ai.log", [], "AI Usage", [[false, "graph"], [false, "list"], [false, "form"]]);
    }
    newCampaign() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "outreach.campaign",
            views: [[false, "form"]],
            target: "current",
        });
    }
}

registry.category("actions").add("baramej_outreach_dashboard", OutreachDashboard);
