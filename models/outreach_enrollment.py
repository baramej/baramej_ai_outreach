# -*- coding: utf-8 -*-
import json
import logging
import random
import time
import uuid
from datetime import timedelta

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext

from .outreach_tools import is_arabic, render_placeholders

_logger = logging.getLogger(__name__)

ACTIVE_STATES = ('active', 'pending_approval', 'replied', 'conversing')
STOP_WORDS = {'stop', 'unsubscribe', 'remove me', 'opt out', 'optout', 'الغاء', 'إلغاء', 'توقف', 'ايقاف', 'إيقاف'}

WHATSAPP_STYLE = (
    'CHANNEL: WhatsApp. Write like a real person texting a business contact - NOT an email and NOT an ad. '
    'The WhatsApp rules below take priority over the email framework (use the framework only for the angle). '
    'No subject, no "Dear", no "I hope this finds you well", no bullet lists, no links unless provided, '
    'no signature or sign-off line (you introduce yourself in the text instead), at most one emoji and only if natural.'
)
WHATSAPP_FIRST = (
    'FIRST WhatsApp message to this person. Structure: 1) a greeting that matches their local time of day plus their '
    'first name (e.g. "Good afternoon Suaz,"), 2) one line saying who you are (first name, Baramej, what we do in a '
    'few words), 3) one or two lines on why you are reaching out, tied to their business, 4) ONE light, easy question '
    'about their current situation. Do NOT ask for a meeting or demo in this first message. 30-50 words, '
    '2-3 very short paragraphs, warm and natural - like a real person, not a brochure.'
)
WHATSAPP_FOLLOWUP = (
    'We already messaged them on WhatsApp. Write a short, casual follow-up (15-40 words) that naturally refers to the '
    'earlier message, adds one small new reason to reply, and ends with an easy question. No re-introduction, '
    'no greeting formula unless a few days passed (then a time-of-day greeting is fine).'
)
CONVERSATION_RULES = (
    'CONVERSATION RULES: answer exactly what they asked, clearly and completely, like a helpful human expert. '
    'Do NOT end every message with a meeting/demo request: only suggest a call or demo when (a) they show buying '
    'interest, (b) they ask something that is genuinely easier to show live, or (c) none of OUR last 2 messages '
    'already suggested one. Otherwise end naturally, optionally with one short relevant question. '
    'Never repeat the same call-to-action wording twice in the conversation. '
    'MEETINGS: if they propose or ask for a meeting, thank them, restate the day/time they proposed (if any) and say '
    'you will confirm with the team and get back to them shortly with the confirmation - do NOT confirm the slot '
    'yourself. If they want a meeting but gave no time: share the booking link if one is provided, otherwise ask '
    'which day and time suit them. PRICING / PROPOSAL: acknowledge and say the team will prepare tailored options and '
    'get back to them. UNKNOWN ANSWERS: say you will check with the specialist team and come back to them '
    '(set needs_human=true). Never leave a direct request unanswered. '
    'VOICE NOTES: a message starting with "[Voice note]" is an automatic transcription of a voice message - answer '
    'it like a normal text message (the prospect cannot see the transcript), ignoring small transcription errors.'
)
SALES_PLAYBOOK = (
    'SALES PLAYBOOK - your goal is to earn a short demo/meeting, while being genuinely helpful. '
    'If they push back ("we already use X", "all works fine", "not interested", "no budget") do NOT give up and do '
    'NOT agree that there is no reason to change. Persuasion attempts used so far: {used} of {max}. While attempts '
    'remain, reply with a NEW angle each time: (1) curiosity - a specific gap teams often hit with their current setup '
    '(PDC follow-up, owner/portfolio reporting, renewals, maintenance history, custom reports, mobile access, cost of '
    'changes) plus ONE Baramej differentiator from the knowledge base (open source, you own the source code, fully '
    'customisable, no lock-in, local Omani team, one integrated platform); (2) low-risk offer - a quick 15-minute '
    'comparison/demo "no obligation, just to see the difference"; (3) last try - leave a concrete, easy door open. '
    'When no attempts remain, close warmly in one line and leave the door open. '
    'COMPETITORS: never criticise another product or invent facts about it. Contrast on general points only '
    '(proprietary licence vs open source, who owns the code, how fast/cheap changes are, vendor lock-in, local '
    'support) and ask what they would improve. If they show ANY interest ("might have a look", "send details", '
    '"how does it work") move straight to booking: ask which day/time suits them for a 15-20 minute demo '
    '(or share the booking link if provided).'
)
STYLE_RULES = (
    'STYLE: sound like a friendly, confident salesperson texting - short sentences, plain words, no corporate filler. '
    'Never start with "Noted", "Thanks for the straight answer", "Great question", "I understand". Never write '
    '"I will leave it there", "Message me if that ever changes", "Of X and Y, which...". Do not repeat back what they '
    'just said. Do not end every message with a question; when you ask one, make it natural and useful.\n'
    'EXAMPLES (style only, adapt to the facts):\n'
    'Prospect: "i am using focus software" -> GOOD: "Focus is a solid ERP. Where owners usually feel it is PDC '
    'follow-up and getting changes done quickly - with our Odoo system you own the source code, so we tailor it to '
    'how you work. How are you tracking cheques today?"\n'
    'Prospect: "all works fine" -> GOOD: "Good to hear. One thing owners tell us they love after switching: no licence '
    'lock-in and changes done in days, not months. Worth a quick 15-min look just to compare?"\n'
    'Prospect: "i might like to have a look" -> GOOD: "Great! A 15-20 min demo is enough to see it. Which day and time '
    'suit you this week?"'
)

INTENTS = [
    ('interested', 'Interested'),
    ('meeting_request', 'Meeting / Demo Request'),
    ('pricing_request', 'Pricing / Proposal Request'),
    ('question', 'Question'),
    ('objection', 'Objection'),
    ('not_now', 'Not Now / Later'),
    ('not_interested', 'Not Interested'),
    ('unsubscribe', 'Unsubscribe Request'),
    ('out_of_office', 'Out of Office / Auto-reply'),
    ('wrong_person', 'Wrong Person'),
    ('referral', 'Referral to Colleague'),
    ('bounce', 'Delivery Failure'),
    ('other', 'Other'),
]
POSITIVE_INTENTS = ('interested', 'meeting_request', 'pricing_request', 'referral')

SCORE_RULES = {
    'sent': 1, 'open': 5, 'click': 10, 'reply': 15,
    'interested': 35, 'meeting_request': 50, 'pricing_request': 45, 'referral': 20,
    'question': 15, 'objection': 5, 'not_now': 0, 'not_interested': -30, 'unsubscribe': -50,
}

REPLY_SCHEMA = """{
  "intent": "one of: interested, meeting_request, pricing_request, question, objection, not_now,
             not_interested, unsubscribe, out_of_office, wrong_person, referral, bounce, other.
             objection = pushback such as 'we already have a system', 'all works fine', 'too expensive'.
             not_interested = a clear 'no thanks' WITHOUT asking us to stop contacting them.
             unsubscribe = ONLY when they explicitly ask us to stop messaging / remove them / not contact again.",
  "do_not_contact": true only if they explicitly asked not to be contacted again, else false,
  "sentiment": "positive | neutral | negative",
  "confidence": 0.0-1.0 (how sure you are about the intent AND that your reply is fully grounded),
  "summary": "one sentence summary of what the prospect said / wants",
  "needs_human": true/false,
  "handover_reason": "why a human should take over (empty if not)",
  "follow_up_in_days": integer (for not_now / out_of_office: when to come back, else 0),
  "referral_name": "name of the referred colleague if any",
  "referral_email": "email of the referred colleague if any",
  "reply_subject": "subject of your answer (usually 'Re: ' + their subject)",
  "reply_body": "your answer as plain text with blank lines between paragraphs, no signature",
  "suggested_next_step": "short internal note for the sales team"
}"""


class OutreachEnrollment(models.Model):
    _name = 'outreach.enrollment'
    _description = 'AI Outreach - Prospect Journey'
    _inherit = ['mail.thread']
    _order = 'write_date desc, id desc'
    _rec_name = 'display_name'

    campaign_id = fields.Many2one('outreach.campaign', required=True, ondelete='cascade', index=True,
                                  tracking=True)
    lead_id = fields.Many2one('crm.lead', string='Lead', required=True, ondelete='cascade', index=True)
    partner_id = fields.Many2one(related='lead_id.partner_id', store=True)
    user_id = fields.Many2one(related='lead_id.user_id', string='Lead Owner', store=True)
    email = fields.Char(index=True)
    wa_number = fields.Char(string='WhatsApp Number', index=True,
                            help='International digits without "+", e.g. 96891234567.')
    wa_chat_id = fields.Char(string='WhatsApp Chat ID', index=True, readonly=True)
    wa_lid = fields.Char(string='WhatsApp LID', index=True, readonly=True)
    wa_status = fields.Selection([
        ('unknown', 'Not checked'),
        ('valid', 'On WhatsApp'),
        ('invalid', 'Not on WhatsApp'),
        ('none', 'No number'),
    ], string='WhatsApp', default='none', readonly=True)
    contact_name = fields.Char(compute='_compute_contact', store=True)
    company_name = fields.Char(compute='_compute_contact', store=True)
    function = fields.Char(related='lead_id.function', string='Job Title')
    industry_id = fields.Many2one(related='lead_id.outreach_industry_id', store=True, string='Industry')
    country_id = fields.Many2one(related='lead_id.country_id', store=True)

    state = fields.Selection([
        ('queued', 'Queued'),
        ('active', 'In Sequence'),
        ('pending_approval', 'Awaiting Approval'),
        ('replied', 'Replied - AI Processing'),
        ('conversing', 'In AI Conversation'),
        ('handover', 'Handed Over'),
        ('completed', 'Sequence Completed'),
        ('not_interested', 'Not Interested'),
        ('unsubscribed', 'Unsubscribed'),
        ('bounced', 'Bounced'),
        ('stopped', 'Stopped'),
        ('error', 'Error'),
    ], default='queued', required=True, index=True, tracking=True)
    step_id = fields.Many2one('outreach.campaign.step', string='Next Step', ondelete='set null')
    steps_done = fields.Integer(default=0)
    next_action_date = fields.Datetime(index=True)
    last_sent_date = fields.Datetime(readonly=True)
    last_reply_date = fields.Datetime(readonly=True)
    reply_pending = fields.Boolean(index=True, help='An inbound reply is waiting for AI processing.')
    reply_count = fields.Integer(readonly=True)
    ai_reply_count = fields.Integer(string='AI Replies Sent', readonly=True)
    conv_followups = fields.Integer(string='Conversation Follow-ups', readonly=True)
    human_active = fields.Boolean(string='Salesperson Took Over', tracking=True,
                                  help='Set when a salesperson replies to the prospect themselves (e.g. from the '
                                       'WhatsApp phone). The AI then stays silent for this prospect.')
    persuasion_count = fields.Integer(string='Persuasion Attempts', readonly=True,
                                      help='How many times the AI has handled push-back / "not interested".')
    last_intent = fields.Selection(INTENTS, readonly=True, tracking=True)
    last_sentiment = fields.Selection([('positive', 'Positive'), ('neutral', 'Neutral'), ('negative', 'Negative')],
                                      readonly=True)
    last_summary = fields.Text(string='Latest Reply Summary', readonly=True)
    is_positive = fields.Boolean(readonly=True, index=True)
    score = fields.Integer(string='Engagement Score', readonly=True, aggregator='avg')
    handover_date = fields.Datetime(readonly=True)
    handover_reason = fields.Text(readonly=True)
    error_message = fields.Text(readonly=True)
    error_count = fields.Integer(readonly=True)
    token = fields.Char(default=lambda self: uuid.uuid4().hex, required=True, copy=False, index=True, readonly=True)
    message_ids_outreach = fields.One2many('outreach.message', 'enrollment_id', string='Conversation')
    message_count = fields.Integer(compute='_compute_message_count')
    color = fields.Integer(compute='_compute_color')

    _campaign_lead_uniq = models.Constraint('UNIQUE(campaign_id, lead_id)',
                                            'This lead is already enrolled in this campaign.')

    @api.depends('lead_id.contact_name', 'lead_id.partner_name', 'lead_id.partner_id', 'lead_id.name')
    def _compute_contact(self):
        for enr in self:
            lead = enr.lead_id
            enr.contact_name = lead.contact_name or lead.partner_id.name or lead.name
            enr.company_name = lead.partner_name or lead.partner_id.commercial_company_name or ''

    @api.depends('contact_name', 'company_name', 'campaign_id')
    def _compute_display_name(self):
        for enr in self:
            who = enr.contact_name or enr.email or ('+%s' % enr.wa_number if enr.wa_number else '')
            enr.display_name = '%s%s' % (who, (' (%s)' % enr.company_name) if enr.company_name else '')

    def _compute_message_count(self):
        data = dict(self.env['outreach.message']._read_group(
            [('enrollment_id', 'in', self.ids)], ['enrollment_id'], ['__count']))
        for enr in self:
            enr.message_count = data.get(enr, 0)

    def _compute_color(self):
        colors = {'handover': 10, 'replied': 4, 'conversing': 4, 'error': 1, 'bounced': 1,
                  'unsubscribed': 2, 'not_interested': 2, 'completed': 7}
        for enr in self:
            enr.color = colors.get(enr.state, 0)

    # ------------------------------------------------------------------
    # Utilities
    # ------------------------------------------------------------------
    @api.model
    def _service(self):
        return self.env['outreach.ai.service']

    @api.model
    def _cron_commit(self, processed=1):
        if self.env.context.get('ir_cron_progress_id'):
            self.env['ir.cron']._commit_progress(processed)

    @api.model
    def _global_remaining_quota(self):
        limit = self._service()._param_int('global_daily_limit', 300)
        if not limit:
            return 10 ** 6
        today_start = fields.Datetime.to_datetime(fields.Date.context_today(self))
        sent = self.env['outreach.message'].search_count([
            ('direction', '=', 'out'), ('state', '=', 'sent'),
            ('kind', 'in', ('outreach', 'followup')), ('sent_date', '>=', today_start)])
        return max(limit - sent, 0)

    def _safe_run(self, method_name, *args):
        """Run an engine step inside a savepoint so one failure never blocks the batch."""
        self.ensure_one()
        try:
            with self.env.cr.savepoint():
                getattr(self, method_name)(*args)
            return True
        except Exception as exc:  # noqa: BLE001
            _logger.warning('AI Outreach: %s failed for enrollment %s: %s', method_name, self.id, exc)
            message = getattr(exc, 'args', [str(exc)])[0] if getattr(exc, 'args', None) else str(exc)
            vals = {'error_message': str(message)[:2000], 'error_count': self.error_count + 1}
            if self.error_count + 1 >= 3:
                vals['state'] = 'error'
            else:
                vals['next_action_date'] = fields.Datetime.now() + timedelta(hours=1)
            self.write(vals)
            return False

    def _add_score(self, key):
        delta = SCORE_RULES.get(key, 0)
        if not delta:
            return
        for enr in self:
            enr.score = max(enr.score + delta, -100)
            enr.lead_id.sudo()._outreach_update_score(enr.score)

    def _activate(self):
        now = fields.Datetime.now()
        for enr in self:
            campaign = enr.campaign_id
            first_step = campaign.step_ids.sorted(lambda s: (s.sequence, s.id))[:1]
            start = max(campaign.date_start or now, now)
            enr.write({
                'state': 'active',
                'step_id': first_step.id,
                'next_action_date': start + timedelta(days=first_step.delay_days or 0)
                if first_step else start,
                # small random jitter so emails don't leave in a burst
            })

    def _is_contact_suppressed(self):
        self.ensure_one()
        Suppression = self.env['outreach.suppression']
        if self.lead_id.is_blacklisted:
            return True
        if self.email and Suppression._is_suppressed(self.email):
            return True
        if self.wa_number and Suppression._is_phone_suppressed(self.wa_number):
            return True
        return not self.email and not self.wa_number

    def _sync_wa_number(self):
        """Fill the WhatsApp number from the lead's phone (e.g. enrolled before WhatsApp steps existed,
        or the phone was added/changed on the lead later)."""
        for enr in self:
            number = self.env['outreach.whatsapp.gateway']._normalize_phone(enr.lead_id.phone, enr.lead_id.country_id)
            if number and number != enr.wa_number and enr.wa_status in ('none', 'unknown', False) \
                    or (number and not enr.wa_number):
                enr.write({'wa_number': number, 'wa_status': 'unknown', 'wa_chat_id': False, 'wa_lid': False})

    def _whatsapp_possible(self):
        self.ensure_one()
        if not self.wa_number:
            self._sync_wa_number()
        return bool(self.campaign_id.whatsapp_gateway_id and self.wa_number and self.wa_status != 'invalid')

    def _next_channel(self, step=None):
        """Channel the given (or next) step will actually use, or False to skip it."""
        self.ensure_one()
        step = step or self.step_id
        if not step:
            return False
        if step.channel == 'whatsapp':
            if self._whatsapp_possible():
                return 'whatsapp'
            return 'email' if (self.campaign_id.wa_fallback == 'email' and self.email) else False
        return 'email' if self.email else False

    def _ensure_wa_chat(self):
        """Make sure we know the WhatsApp chat id. Returns True if reachable."""
        self.ensure_one()
        from .outreach_whatsapp_gateway import WhatsAppNotAvailable
        if self.wa_status == 'valid' and self.wa_chat_id:
            return True
        gateway = self.campaign_id.whatsapp_gateway_id
        if not gateway or not self.wa_number:
            self.wa_status = 'none'
            return False
        try:
            chat = gateway._resolve_chat(self.wa_number)
        except WhatsAppNotAvailable:
            self.write({'wa_status': 'invalid'})
            return False
        vals = {'wa_status': 'valid', 'wa_chat_id': chat['chat_id'], 'wa_lid': chat['lid']}
        if chat.get('pn_digits'):
            vals['wa_number'] = chat['pn_digits']
        self.write(vals)
        return True

    def _skip_step(self, step):
        self.ensure_one()
        next_step = step._next_step()
        self.write({'step_id': next_step.id,
                    'state': 'active' if next_step else 'completed',
                    'next_action_date': fields.Datetime.now() if next_step else False})

    def _advance(self, sent_step):
        """Move to the next step after sending `sent_step`."""
        self.ensure_one()
        next_step = sent_step._next_step()
        now = fields.Datetime.now()
        vals = {'steps_done': self.steps_done + 1, 'last_sent_date': now, 'error_message': False,
                'error_count': 0}
        if next_step:
            jitter = timedelta(minutes=random.randint(0, 90))
            when = self.campaign_id._next_send_slot(now + timedelta(days=max(next_step.delay_days, 0)) + jitter)
            vals.update({'step_id': next_step.id, 'next_action_date': when, 'state': 'active'})
        else:
            vals.update({'step_id': False, 'next_action_date': False, 'state': 'completed'})
        self.write(vals)

    # ------------------------------------------------------------------
    # Context building (prompt engineering)
    # ------------------------------------------------------------------
    def _time_context(self):
        """Local time of the prospect (campaign timezone) so the AI can greet naturally."""
        self.ensure_one()
        local = self.campaign_id._local_now()
        hour = local.hour
        part = 'morning' if 5 <= hour < 12 else 'afternoon' if 12 <= hour < 17 else 'evening'
        return 'Prospect local time now: %s %s (%s).' % (local.strftime('%A'), local.strftime('%H:%M'), part)

    def _lead_context(self):
        self.ensure_one()
        lead = self.lead_id
        parts = [
            'Contact name: %s' % (lead.contact_name or lead.partner_id.name or 'Unknown'),
            'First name: %s' % self._first_name(),
            'Job title: %s' % (lead.function or 'Unknown'),
            'Company: %s' % (self.company_name or 'Unknown'),
            'Website: %s' % (lead.website or 'Unknown'),
            'Location: %s' % ', '.join(filter(None, [lead.city, lead.state_id.name, lead.country_id.name]))
            or 'Location: Unknown',
        ]
        if lead.outreach_industry_id:
            parts.append(lead.outreach_industry_id._prompt_block())
        if lead.outreach_research:
            parts.append('AI research notes about this company:\n%s' % lead.outreach_research)
        if lead.outreach_pain_points:
            parts.append('Likely pain points:\n%s' % lead.outreach_pain_points)
        if lead.outreach_hooks:
            parts.append('Personalisation hooks:\n%s' % lead.outreach_hooks)
        if lead.description:
            parts.append('Internal notes from our team: %s' % html2plaintext(lead.description)[:1500])
        if lead.tag_ids:
            parts.append('CRM tags: %s' % ', '.join(lead.tag_ids.mapped('name')))
        return '\n'.join(parts)

    def _first_name(self):
        self.ensure_one()
        name = (self.lead_id.contact_name or self.lead_id.partner_id.name or '').strip()
        return name.split()[0] if name else ''

    def _language_instruction(self):
        self.ensure_one()
        campaign = self.campaign_id
        if campaign.language == 'ar':
            return 'Write in professional Modern Standard Arabic.'
        if campaign.language == 'auto':
            return ('Write in English unless the prospect is clearly an Arabic speaker with an Arabic name/company '
                    'and Arabic would feel more natural - then write in Modern Standard Arabic.')
        return 'Write in clear, natural business English (British/Gulf business conventions).'

    def _system_prompt(self, products=None):
        self.ensure_one()
        campaign = self.campaign_id
        company = campaign.user_id.company_id or self.env.company
        products = products if products is not None else campaign.product_ids
        knowledge = self.env['outreach.knowledge']._build_context(products)
        persona = self._service()._param('ai_persona', '') or ''
        sender = campaign.sender_name or campaign.user_id.name
        guardrails = """
NON-NEGOTIABLE RULES
- You are %(sender)s, writing on behalf of %(company)s. Write as a human, first person, never mention AI.
- Only state facts that appear in the KNOWLEDGE BASE or SOLUTIONS below. Never invent clients, numbers,
  certifications, prices, discounts, timelines or guarantees. If unsure, offer a short call instead.
- Never quote prices. Pricing, proposals and contracts are always handled by the sales team.
- Be genuinely relevant: connect ONE concrete problem of the prospect to ONE solution. No feature dumps.
- No spam words (free, guarantee, act now, limited offer...), no exclamation marks, no emojis, no ALL CAPS,
  no fake familiarity ("hope you're doing well" style fillers), no "I came across your profile".
- Plain text only: short paragraphs separated by a blank line. No markdown, no bullet symbols, no HTML,
  no signature (it is added automatically), no placeholders like [Name].
- At most one link, and only if it is provided in this prompt.
- Respect the prospect: if they decline, accept gracefully.
""" % {'sender': sender, 'company': company.name}
        return '\n'.join(filter(None, [
            'You are a senior B2B business development executive at %s.' % company.name,
            persona,
            guardrails,
            '=== CAMPAIGN ===\nObjective: %s\nBrief: %s\nTone: %s\n%s\n%s' % (
                dict(campaign._fields['objective'].selection).get(campaign.objective),
                campaign.description or '-',
                dict(campaign._fields['tone'].selection).get(campaign.tone),
                ('Booking link (share only when the prospect agrees to meet): %s' % campaign.cta_url)
                if campaign.cta_url else 'No booking link: propose 2 time options or ask for availability.',
                campaign.custom_instructions or '',
            ),
            '=== SOLUTIONS YOU CAN OFFER ===\n%s' % (products._prompt_block() or '-'),
            '=== KNOWLEDGE BASE ===\n%s' % (knowledge or '-'),
        ]))

    def _thread_transcript(self, limit=10):
        self.ensure_one()
        messages = self.message_ids_outreach.filtered(
            lambda m: m.state in ('sent', 'received')).sorted('create_date')[-limit:]
        lines = []
        for msg in messages:
            who = 'PROSPECT' if msg.direction == 'in' else 'US'
            date = fields.Datetime.to_string(msg.sent_date or msg.create_date)
            if msg.channel == 'whatsapp':
                lines.append('--- %s via WhatsApp (%s) ---\n%s' % (who, date, (msg.body_text or '')[:3000]))
            else:
                lines.append('--- %s via email (%s) ---\nSubject: %s\n%s' % (
                    who, date, msg.subject or '', (msg.body_text or '')[:3000]))
        return '\n\n'.join(lines) or '(no previous messages)'

    # ------------------------------------------------------------------
    # Outreach generation
    # ------------------------------------------------------------------
    def _static_values(self, product):
        self.ensure_one()
        campaign = self.campaign_id
        return {
            'first_name': self._first_name() or _('there'),
            'company': self.company_name or _('your company'),
            'product': product.name if product else '',
            'industry': self.lead_id.outreach_industry_id.name or '',
            'sender_name': campaign.sender_name or campaign.user_id.name,
            'city': self.lead_id.city or '',
        }

    def _pick_products(self, step):
        self.ensure_one()
        if step.product_id:
            return step.product_id
        campaign_products = self.campaign_id.product_ids
        recommended = self.lead_id.outreach_product_ids & campaign_products
        if recommended:
            return recommended
        industry = self.lead_id.outreach_industry_id
        if industry:
            matching = campaign_products.filtered(lambda p: industry in p.industry_ids)
            if matching:
                return matching
        return campaign_products

    def _generate_outreach(self, step, purpose='outreach', channel=None):
        """Return a dict(subject, body, variant, product, ai_vals) for `step` without saving anything."""
        self.ensure_one()
        channel = channel or self._next_channel(step) or 'email'
        template = step.template_id
        products = self._pick_products(step)
        previous = self.message_ids_outreach.filtered(lambda m: m.direction == 'out' and m.state == 'sent') \
            .sorted('create_date')
        email_previous = previous.filtered(lambda m: m.channel == 'email')
        last_out = email_previous[-1:] if email_previous else self.env['outreach.message']
        if channel == 'whatsapp':
            last_out = self.env['outreach.message']
        if not template.use_ai:
            values = self._static_values(products[:1])
            return {
                'subject': render_placeholders(template.static_subject, values),
                'body': render_placeholders(template.static_body, values),
                'variant': False, 'product': products[:1], 'ai_vals': {},
            }
        campaign = self.campaign_id
        subject_rule = ''
        if channel == 'whatsapp':
            first_wa = not previous.filtered(lambda m: m.channel == 'whatsapp')
            subject_rule = '\n'.join([WHATSAPP_STYLE, WHATSAPP_FIRST if first_wa else WHATSAPP_FOLLOWUP,
                                      self._time_context()])
        elif step.thread_mode == 'reply' and last_out:
            subject_rule = ('This email is sent as a reply in the same thread as our previous email '
                            '(subject "%s"). Set "subject" to exactly that previous subject - it will be '
                            'prefixed with "Re:". Write the body as a natural follow-up that does not repeat '
                            'the previous email.' % last_out.subject_base)
        ab = campaign.ab_test and channel == 'email' and not (step.thread_mode == 'reply' and last_out)
        schema = {
            'subject': 'subject line (internal label only for WhatsApp)' if channel == 'whatsapp' else 'subject line',
            'body': 'plain text message body' if channel == 'whatsapp'
            else 'plain text email body, paragraphs separated by blank lines, no signature',
            'product_focus': 'name of the solution you focused on',
            'personalization': 'one sentence explaining what you personalised (internal)',
        }
        if ab:
            schema['subject_b'] = 'a second, clearly different subject line for A/B testing'
        step_label = dict(step._fields['step_type'].selection).get(step.step_type)
        user_prompt = '\n\n'.join(filter(None, [
            '=== PROSPECT ===\n%s' % self._lead_context(),
            '=== THIS EMAIL ===\nSequence step %s of %s (%s).\n%s' % (
                self.steps_done + 1, len(campaign.step_ids), step_label, template._prompt_block()),
            step.instructions and ('Step instructions: %s' % step.instructions),
            subject_rule,
            previous and ('=== MESSAGES ALREADY SENT TO THIS PROSPECT (do not repeat them) ===\n%s'
                          % self._thread_transcript()),
            self._language_instruction(),
            'Return ONLY a JSON object with these keys:\n%s' % json.dumps(schema, indent=2),
        ]))
        messages = [
            {'role': 'system', 'content': self._system_prompt(products)},
            {'role': 'user', 'content': user_prompt},
        ]
        _content, data, log = self._service()._chat(messages, purpose=purpose, record=self)
        subject = (data.get('subject') or '').strip()
        variant = False
        if ab and data.get('subject_b'):
            variant = random.choice(['A', 'B'])
            if variant == 'B':
                subject = data['subject_b'].strip()
        if step.thread_mode == 'reply' and last_out:
            subject = last_out.subject_base
        if channel == 'whatsapp':
            subject = subject or step.name
        body = (data.get('body') or '').strip()
        if not subject or not body:
            raise UserError(_('The AI answer is missing a subject or body.'))
        product = products.filtered(lambda p: p.name.lower() == (data.get('product_focus') or '').lower())[:1]
        return {
            'subject': subject, 'body': body, 'variant': variant,
            'product': product or products[:1],
            'ai_vals': {
                'ai_generated': True, 'ai_model': log.model,
                'ai_tokens': log.total_tokens, 'ai_cost': log.cost,
                'ai_summary': data.get('personalization') or '',
            },
        }

    def _needs_approval(self, spam):
        self.ensure_one()
        campaign = self.campaign_id
        mode = campaign._get_approval_mode()
        threshold = self._service()._param_int('spam_threshold', 4)
        if spam >= threshold:
            return True
        if mode == 'approve':
            return True
        if mode == 'approve_first' and self.steps_done == 0:
            return True
        return False

    def _run_next_step(self):
        self.ensure_one()
        campaign = self.campaign_id
        step = self.step_id
        if not step:
            self.write({'state': 'completed', 'next_action_date': False})
            return
        if self._is_contact_suppressed():
            self.write({'state': 'unsubscribed', 'next_action_date': False})
            return
        channel = self._next_channel(step)
        if channel == 'whatsapp' and not self._ensure_wa_chat():
            channel = self._next_channel(step)  # status now 'invalid' -> fallback
        if not channel:
            self._skip_step(step)
            return
        # conditional steps
        last_out = self.message_ids_outreach.filtered(
            lambda m: m.direction == 'out' and m.state == 'sent').sorted('create_date')[-1:]
        if step.condition != 'always' and last_out and campaign.track_opens:
            opened = bool(last_out.open_count)
            if (step.condition == 'opened' and not opened) or (step.condition == 'not_opened' and opened):
                next_step = step._next_step()
                self.write({'step_id': next_step.id,
                            'state': 'active' if next_step else 'completed',
                            'next_action_date': fields.Datetime.now() if next_step else False})
                return
        # research before the first email
        if campaign.auto_research and not self.lead_id.outreach_research_date and self.lead_id.website \
                and self._service()._is_configured():
            try:
                with self.env.cr.savepoint():
                    self.lead_id._outreach_ai_research()
            except Exception as exc:  # noqa: BLE001
                _logger.info('AI research skipped for lead %s: %s', self.lead_id.id, exc)

        generated = self._generate_outreach(step, channel=channel)
        message = self.env['outreach.message'].create({
            'enrollment_id': self.id,
            'direction': 'out',
            'channel': channel,
            'kind': 'outreach',
            'step_id': step.id,
            'template_id': step.template_id.id,
            'product_id': generated['product'].id if generated['product'] else False,
            'subject': generated['subject'],
            'body_text': generated['body'],
            'variant': generated['variant'],
            'is_thread_reply': channel == 'email' and step.thread_mode == 'reply' and bool(last_out)
            and last_out.channel == 'email',
            'parent_id': last_out.id if (channel == 'email' and step.thread_mode == 'reply' and last_out
                                         and last_out.channel == 'email') else False,
            'attachment_id': step.attachment_id.id if channel == 'whatsapp' else False,
            **generated['ai_vals'],
        })
        if self._needs_approval(message.spam_score):
            message.state = 'pending'
            self.write({'state': 'pending_approval', 'next_action_date': False})
            return
        message._send()
        self._advance(step)

    # ------------------------------------------------------------------
    # Inbound replies
    # ------------------------------------------------------------------
    def _register_inbound(self, mail_message):
        """Called from crm.lead when a prospect email lands in the lead's thread."""
        for enr in self:
            if self.env['outreach.message'].search_count([('mail_message_id', '=', mail_message.id)], limit=1):
                continue
            enr._register_inbound_values({
                'channel': 'email',
                'subject': mail_message.subject or '',
                'body_html': mail_message.body,
                'body_text': html2plaintext(mail_message.body or '').strip(),
                'mail_message_id': mail_message.id,
                'sent_date': mail_message.date or fields.Datetime.now(),
            })

    def _register_inbound_whatsapp(self, body_text, wa_message_id=False, media_kind=False):
        """Called from the WhatsApp webhook."""
        self.ensure_one()
        if wa_message_id and self.env['outreach.message'].search_count(
                [('wa_message_id', '=', wa_message_id)], limit=1):
            return self.env['outreach.message']
        return self._register_inbound_values({
            'channel': 'whatsapp',
            'subject': _('WhatsApp reply'),
            'body_text': body_text,
            'body_html': Markup('<p>%s</p>') % body_text,
            'wa_message_id': wa_message_id,
            'wa_media_kind': media_kind or False,
            'sent_date': fields.Datetime.now(),
        })

    def _register_inbound_values(self, vals):
        """Record an incoming message. Deliberately does NOT write on the enrollment: the AI job may be working
        on this prospect at the same moment, and touching the same row would make one of the two transactions
        fail. The reply job absorbs new messages (state, counters...) itself."""
        self.ensure_one()
        message = self.env['outreach.message'].create(dict(vals, **{
            'enrollment_id': self.id, 'direction': 'in', 'kind': 'inbound', 'state': 'received',
            'processed': False,
        }))
        self._trigger_reply_processing()
        return message

    def _ai_will_answer(self):
        """True if the AI will handle new messages from this prospect (used for blue ticks on arrival)."""
        self.ensure_one()
        if self.state in ('stopped', 'error', 'bounced'):
            return False
        if self.state == 'handover':
            return self._service()._param_bool('ai_after_handover', True) and not self.human_active
        return True

    def _absorb_inbound(self):
        """Called by the reply job: take the new messages into account. Returns True if the AI should answer."""
        self.ensure_one()
        new = self.message_ids_outreach.filtered(lambda m: m.direction == 'in' and not m.processed).sorted('create_date')
        if not new:
            return bool(self.reply_pending)
        sent = self.message_ids_outreach.filtered(lambda m: m.direction == 'out' and m.state == 'sent')
        for msg in new:
            earlier = sent.filtered(lambda m, msg=msg: m.id < msg.id)
            parent = (earlier.filtered(lambda m, msg=msg: m.channel == msg.channel) or earlier).sorted('id')[-1:]
            if parent:
                msg.parent_id = parent
                parent.got_reply = True
        new.write({'processed': True})
        update = {'reply_count': self.reply_count + len(new), 'last_reply_date': max(new.mapped('create_date'))}
        if self.state in ('not_interested', 'completed', 'unsubscribed'):
            # The prospect came back on their own: re-open the conversation and let the AI answer.
            if self.state == 'unsubscribed':
                self._unsuppress()
            self.lead_id.message_post(body=_('Prospect wrote again after the conversation was closed - AI re-engaged.'))
            update['persuasion_count'] = 0
        if not self._ai_will_answer():
            # A human owns the conversation (or the journey ended): log only, notify the owner.
            self.write(update)
            self._notify_owner_of_reply('\n'.join(new.mapped('body_text')))
            return False
        update.update({'state': 'handover' if self.state == 'handover' else 'replied', 'reply_pending': True})
        self.write(update)
        self._add_score('reply')
        # pending approvals of cold messages become irrelevant once the prospect answered
        self.message_ids_outreach.filtered(
            lambda m: m.state == 'pending' and m.kind in ('outreach', 'followup')).write({'state': 'cancelled'})
        return True

    @api.model
    def _trigger_reply_processing(self):
        """Wake the reply cron right after this transaction commits (instead of waiting for its interval)."""
        cron = self.env.ref('baramej_ai_outreach.ir_cron_outreach_process_replies', raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()

    def _notify_owner_of_reply(self, body_text):
        self.ensure_one()
        owner = self.lead_id.user_id or self.campaign_id.salesperson_id or self.campaign_id.user_id
        if owner:
            self.lead_id.activity_schedule(
                'mail.mail_activity_data_todo',
                summary=_('New reply from %s', self.contact_name or self.email),
                note=Markup('<p>%s</p>') % (body_text or '')[:1500],
                user_id=owner.id,
            )

    def _handover_rules(self, data):
        """Return a handover reason or False, combining AI judgement and deterministic rules."""
        self.ensure_one()
        service = self._service()
        intent = data.get('intent') or 'other'
        try:
            confidence = float(data.get('confidence') or 0)
        except (TypeError, ValueError):
            confidence = 0.0
        threshold = service._param_float('confidence_threshold', 0.7)
        max_replies = service._param_int('max_ai_replies', 8)
        rules = {
            'interested': service._param_bool('handover_interested', False),
            'meeting_request': service._param_bool('handover_meeting', True),
            'pricing_request': service._param_bool('handover_pricing', True),
            'referral': service._param_bool('handover_referral', True),
            'wrong_person': service._param_bool('handover_referral', True),
            'objection': service._param_bool('handover_objection', False),
            'question': False,
        }
        if rules.get(intent):
            return _('Prospect intent: %s', dict(INTENTS).get(intent, intent))
        if data.get('needs_human'):
            return data.get('handover_reason') or _('The AI asked for human help.')
        if intent in ('question', 'objection', 'other') and confidence < threshold:
            return _('Low AI confidence (%(conf)s < %(thr)s).', conf=round(confidence, 2), thr=threshold)
        if data.get('sentiment') == 'negative' and service._param_bool('handover_negative', True) \
                and intent not in ('not_interested', 'unsubscribe'):
            return _('Negative sentiment detected.')
        if intent in ('question', 'objection', 'other') and self.ai_reply_count >= max_replies:
            return _('Maximum number of AI replies (%s) reached.', max_replies)
        return False

    def _process_reply(self):
        """Show 'typing...' on WhatsApp while the AI works, then classify & answer."""
        self.ensure_one()
        if self.state == 'handover':
            try:
                return self.with_context(was_handover=True)._process_reply_typing()
            finally:
                if self.state not in ('unsubscribed', 'bounced'):
                    self.write({'state': 'handover', 'next_action_date': False, 'reply_pending': False})
        return self._process_reply_typing()

    def _process_reply_typing(self):
        self.ensure_one()
        inbound = self.message_ids_outreach.filtered(lambda m: m.direction == 'in').sorted('create_date')[-1:]
        gateway = self.campaign_id.whatsapp_gateway_id
        chat = self.wa_chat_id if inbound.channel == 'whatsapp' else False
        if not (gateway and chat):
            return self._process_reply_inner()
        sent_before = len(self.message_ids_outreach.filtered(lambda m: m.direction == 'out' and m.state == 'sent'))
        gateway._start_typing(chat)
        keepalive = gateway._typing_keepalive(chat)
        try:
            return self.with_context(typing_started=True)._process_reply_inner()
        finally:
            if keepalive:
                keepalive.set()
            sent_after = len(self.message_ids_outreach.filtered(
                lambda m: m.direction == 'out' and m.state == 'sent'))
            if sent_after == sent_before:
                gateway._stop_typing(chat)

    def _process_reply_inner(self):
        """Classify the latest inbound message and act on it."""
        self.ensure_one()
        inbound = self.message_ids_outreach.filtered(lambda m: m.direction == 'in').sorted('create_date')[-1:]
        if not inbound:
            self.write({'reply_pending': False, 'state': 'conversing' if self.state == 'replied' else self.state})
            return
        campaign = self.campaign_id
        products = campaign.product_ids
        channel = inbound.channel or 'email'
        text = (inbound.body_text or '').strip().lower().strip('.! ')
        if text in STOP_WORDS:
            inbound.write({'intent': 'unsubscribe', 'sentiment': 'neutral', 'confidence': 1.0,
                           'ai_summary': _('Opt-out keyword received.')})
            self._apply_opt_out(_('Opt-out keyword "%s"', text))
            return
        if inbound.wa_media_kind and 'transcribed' not in inbound.wa_media_kind \
                and (len(text) < 3 or (text.startswith('[') and text.endswith(']'))):
            self.write({'reply_pending': False})
            self._handover(_('Prospect sent a %s - a human needs to check it.', inbound.wa_media_kind),
                           {'summary': _('Media message received on WhatsApp.')})
            return
        lang_rule = ('Answer in the same language as the prospect\'s last message (Arabic or English).'
                     if self._service()._param_bool('mirror_language', True) else self._language_instruction())
        user_prompt = '\n\n'.join([
            '=== PROSPECT ===\n%s' % self._lead_context(),
            '=== CONVERSATION SO FAR (oldest first) ===\n%s' % self._thread_transcript(),
            '=== YOUR TASK ===\n'
            'The prospect just sent the LAST message above. 1) Classify it. 2) Write the best reply.\n'
            'Use ONLY facts from the knowledge base and solutions. If several messages arrived in a row, answer '
            'all of them together.\n'
            + ('This person contacted US first (inbound inquiry): welcome them warmly, find out what they need and '
               'guide them to a demo.\n' if not self.message_ids_outreach.filtered(
                   lambda m: m.direction == 'out' and m.state == 'sent') else '')
            + CONVERSATION_RULES + '\n'
            + SALES_PLAYBOOK.format(used=self.persuasion_count,
                                    max=self._service()._param_int('max_persuasion_attempts', 3)) + '\n'
            + STYLE_RULES + '\n'
            'An out-of-office or automatic reply must be classified as out_of_office with no reply needed.\n'
            '%s\n%s\n%s' % (lang_rule, self._time_context(), (
                'The prospect wrote on WhatsApp: reply like a person on WhatsApp - natural, direct, 15-45 words '
                '(max 2 short paragraphs), '
                'no subject, no greeting formula mid-conversation, no sign-off or signature. '
                'reply_subject can be empty.'
                if channel == 'whatsapp' else 'Reply by email (40-130 words, no signature).')),
            'Return ONLY a JSON object:\n%s' % REPLY_SCHEMA,
        ])
        messages = [
            {'role': 'system', 'content': self._system_prompt(products)},
            {'role': 'user', 'content': user_prompt},
        ]
        config = self._service()._get_config()
        _content, data, log = self._service()._chat(
            messages, purpose='reply', record=self, model=config['reply_model'] or None, temperature=0.4,
            max_tokens=900)
        intent = data.get('intent') if data.get('intent') in dict(INTENTS) else 'other'
        sentiment = data.get('sentiment') if data.get('sentiment') in ('positive', 'neutral', 'negative') else 'neutral'
        try:
            confidence = float(data.get('confidence') or 0)
        except (TypeError, ValueError):
            confidence = 0.0
        inbound.write({
            'intent': intent, 'sentiment': sentiment, 'confidence': confidence,
            'ai_summary': data.get('summary') or '',
            'needs_human': bool(data.get('needs_human')),
            'ai_cost': log.cost, 'ai_tokens': log.total_tokens, 'ai_model': log.model,
        })
        self.write({
            'last_intent': intent, 'last_sentiment': sentiment,
            'last_summary': data.get('summary') or '',
            'reply_pending': False,
            'is_positive': self.is_positive or intent in POSITIVE_INTENTS,
        })
        self._add_score(intent)
        reply_subject = (data.get('reply_subject') or '').strip() or inbound.subject_base
        reply_body = (data.get('reply_body') or '').strip()
        ai_vals = {'ai_generated': True, 'ai_model': log.model, 'ai_summary': data.get('suggested_next_step') or ''}

        # --- deterministic outcomes -------------------------------------------------
        if data.get('do_not_contact') is True and intent in ('not_interested', 'objection', 'other'):
            intent = 'unsubscribe'
        if intent == 'unsubscribe':
            self._apply_opt_out(_('Asked to stop (%s)', channel))
            return
        if intent == 'bounce':
            self._mark_bounced()
            return
        if intent == 'out_of_office':
            days = int(data.get('follow_up_in_days') or 0) or 5
            self.write({'state': 'active' if self.step_id else 'conversing',
                        'next_action_date': campaign._next_send_slot(fields.Datetime.now() + timedelta(days=days))})
            return
        max_persuasion = self._service()._param_int('max_persuasion_attempts', 3)
        objection_to_human = intent == 'objection' and self._service()._param_bool('handover_objection', False)
        if intent in ('not_interested', 'objection') and reply_body and self.persuasion_count < max_persuasion \
                and not objection_to_human:
            # Push-back is not a final no: answer with a new angle (handled by the sales playbook in the prompt).
            self._create_reply(inbound, reply_subject, reply_body, ai_vals)
            followup_days = self._service()._param_int('conversation_followup_days', 3) or 3
            self.write({
                'persuasion_count': self.persuasion_count + 1, 'state': 'conversing', 'conv_followups': 0,
                'next_action_date': campaign._next_send_slot(fields.Datetime.now() + timedelta(days=followup_days)),
            })
            return
        if intent == 'not_interested':
            if self._service()._param_bool('polite_close', True) and reply_body:
                self._create_reply(inbound, reply_subject, reply_body, ai_vals, force_auto=True)
            self.write({'state': 'not_interested', 'next_action_date': False})
            if self._service()._param_bool('suppress_not_interested', False):
                self._suppress('not_interested')
            return
        if intent in ('referral', 'wrong_person') and data.get('referral_email'):
            self._create_referral_lead(data)

        reason = self._handover_rules(data)
        if reason:
            ack_intents = ('meeting_request', 'pricing_request', 'interested', 'referral', 'wrong_person')
            safe_to_ack = reply_body and self._service()._param_bool('handover_ack', True) and sentiment != 'negative' \
                and (intent in ack_intents or (data.get('needs_human') and confidence >= 0.5))
            if self.env.context.get('was_handover'):
                # Already with a salesperson: keep the prospect looked after, no second handover / alert.
                if safe_to_ack:
                    self._create_reply(inbound, reply_subject, reply_body, ai_vals)
                elif reply_body:
                    self._create_reply(inbound, reply_subject, reply_body, ai_vals, as_draft=True)
                self.lead_id.message_post(body=_('Prospect (already handed over) wrote again: %s', data.get('summary') or ''),
                                          subtype_xmlid='mail.mt_note')
            elif safe_to_ack:
                ack = self._create_reply(inbound, reply_subject, reply_body, ai_vals)
                self._handover(reason, data, ack=ack)
            else:
                draft = self._create_reply(inbound, reply_subject, reply_body, ai_vals, as_draft=True) \
                    if reply_body else self.env['outreach.message']
                self._handover(reason, data, draft)
            return
        if intent == 'not_now':
            days = int(data.get('follow_up_in_days') or 0) or self._service()._param_int('snooze_days', 60)
            if reply_body:
                self._create_reply(inbound, reply_subject, reply_body, ai_vals)
            self.write({'state': 'conversing', 'conv_followups': 0,
                        'next_action_date': campaign._next_send_slot(fields.Datetime.now() + timedelta(days=days))})
            return
        # question / objection / interested-without-handover / other -> AI answers
        if not reply_body:
            self._handover(_('The AI could not produce a reply.'), data, self.env['outreach.message'])
            return
        self._create_reply(inbound, reply_subject, reply_body, ai_vals)
        followup_days = self._service()._param_int('conversation_followup_days', 3) or 3
        self.write({
            'state': 'conversing', 'conv_followups': 0,
            'next_action_date': campaign._next_send_slot(fields.Datetime.now() + timedelta(days=followup_days)),
        })

    def _create_reply(self, inbound, subject, body, ai_vals, as_draft=False, force_auto=False):
        self.ensure_one()
        channel = inbound.channel or 'email'
        if channel == 'whatsapp':
            self._ensure_wa_chat()
        message = self.env['outreach.message'].create({
            'enrollment_id': self.id,
            'direction': 'out',
            'channel': channel,
            'kind': 'ai_reply',
            'subject': subject if subject.lower().startswith('re:') else subject,
            'body_text': body,
            'parent_id': inbound.id,
            'is_thread_reply': channel == 'email',
            **ai_vals,
        })
        if as_draft:
            message.state = 'draft'
            return message
        if not force_auto and self.campaign_id._get_reply_mode() == 'draft':
            message.state = 'pending'
            return message
        message._send()
        self.ai_reply_count += 1
        return message

    def _suppress(self, reason, note=None):
        self.ensure_one()
        Suppression = self.env['outreach.suppression']
        if self.email:
            Suppression._add(self.email, reason, self.campaign_id, note)
        if self.wa_number:
            Suppression._add('+' + self.wa_number, reason, self.campaign_id, note)

    def _unsuppress(self):
        self.ensure_one()
        values = [v for v in (self.email, ('+' + self.wa_number) if self.wa_number else None) if v]
        self.env['outreach.suppression'].sudo().search([('email', 'in', values)]).unlink()

    def _apply_opt_out(self, note):
        self.ensure_one()
        self._suppress('unsubscribed', note)
        self.write({'state': 'unsubscribed', 'next_action_date': False, 'reply_pending': False})
        self._add_score('unsubscribe')
        self.lead_id.message_post(body=_('Prospect opted out of outreach (%s). Added to Do Not Contact.', note))

    def _create_referral_lead(self, data):
        self.ensure_one()
        email = data.get('referral_email')
        Lead = self.env['crm.lead']
        if Lead.search_count([('email_from', '=ilike', email)], limit=1):
            return
        new_lead = Lead.create({
            'name': _('%(company)s - referral from %(name)s', company=self.company_name or email,
                      name=self.contact_name or self.email),
            'contact_name': data.get('referral_name') or '',
            'email_from': email,
            'partner_name': self.company_name,
            'website': self.lead_id.website,
            'outreach_industry_id': self.lead_id.outreach_industry_id.id,
            'country_id': self.lead_id.country_id.id,
            'user_id': self.lead_id.user_id.id or self.campaign_id.salesperson_id.id,
            'description': _('Referred by %(name)s (%(email)s) during AI outreach campaign "%(campaign)s".',
                             name=self.contact_name, email=self.email, campaign=self.campaign_id.name),
        })
        self.lead_id.message_post(body=_('Referral lead created: %s', new_lead._get_html_link()))

    def _handover(self, reason, data=None, draft=None, ack=None):
        self.ensure_one()
        data = data or {}
        campaign = self.campaign_id
        lead = self.lead_id
        owner = campaign.salesperson_id or lead.user_id or campaign.user_id
        self.write({
            'state': 'handover', 'handover_date': fields.Datetime.now(), 'handover_reason': reason,
            'next_action_date': False, 'reply_pending': False,
        })
        lead_vals = {}
        if owner and lead.user_id != owner:
            lead_vals['user_id'] = owner.id
        if campaign.team_id:
            lead_vals['team_id'] = campaign.team_id.id
        if campaign.handover_stage_id:
            lead_vals['stage_id'] = campaign.handover_stage_id.id
        tags = campaign.handover_tag_ids
        if self.is_positive:
            tags |= self.env.ref('baramej_ai_outreach.crm_tag_ai_hot_lead', raise_if_not_found=False) \
                or self.env['crm.tag']
        if tags:
            lead_vals['tag_ids'] = [(4, t.id) for t in tags]
        if lead_vals:
            lead.sudo().write(lead_vals)
        note = Markup(
            '<p><b>%s</b></p><ul>'
            '<li><b>%s</b> %s</li><li><b>%s</b> %s</li><li><b>%s</b> %s</li><li><b>%s</b> %s</li></ul>'
        ) % (
            _('AI Outreach handover'),
            _('Campaign:'), campaign.name,
            _('Reason:'), reason,
            _('Prospect said:'), data.get('summary') or self.last_summary or '-',
            _('Suggested next step:'), data.get('suggested_next_step') or '-',
        )
        if ack and ack.state == 'sent':
            note += Markup('<p><b>%s</b> %s</p>') % (_('Acknowledgement already sent to the prospect:'),
                                                     ack.body_text or '')
        if draft:
            note += Markup('<p>%s</p>') % _('A suggested reply is ready in the Conversation tab of the prospect '
                                            '(AI Outreach > Prospects) - review, edit and send in one click.')
        activity_type = self.env.ref('baramej_ai_outreach.mail_activity_type_ai_handover', raise_if_not_found=False)
        lead.activity_schedule(
            activity_type_id=activity_type.id if activity_type else self.env.ref('mail.mail_activity_data_todo').id,
            summary=_('AI handover: %s', (self.contact_name or self.email)),
            note=note,
            user_id=owner.id if owner else self.env.user.id,
        )
        lead.message_post(body=note, subtype_xmlid='mail.mt_note')
        self._notify_handover_whatsapp(owner, reason, data)

    def _notify_handover_whatsapp(self, owner, reason, data):
        self.ensure_one()
        gateway = self.campaign_id.whatsapp_gateway_id or self.env['outreach.whatsapp.gateway']._get_default()
        if not gateway or not self._service()._param_bool('wa_notify_handover', True):
            return
        numbers = []
        if owner and owner.partner_id.phone:
            numbers.append(owner.partner_id.phone)
        extra = self._service()._param('wa_notify_numbers', '') or ''
        numbers += [n.strip() for n in extra.split(',') if n.strip()]
        if not numbers:
            return
        url = '%s/odoo/crm/%s' % (self.get_base_url(), self.lead_id.id)
        text = _('Hot lead from AI Outreach\n%(who)s%(company)s\nReason: %(reason)s\nSaid: %(said)s\nOpen: %(url)s',
                 who=self.contact_name or self.email or self.wa_number,
                 company=(' (%s)' % self.company_name) if self.company_name else '',
                 reason=reason, said=data.get('summary') or self.last_summary or '-', url=url)
        for number in set(numbers):
            try:
                digits = gateway._normalize_phone(number)
                gateway.with_context(no_typing=True)._send_text('%s@c.us' % digits, text)
            except Exception as exc:  # noqa: BLE001
                _logger.info('WhatsApp handover alert failed for %s: %s', number, exc)

    def _run_conversation_followup(self):
        """Prospect went silent after our AI reply: nudge, then close."""
        self.ensure_one()
        service = self._service()
        max_followups = service._param_int('max_conversation_followups', 2)
        if self.conv_followups >= max_followups:
            self.write({'state': 'completed', 'next_action_date': False})
            return
        if self._is_contact_suppressed():
            self.write({'state': 'unsubscribed', 'next_action_date': False})
            return
        last_out = self.message_ids_outreach.filtered(lambda m: m.direction == 'out' and m.state == 'sent') \
            .sorted('create_date')[-1:]
        last_in = self.message_ids_outreach.filtered(lambda m: m.direction == 'in').sorted('create_date')[-1:]
        channel = (last_in or last_out).channel or 'email'
        if channel == 'whatsapp' and not self._whatsapp_possible():
            channel = 'email' if self.email else False
        if not channel:
            self.write({'state': 'completed', 'next_action_date': False})
            return
        user_prompt = '\n\n'.join([
            '=== PROSPECT ===\n%s' % self._lead_context(),
            '=== CONVERSATION SO FAR ===\n%s' % self._thread_transcript(),
            (WHATSAPP_STYLE + '\n' + WHATSAPP_FOLLOWUP + '\n' + self._time_context()) if channel == 'whatsapp'
            else 'Channel: email (same thread).',
            CONVERSATION_RULES,
            '=== YOUR TASK ===\nThe prospect has not answered our last message. Write a short, polite follow-up '
            '(25-70 words) in the same thread that adds a small piece of value or makes it easy to answer '
            '(e.g. a yes/no question). This is follow-up %s of %s; if it is the last one, close the loop '
            'gracefully.' % (self.conv_followups + 1, max_followups),
            self._language_instruction(),
            'Return ONLY JSON: {"body": "plain text, no signature"}',
        ])
        messages = [{'role': 'system', 'content': self._system_prompt()}, {'role': 'user', 'content': user_prompt}]
        _content, data, log = service._chat(messages, purpose='followup', record=self)
        body = (data.get('body') or '').strip()
        if not body:
            raise UserError(_('The AI returned an empty follow-up.'))
        email_out = self.message_ids_outreach.filtered(
            lambda m: m.direction == 'out' and m.state == 'sent' and m.channel == 'email').sorted('create_date')[-1:]
        message = self.env['outreach.message'].create({
            'enrollment_id': self.id, 'direction': 'out', 'kind': 'followup', 'channel': channel,
            'subject': (email_out.subject_base if email_out else self.campaign_id.name),
            'body_text': body, 'parent_id': (email_out.id if channel == 'email' else last_out.id),
            'is_thread_reply': channel == 'email' and bool(email_out),
            'ai_generated': True, 'ai_model': log.model, 'ai_tokens': log.total_tokens, 'ai_cost': log.cost,
        })
        if self.campaign_id._get_reply_mode() == 'draft':
            message.state = 'pending'
            self.write({'state': 'pending_approval', 'next_action_date': False,
                        'conv_followups': self.conv_followups + 1})
            return
        message._send()
        days = service._param_int('conversation_followup_days', 3) or 3
        self.write({
            'conv_followups': self.conv_followups + 1,
            'next_action_date': self.campaign_id._next_send_slot(fields.Datetime.now() + timedelta(days=days)),
        })

    def _mark_bounced(self):
        for enr in self:
            enr.write({'state': 'bounced', 'next_action_date': False, 'reply_pending': False})
            if enr.email:
                self.env['outreach.suppression']._add(enr.email, 'bounced', enr.campaign_id)

    # ------------------------------------------------------------------
    # Crons
    # ------------------------------------------------------------------
    @api.model
    def _cron_process_replies(self):
        Message = self.env['outreach.message']

        def candidates():
            unprocessed = Message.search([('direction', '=', 'in'), ('processed', '=', False)])
            return (unprocessed.enrollment_id | self.search([('reply_pending', '=', True)])).sorted('id')[:40]

        pending = candidates()
        # Debounce: people often send 2-3 WhatsApp messages in a row. Wait until they stop typing so the AI
        # answers everything at once (and in the right context) instead of replying to half a thought.
        debounce = min(max(self._service()._param_int('reply_debounce_seconds', 3), 0), 20)
        if debounce and pending:
            newest = Message.search([('direction', '=', 'in'), ('enrollment_id', 'in', pending.ids)],
                                    order='create_date desc', limit=1).create_date
            age = (fields.Datetime.now() - newest).total_seconds() if newest else debounce
            if 0 <= age < debounce:
                time.sleep(debounce - age)
                self.env['ir.cron']._commit_progress(0)  # commit -> new snapshot sees messages sent meanwhile
                self.env.invalidate_all()
                pending = candidates()
        for enr in pending:
            if not enr._absorb_inbound():
                self._cron_commit(1)
                continue
            ok = enr._safe_run('_process_reply')
            if not ok and enr.state == 'error':
                enr.reply_pending = False
                enr._handover(_('The AI failed to process the reply: %s', enr.error_message or ''))
            self._cron_commit(1)
        # Messages that arrived while the AI was answering: run again straight away.
        if Message.search_count([('direction', '=', 'in'), ('processed', '=', False)], limit=1):
            self._trigger_reply_processing()

    @api.model
    def _cron_daily_digest(self):
        service = self._service()
        if not service._param_bool('digest_enabled', True):
            return
        group = self.env.ref('baramej_ai_outreach.group_outreach_manager', raise_if_not_found=False)
        users = group.all_user_ids.filtered(lambda u: u.email and not u.share and u.active) if group else []
        if not users:
            return
        since = fields.Datetime.now() - timedelta(days=1)
        Message = self.env['outreach.message']
        stats = {
            'sent': Message.search_count([('direction', '=', 'out'), ('state', '=', 'sent'), ('sent_date', '>=', since)]),
            'replies': Message.search_count([('direction', '=', 'in'), ('create_date', '>=', since)]),
            'positive': Message.search_count([('direction', '=', 'in'), ('create_date', '>=', since),
                                              ('intent', 'in', POSITIVE_INTENTS)]),
            'handover': self.search_count([('handover_date', '>=', since)]),
            'pending': Message.search_count([('state', '=', 'pending')]),
            'errors': self.search_count([('state', '=', 'error')]),
            'cost': sum(self.env['outreach.ai.log'].search([('create_date', '>=', since)]).mapped('cost')),
        }
        if not stats['sent'] and not stats['replies'] and not stats['pending']:
            return
        hot = self.search([('handover_date', '>=', since)], limit=15)
        rows = Markup('').join(
            Markup('<tr><td style="padding:4px 8px;">%s</td><td style="padding:4px 8px;">%s</td>'
                   '<td style="padding:4px 8px;">%s</td></tr>') % (e.display_name, e.campaign_id.name,
                                                                    e.handover_reason or '')
            for e in hot)
        body = Markup("""
<div style="font-family:Arial,sans-serif;font-size:14px;color:#1f2933;">
<h2 style="color:#5b3cc4;margin:0 0 12px 0;">AI Outreach - last 24 hours</h2>
<table style="border-collapse:collapse;margin-bottom:16px;">
<tr><td style="padding:4px 12px 4px 0;">Emails sent</td><td><b>%(sent)s</b></td></tr>
<tr><td style="padding:4px 12px 4px 0;">Replies received</td><td><b>%(replies)s</b></td></tr>
<tr><td style="padding:4px 12px 4px 0;">Positive replies</td><td><b>%(positive)s</b></td></tr>
<tr><td style="padding:4px 12px 4px 0;">Hot leads handed over</td><td><b>%(handover)s</b></td></tr>
<tr><td style="padding:4px 12px 4px 0;">Awaiting your approval</td><td><b>%(pending)s</b></td></tr>
<tr><td style="padding:4px 12px 4px 0;">Prospects in error</td><td><b>%(errors)s</b></td></tr>
<tr><td style="padding:4px 12px 4px 0;">AI cost (USD)</td><td><b>%(cost).4f</b></td></tr>
</table>""") % stats
        if hot:
            body += Markup('<h3 style="margin:8px 0;">Handed over</h3><table style="border-collapse:collapse;">'
                           '<tr><th align="left" style="padding:4px 8px;">Prospect</th><th align="left" '
                           'style="padding:4px 8px;">Campaign</th><th align="left" style="padding:4px 8px;">'
                           'Reason</th></tr>%s</table>') % rows
        body += Markup('</div>')
        self.env['mail.mail'].sudo().create([{
            'subject': _('AI Outreach daily digest'),
            'email_to': user.email_formatted,
            'body_html': body,
            'auto_delete': True,
        } for user in users])

    # ------------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------------
    def action_pause(self):
        self.filtered(lambda e: e.state in ACTIVE_STATES + ('queued',)).write(
            {'state': 'stopped', 'next_action_date': False})

    def action_resume(self):
        for enr in self.filtered(lambda e: e.state in ('stopped', 'error', 'completed', 'handover', 'queued')):
            if enr.step_id:
                enr.write({'state': 'active', 'next_action_date': fields.Datetime.now(),
                           'error_message': False, 'error_count': 0})
            elif enr.reply_count:
                enr.write({'state': 'conversing', 'next_action_date': fields.Datetime.now(),
                           'error_message': False, 'error_count': 0})

    def action_run_now(self):
        for enr in self:
            if enr._absorb_inbound() and enr.reply_pending:
                enr._safe_run('_process_reply')
            elif enr.state == 'active':
                enr._safe_run('_run_next_step')
            elif enr.state == 'conversing':
                enr._safe_run('_run_conversation_followup')
            elif enr.state == 'queued':
                enr._activate()
        return True

    def action_take_over(self):
        self.write({'human_active': True})

    def action_let_ai_continue(self):
        self.write({'human_active': False})

    def action_handover(self):
        for enr in self:
            enr._handover(_('Manual handover by %s', self.env.user.name))

    def action_unsubscribe(self):
        for enr in self:
            enr._suppress('manual')
            enr.write({'state': 'unsubscribed', 'next_action_date': False})

    def _unsubscribe_public(self):
        """Unsubscribe from the public link (sudo context)."""
        for enr in self:
            enr._suppress('unsubscribed', _('Unsubscribe link'))
            if enr.state not in ('unsubscribed',):
                enr.write({'state': 'unsubscribed', 'next_action_date': False, 'reply_pending': False})
                enr._add_score('unsubscribe')
                enr.lead_id.message_post(body=_('Prospect unsubscribed using the link in an outreach email.'))
            others = self.search([('email', '=', enr.email or 'n/a'), ('id', '!=', enr.id),
                                  ('state', 'in', ACTIVE_STATES + ('queued',))])
            others.write({'state': 'unsubscribed', 'next_action_date': False})

    def action_view_messages(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Conversation'),
            'res_model': 'outreach.message', 'view_mode': 'list,form',
            'domain': [('enrollment_id', '=', self.id)],
        }

    def action_open_lead(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'crm.lead', 'res_id': self.lead_id.id,
                'view_mode': 'form'}

    def action_preview_next(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'outreach.preview.wizard', 'view_mode': 'form',
            'target': 'new',
            'context': {'default_lead_id': self.lead_id.id, 'default_campaign_id': self.campaign_id.id,
                        'default_step_id': self.step_id.id or self.campaign_id.step_ids[:1].id},
        }

    def _is_arabic_thread(self):
        self.ensure_one()
        last_in = self.message_ids_outreach.filtered(lambda m: m.direction == 'in')[-1:]
        return is_arabic(last_in.body_text) if last_in else self.campaign_id.language == 'ar'
