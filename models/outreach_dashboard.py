# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models

from .outreach_enrollment import INTENTS, POSITIVE_INTENTS


class OutreachDashboard(models.AbstractModel):
    _name = 'outreach.dashboard'
    _description = 'AI Outreach - Dashboard Data'

    @api.model
    def get_data(self, days=30, campaign_id=False):
        days = int(days or 30)
        now = fields.Datetime.now()
        since = now - timedelta(days=days)
        Message = self.env['outreach.message']
        Enrollment = self.env['outreach.enrollment']
        Campaign = self.env['outreach.campaign']
        Log = self.env['outreach.ai.log']

        base_m = [('campaign_id', '=', int(campaign_id))] if campaign_id else []
        base_e = [('campaign_id', '=', int(campaign_id))] if campaign_id else []

        sent_domain = base_m + [('direction', '=', 'out'), ('state', '=', 'sent'), ('sent_date', '>=', since)]
        sent = Message.search_count(sent_domain)
        opened = Message.search_count(sent_domain + [('open_count', '>', 0)])
        clicked = Message.search_count(sent_domain + [('click_count', '>', 0)])
        inbound_domain = base_m + [('direction', '=', 'in'), ('create_date', '>=', since)]
        replies = Message.search_count(inbound_domain)
        positive = Message.search_count(inbound_domain + [('intent', 'in', POSITIVE_INTENTS)])
        meetings = Message.search_count(inbound_domain + [('intent', '=', 'meeting_request')])
        contacted = Enrollment.search_count(base_e + [('last_sent_date', '>=', since)])
        replied_prospects = Enrollment.search_count(base_e + [('last_reply_date', '>=', since)])
        handovers = Enrollment.search_count(base_e + [('handover_date', '>=', since)])
        bounces = Enrollment.search_count(base_e + [('state', '=', 'bounced'), ('write_date', '>=', since)])
        unsubs = Enrollment.search_count(base_e + [('state', '=', 'unsubscribed'), ('write_date', '>=', since)])
        pending = Message.search_count(base_m + [('state', '=', 'pending')])
        drafts = Message.search_count(base_m + [('state', '=', 'draft'), ('direction', '=', 'out')])
        errors = Enrollment.search_count(base_e + [('state', '=', 'error')])
        active_prospects = Enrollment.search_count(
            base_e + [('state', 'in', ('active', 'pending_approval', 'replied', 'conversing'))])
        queued = Enrollment.search_count(base_e + [('state', '=', 'queued')])
        running = Campaign.search_count([('state', '=', 'running')])
        log_domain = [('create_date', '>=', since)]
        if campaign_id:
            enr_ids = Enrollment.search(base_e).ids
            log_domain += [('res_model', '=', 'outreach.enrollment'), ('res_id', 'in', enr_ids)]
        cost_rows = Log._read_group(log_domain, [], ['cost:sum', '__count', 'total_tokens:sum'])
        cost, calls, tokens = cost_rows[0] if cost_rows else (0.0, 0, 0)

        rt = Message._read_group(base_m + [('kind', '=', 'ai_reply'), ('state', '=', 'sent'),
                                           ('sent_date', '>=', since), ('response_seconds', '>', 0)],
                                 [], ['response_seconds:avg'])
        avg_response = int(rt[0][0] or 0) if rt else 0
        wa_sent = Message.search_count(sent_domain + [('channel', '=', 'whatsapp')])
        wa_read = Message.search_count(sent_domain + [('channel', '=', 'whatsapp'), ('wa_ack', 'in', ('read', 'played'))])
        wa_replies = Message.search_count(inbound_domain + [('channel', '=', 'whatsapp')])
        status_labels = dict(self.env['outreach.whatsapp.gateway']._fields['status'].selection)
        gateways = [{
            'id': gw.id, 'name': gw.name, 'status': gw.status, 'status_label': status_labels.get(gw.status),
            'number': (gw.me_id or '').split('@')[0], 'sent_today': gw.sent_today, 'limit': gw.daily_limit,
        } for gw in self.env['outreach.whatsapp.gateway'].search([('active', '=', True)])]

        def pct(a, b):
            return round(a / b * 100.0, 1) if b else 0.0

        # timeline
        labels, sent_series, reply_series, positive_series = [], [], [], []
        sent_by_day = {d: c for d, c in Message._read_group(sent_domain, ['sent_date:day'], ['__count'])}
        reply_by_day = {d: c for d, c in Message._read_group(inbound_domain, ['create_date:day'], ['__count'])}
        pos_by_day = {d: c for d, c in Message._read_group(
            inbound_domain + [('intent', 'in', POSITIVE_INTENTS)], ['create_date:day'], ['__count'])}
        today = fields.Date.context_today(self)
        span = min(days, 60)
        for offset in range(span - 1, -1, -1):
            day = today - timedelta(days=offset)
            labels.append(day.strftime('%d %b'))
            sent_series.append(self._match_day(sent_by_day, day))
            reply_series.append(self._match_day(reply_by_day, day))
            positive_series.append(self._match_day(pos_by_day, day))

        # intents
        intent_labels = dict(INTENTS)
        intents = [
            {'key': intent, 'label': intent_labels.get(intent, intent or 'Unclassified'), 'count': count}
            for intent, count in Message._read_group(inbound_domain, ['intent'], ['__count'])
        ]
        intents.sort(key=lambda r: -r['count'])

        # campaigns
        campaigns = []
        camp_domain = [('id', '=', int(campaign_id))] if campaign_id else [('state', 'in', ('running', 'paused', 'done'))]
        for camp in Campaign.search(camp_domain, limit=12):
            campaigns.append({
                'id': camp.id, 'name': camp.name, 'state': camp.state,
                'state_label': dict(camp._fields['state'].selection).get(camp.state),
                'enrolled': camp.enrolled_count, 'sent': camp.sent_count,
                'reply_rate': round(camp.reply_rate, 1), 'positive': camp.positive_count,
                'handover': camp.handover_count, 'pending': camp.pending_count,
                'sent_today': camp.sent_today, 'limit': camp.effective_daily_limit,
            })

        # industries
        industries = []
        for industry, count in Enrollment._read_group(
                base_e + [('state', '!=', 'queued'), ('industry_id', '!=', False)], ['industry_id'], ['__count']):
            replied_count = Enrollment.search_count(
                base_e + [('industry_id', '=', industry.id), ('reply_count', '>', 0)])
            industries.append({'name': industry.name, 'contacted': count, 'replied': replied_count,
                               'rate': pct(replied_count, count)})
        industries.sort(key=lambda r: -r['rate'])

        # recent replies
        recent = []
        for msg in Message.search(base_m + [('direction', '=', 'in')], limit=8):
            recent.append({
                'channel': msg.channel,
                'id': msg.id, 'enrollment_id': msg.enrollment_id.id, 'contact': msg.contact,
                'campaign': msg.campaign_id.name,
                'intent': intent_labels.get(msg.intent) or (
                    'Processing...' if (not msg.processed or msg.enrollment_id.reply_pending)
                    else 'With salesperson' if msg.enrollment_id.state == 'handover' else 'Logged'),
                'intent_key': msg.intent or ('pending' if not msg.processed else 'other'), 'summary': msg.ai_summary or (msg.body_text or '')[:140],
                'date': fields.Datetime.to_string(msg.create_date),
            })

        funnel = [
            {'label': 'Contacted', 'value': contacted},
            {'label': 'Opened', 'value': Enrollment.search_count(
                base_e + [('last_sent_date', '>=', since), ('message_ids_outreach.open_count', '>', 0)])},
            {'label': 'Replied', 'value': replied_prospects},
            {'label': 'Positive', 'value': Enrollment.search_count(
                base_e + [('is_positive', '=', True), ('last_reply_date', '>=', since)])},
            {'label': 'Handed over', 'value': handovers},
        ]

        return {
            'days': days,
            'kpis': {
                'running': running, 'active_prospects': active_prospects, 'queued': queued,
                'sent': sent, 'open_rate': pct(opened, sent), 'click_rate': pct(clicked, sent),
                'replies': replies, 'reply_rate': pct(replied_prospects, contacted),
                'positive': positive, 'positive_rate': pct(positive, replies), 'meetings': meetings,
                'handovers': handovers, 'pending': pending, 'drafts': drafts, 'errors': errors,
                'bounces': bounces, 'bounce_rate': pct(bounces, contacted), 'unsubs': unsubs,
                'cost': round(cost or 0.0, 4), 'calls': calls or 0, 'tokens': tokens or 0,
                'cost_per_reply': round((cost or 0) / replies, 4) if replies else 0,
                'wa_sent': wa_sent, 'wa_read_rate': pct(wa_read, wa_sent), 'wa_replies': wa_replies,
                'email_sent': sent - wa_sent,
                'avg_response': avg_response,
            },
            'gateways': gateways,
            'timeline': {'labels': labels, 'sent': sent_series, 'replies': reply_series,
                         'positive': positive_series},
            'intents': intents,
            'campaigns': campaigns,
            'industries': industries[:8],
            'recent': recent,
            'funnel': funnel,
            'campaign_options': [{'id': c.id, 'name': c.name} for c in Campaign.search([])],
        }

    @staticmethod
    def _match_day(data, day):
        for key, value in data.items():
            key_date = key.date() if hasattr(key, 'date') else key
            if key_date == day:
                return value
        return 0
