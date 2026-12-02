# -*- coding: utf-8 -*-
import logging
from datetime import datetime, time, timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import email_normalize
from odoo.tools.safe_eval import safe_eval

from .outreach_template import TONES

_logger = logging.getLogger(__name__)

WEEKDAY_FIELDS = ['day_mon', 'day_tue', 'day_wed', 'day_thu', 'day_fri', 'day_sat', 'day_sun']


def _tz_selection(self):
    return [(tz, tz) for tz in sorted(pytz.all_timezones, key=lambda t: t if not t.startswith('Etc/') else '_')]


class OutreachCampaign(models.Model):
    _name = 'outreach.campaign'
    _description = 'AI Outreach - Campaign'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'state_sequence, id desc'

    # ------------------------------------------------------------------
    # Identity
    # ------------------------------------------------------------------
    name = fields.Char(required=True, tracking=True)
    active = fields.Boolean(default=True)
    color = fields.Integer()
    state = fields.Selection([
        ('draft', 'Draft'),
        ('running', 'Running'),
        ('paused', 'Paused'),
        ('done', 'Completed'),
    ], default='draft', required=True, tracking=True, index=True, copy=False)
    state_sequence = fields.Integer(compute='_compute_state_sequence', store=True)
    objective = fields.Selection([
        ('meeting', 'Book discovery meetings'),
        ('demo', 'Book product demos'),
        ('awareness', 'Brand awareness / introduce Baramej'),
        ('reengage', 'Re-engage cold leads & past customers'),
        ('upsell', 'Upsell / cross-sell existing customers'),
        ('event', 'Event / webinar invitation'),
    ], default='meeting', required=True)
    description = fields.Text(string='Campaign Brief',
                              help='Internal brief. Also given to the AI as campaign context.')
    date_start = fields.Datetime(string='Start On', help='Leave empty to start immediately when launched.')
    date_end = fields.Datetime(string='End On', help='Campaign stops automatically after this date.')

    # ------------------------------------------------------------------
    # Targeting & messaging
    # ------------------------------------------------------------------
    product_ids = fields.Many2many('outreach.product', string='Solutions to Promote',
                                   help='The AI picks the most relevant of these for each prospect.')
    industry_ids = fields.Many2many('outreach.industry', string='Target Industries')
    language = fields.Selection([
        ('en', 'English'),
        ('ar', 'Arabic'),
        ('auto', 'Auto (match prospect country / name)'),
    ], default='en', required=True)
    tone = fields.Selection(TONES, default='consultative', required=True)
    custom_instructions = fields.Text(string='Extra AI Instructions',
                                      help='Anything specific the AI must know or do for this campaign.')
    cta_url = fields.Char(string='Booking Link',
                          help='Calendar booking link (e.g. Odoo Appointments, Calendly). '
                               'The AI shares it when a prospect agrees to meet.')
    step_ids = fields.One2many('outreach.campaign.step', 'campaign_id', string='Sequence Steps', copy=True)
    step_count = fields.Integer(compute='_compute_step_count')

    # ------------------------------------------------------------------
    # Sender & delivery
    # ------------------------------------------------------------------
    user_id = fields.Many2one('res.users', string='Sender', required=True, default=lambda self: self.env.user,
                              tracking=True, help='Emails are sent in the name of this user.')
    email_from = fields.Char(string='From Address',
                             help='Leave empty to use the sender\'s email. Use an address on your outreach '
                                  'sending domain to protect your main domain reputation.')
    sender_name = fields.Char(help='Display name, defaults to the sender\'s name.')
    reply_to = fields.Char(string='Reply-To',
                           help='Leave empty to use the Odoo catch-all (recommended: replies are routed back '
                                'to the lead automatically).')
    mail_server_id = fields.Many2one('ir.mail_server', string='Outgoing Mail Server',
                                     help='Dedicated SMTP server for this campaign (e.g. Amazon SES, Brevo).')
    signature = fields.Html(sanitize=True, help='Leave empty to use the sender\'s Odoo signature.')
    whatsapp_gateway_id = fields.Many2one('outreach.whatsapp.gateway', string='WhatsApp Number',
                                          default=lambda self: self.env['outreach.whatsapp.gateway']._get_default(),
                                          help='WhatsApp gateway (WAHA or Evolution API) used for WhatsApp steps and replies.')
    wa_fallback = fields.Selection([
        ('email', 'Send the step by email instead'),
        ('skip', 'Skip the step'),
    ], string='If Not on WhatsApp', default='email', required=True,
        help='What to do with a WhatsApp step when the prospect has no WhatsApp number.')
    has_whatsapp_steps = fields.Boolean(compute='_compute_step_count')
    salesperson_id = fields.Many2one('res.users', string='Handover To',
                                     help='Salesperson who receives hot leads. Defaults to the lead owner '
                                          'or the sender.')
    team_id = fields.Many2one('crm.team', string='Sales Team')

    # ------------------------------------------------------------------
    # Schedule & throttling
    # ------------------------------------------------------------------
    tz = fields.Selection(_tz_selection, string='Timezone', default='Asia/Muscat', required=True)
    hour_from = fields.Float(string='Send From', default=8.0)
    hour_to = fields.Float(string='Send Until', default=16.0)
    day_mon = fields.Boolean('Mon', default=True)
    day_tue = fields.Boolean('Tue', default=True)
    day_wed = fields.Boolean('Wed', default=True)
    day_thu = fields.Boolean('Thu', default=True)
    day_fri = fields.Boolean('Fri', default=False)
    day_sat = fields.Boolean('Sat', default=False)
    day_sun = fields.Boolean('Sun', default=True)
    daily_limit = fields.Integer(default=50, help='Maximum new outreach emails per day for this campaign.')
    warmup = fields.Boolean(string='Warm-up Mode',
                            help='Ramp the daily volume up progressively to build sender reputation.')
    warmup_start = fields.Integer(string='Warm-up Start / Day', default=10)
    warmup_increment = fields.Integer(string='Daily Increase', default=5)
    launch_date = fields.Datetime(readonly=True, copy=False)
    effective_daily_limit = fields.Integer(compute='_compute_effective_daily_limit')

    # ------------------------------------------------------------------
    # Automation behaviour
    # ------------------------------------------------------------------
    approval_mode = fields.Selection([
        ('global', 'Use global setting'),
        ('auto', 'Fully automatic'),
        ('approve', 'Approve every outreach email'),
        ('approve_first', 'Approve first email only'),
    ], default='global', required=True, string='Outreach Approval')
    reply_mode = fields.Selection([
        ('global', 'Use global setting'),
        ('auto', 'AI replies automatically'),
        ('draft', 'AI drafts, a human approves'),
    ], default='global', required=True, string='Reply Handling')
    ab_test = fields.Boolean(string='A/B Test Subject Lines',
                             help='The AI writes two subject lines; one is picked at random and results compared.')
    auto_research = fields.Boolean(string='AI Research Before First Email', default=True,
                                   help='Reads the prospect\'s website and builds a profile used for personalisation.')
    skip_other_campaigns = fields.Boolean(string='Skip Prospects in Other Active Campaigns', default=True)
    auto_enroll = fields.Boolean(string='Auto-enroll Matching Leads')
    lead_domain = fields.Char(string='Lead Filter', default='[]')
    handover_stage_id = fields.Many2one('crm.stage', string='Move Hot Leads To Stage')
    handover_tag_ids = fields.Many2many('crm.tag', string='Tag Hot Leads With')
    track_opens = fields.Boolean(string='Track Opens',
                                 help='Adds an invisible pixel. Can slightly reduce deliverability; '
                                      'Apple Mail privacy inflates open rates.')
    track_clicks = fields.Boolean(string='Track Clicks')

    # ------------------------------------------------------------------
    # Relations & statistics
    # ------------------------------------------------------------------
    enrollment_ids = fields.One2many('outreach.enrollment', 'campaign_id', string='Prospects')
    message_out_ids = fields.One2many('outreach.message', 'campaign_id', string='Outreach Messages')

    enrolled_count = fields.Integer(compute='_compute_stats')
    active_count = fields.Integer(compute='_compute_stats')
    sent_count = fields.Integer(compute='_compute_stats')
    sent_today = fields.Integer(compute='_compute_stats')
    open_count = fields.Integer(compute='_compute_stats')
    click_count = fields.Integer(compute='_compute_stats')
    replied_count = fields.Integer(compute='_compute_stats')
    positive_count = fields.Integer(compute='_compute_stats')
    handover_count = fields.Integer(compute='_compute_stats')
    bounce_count = fields.Integer(compute='_compute_stats')
    unsubscribe_count = fields.Integer(compute='_compute_stats')
    pending_count = fields.Integer(compute='_compute_stats')
    open_rate = fields.Float(compute='_compute_stats', digits=(5, 1))
    reply_rate = fields.Float(compute='_compute_stats', digits=(5, 1))
    positive_rate = fields.Float(compute='_compute_stats', digits=(5, 1))
    bounce_rate = fields.Float(compute='_compute_stats', digits=(5, 1))
    ai_cost = fields.Float(compute='_compute_stats', digits=(12, 4), string='AI Cost (USD)')
    variant_a_rate = fields.Float(compute='_compute_stats', digits=(5, 1), string='Variant A Reply %')
    variant_b_rate = fields.Float(compute='_compute_stats', digits=(5, 1), string='Variant B Reply %')

    @api.depends('state')
    def _compute_state_sequence(self):
        order = {'running': 1, 'paused': 2, 'draft': 3, 'done': 4}
        for campaign in self:
            campaign.state_sequence = order.get(campaign.state, 9)

    @api.depends('step_ids', 'step_ids.channel')
    def _compute_step_count(self):
        for campaign in self:
            campaign.step_count = len(campaign.step_ids)
            campaign.has_whatsapp_steps = any(step.channel == 'whatsapp' for step in campaign.step_ids)

    @api.depends('daily_limit', 'warmup', 'warmup_start', 'warmup_increment', 'launch_date')
    def _compute_effective_daily_limit(self):
        now = fields.Datetime.now()
        for campaign in self:
            limit = campaign.daily_limit
            if campaign.warmup and campaign.launch_date:
                days = max((now - campaign.launch_date).days, 0)
                limit = min(limit, campaign.warmup_start + days * campaign.warmup_increment)
            elif campaign.warmup:
                limit = min(limit, campaign.warmup_start)
            campaign.effective_daily_limit = max(limit, 0)

    def _compute_stats(self):
        Enrollment = self.env['outreach.enrollment']
        Message = self.env['outreach.message']
        ids = self.ids
        enr_by_state = {}
        for campaign, state, count in Enrollment._read_group(
                [('campaign_id', 'in', ids)], ['campaign_id', 'state'], ['__count']):
            enr_by_state.setdefault(campaign.id, {})[state] = count
        replied = dict(Enrollment._read_group(
            [('campaign_id', 'in', ids), ('reply_count', '>', 0)], ['campaign_id'], ['__count']))
        positive = dict(Enrollment._read_group(
            [('campaign_id', 'in', ids), ('is_positive', '=', True)], ['campaign_id'], ['__count']))
        handover = dict(Enrollment._read_group(
            [('campaign_id', 'in', ids), ('handover_date', '!=', False)], ['campaign_id'], ['__count']))
        out_domain = [('campaign_id', 'in', ids), ('direction', '=', 'out'), ('state', '=', 'sent')]
        sent = dict(Message._read_group(out_domain, ['campaign_id'], ['__count']))
        today_start = fields.Datetime.to_datetime(fields.Date.context_today(self))
        sent_today = dict(Message._read_group(
            out_domain + [('kind', 'in', ('outreach', 'followup')), ('sent_date', '>=', today_start)],
            ['campaign_id'], ['__count']))
        opened = dict(Message._read_group(out_domain + [('open_count', '>', 0)], ['campaign_id'], ['__count']))
        clicked = dict(Message._read_group(out_domain + [('click_count', '>', 0)], ['campaign_id'], ['__count']))
        pending = dict(Message._read_group(
            [('campaign_id', 'in', ids), ('state', '=', 'pending')], ['campaign_id'], ['__count']))
        cost = {c.id: total for c, total in Message._read_group(
            [('campaign_id', 'in', ids)], ['campaign_id'], ['ai_cost:sum'])}
        variants = {}
        for campaign, variant, got_reply, count in Message._read_group(
                out_domain + [('variant', 'in', ('A', 'B'))], ['campaign_id', 'variant', 'got_reply'], ['__count']):
            bucket = variants.setdefault(campaign.id, {}).setdefault(variant, [0, 0])
            bucket[0] += count
            if got_reply:
                bucket[1] += count
        for campaign in self:
            states = enr_by_state.get(campaign.id, {})
            campaign.enrolled_count = sum(states.values())
            campaign.active_count = sum(states.get(s, 0) for s in ('active', 'pending_approval', 'replied', 'conversing'))
            campaign.bounce_count = states.get('bounced', 0)
            campaign.unsubscribe_count = states.get('unsubscribed', 0)
            campaign.sent_count = sent.get(campaign, 0)
            campaign.sent_today = sent_today.get(campaign, 0)
            campaign.open_count = opened.get(campaign, 0)
            campaign.click_count = clicked.get(campaign, 0)
            campaign.replied_count = replied.get(campaign, 0)
            campaign.positive_count = positive.get(campaign, 0)
            campaign.handover_count = handover.get(campaign, 0)
            campaign.pending_count = pending.get(campaign, 0)
            contacted = campaign.enrolled_count - states.get('queued', 0)
            campaign.open_rate = (campaign.open_count / campaign.sent_count * 100) if campaign.sent_count else 0
            campaign.reply_rate = (campaign.replied_count / contacted * 100) if contacted > 0 else 0
            campaign.positive_rate = (campaign.positive_count / contacted * 100) if contacted > 0 else 0
            campaign.bounce_rate = (campaign.bounce_count / contacted * 100) if contacted > 0 else 0
            campaign.ai_cost = cost.get(campaign.id, 0.0)
            var = variants.get(campaign.id, {})
            a, b = var.get('A', [0, 0]), var.get('B', [0, 0])
            campaign.variant_a_rate = (a[1] / a[0] * 100) if a[0] else 0
            campaign.variant_b_rate = (b[1] / b[0] * 100) if b[0] else 0

    @api.constrains('hour_from', 'hour_to')
    def _check_hours(self):
        for campaign in self:
            if not (0 <= campaign.hour_from < campaign.hour_to <= 24):
                raise ValidationError(_('The sending window must be within the day and "Send From" before "Send Until".'))

    @api.constrains('lead_domain')
    def _check_lead_domain(self):
        for campaign in self:
            try:
                campaign._get_lead_domain()
            except Exception as exc:  # noqa: BLE001
                raise ValidationError(_('Invalid lead filter: %s', exc)) from exc

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _get_lead_domain(self):
        self.ensure_one()
        domain = safe_eval(self.lead_domain or '[]')
        return Domain(domain)

    def _get_service(self):
        return self.env['outreach.ai.service']

    def _get_approval_mode(self):
        self.ensure_one()
        if self.approval_mode != 'global':
            return self.approval_mode
        return self._get_service()._param('approval_mode', 'auto') or 'auto'

    def _get_reply_mode(self):
        self.ensure_one()
        if self.reply_mode != 'global':
            return self.reply_mode
        return self._get_service()._param('reply_mode', 'auto') or 'auto'

    def _get_sender_partner(self):
        self.ensure_one()
        return self.user_id.partner_id

    def _get_email_from(self):
        self.ensure_one()
        address = self.email_from or self.user_id.email
        if not address:
            raise UserError(_('Campaign "%s" has no sender email address.', self.name))
        name = self.sender_name or self.user_id.name
        return '"%s" <%s>' % (name.replace('"', ''), email_normalize(address) or address)

    def _get_signature(self):
        self.ensure_one()
        return self.signature if self.signature and str(self.signature).strip() not in ('<p><br></p>', '') \
            else (self.user_id.signature or '')

    def _local_now(self):
        self.ensure_one()
        return pytz.utc.localize(fields.Datetime.now()).astimezone(pytz.timezone(self.tz or 'UTC'))

    def _in_send_window(self, dt=None):
        """dt is a naive UTC datetime."""
        self.ensure_one()
        tz = pytz.timezone(self.tz or 'UTC')
        local = pytz.utc.localize(dt or fields.Datetime.now()).astimezone(tz)
        if not self[WEEKDAY_FIELDS[local.weekday()]]:
            return False
        hour = local.hour + local.minute / 60.0
        return self.hour_from <= hour < self.hour_to

    def _next_send_slot(self, dt):
        """Return the first naive-UTC datetime >= dt inside the sending window."""
        self.ensure_one()
        if not any(self[f] for f in WEEKDAY_FIELDS):
            return dt
        tz = pytz.timezone(self.tz or 'UTC')
        local = pytz.utc.localize(dt).astimezone(tz)
        for _i in range(15):
            hour = local.hour + local.minute / 60.0
            if self[WEEKDAY_FIELDS[local.weekday()]] and hour < self.hour_to:
                if hour < self.hour_from:
                    h, m = int(self.hour_from), int(round((self.hour_from % 1) * 60))
                    local = tz.localize(datetime.combine(local.date(), time(h, min(m, 59))))
                return local.astimezone(pytz.utc).replace(tzinfo=None)
            next_day = local.date() + timedelta(days=1)
            local = tz.localize(datetime.combine(next_day, time(0, 0)))
        return dt

    def _remaining_quota(self):
        self.ensure_one()
        return max(self.effective_daily_limit - self.sent_today, 0)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def _check_ready(self):
        for campaign in self:
            if not campaign.step_ids:
                raise UserError(_('Add at least one sequence step to "%s" before launching.', campaign.name))
            campaign._get_email_from()
            if any(step.use_ai for step in campaign.step_ids) and not self._get_service()._is_configured():
                raise UserError(_('Configure your xAI API key in Settings before launching an AI campaign.'))
            if not campaign.product_ids:
                raise UserError(_('Select at least one solution to promote in "%s".', campaign.name))
            if campaign.has_whatsapp_steps and not campaign.whatsapp_gateway_id:
                raise UserError(_('Campaign "%s" has WhatsApp steps: select a WhatsApp number (gateway).',
                                  campaign.name))

    def action_launch(self):
        self._check_ready()
        for campaign in self:
            vals = {'state': 'running'}
            if not campaign.launch_date:
                vals['launch_date'] = fields.Datetime.now()
            campaign.write(vals)
            queued = campaign.enrollment_ids.filtered(lambda e: e.state == 'queued')
            queued._activate()
            campaign.message_post(body=_('Campaign launched. %s prospect(s) activated.', len(queued)))
        return True

    def action_pause(self):
        self.write({'state': 'paused'})

    def action_resume(self):
        self._check_ready()
        self.write({'state': 'running'})

    def action_done(self):
        self.write({'state': 'done'})

    def action_reset_draft(self):
        self.write({'state': 'draft'})

    def action_run_now(self):
        """Manually process this campaign immediately (ignores the cron schedule, keeps the window)."""
        self.ensure_one()
        if self.state != 'running':
            raise UserError(_('Launch the campaign first.'))
        processed = self._process_due(ignore_window=self.env.context.get('ignore_window', False))
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'title': _('Campaign processed'),
                'message': _('%s prospect(s) processed.', processed),
                'type': 'success', 'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    def action_enroll_from_filter(self):
        self.ensure_one()
        leads = self.env['crm.lead'].search(self._get_lead_domain(), limit=5000)
        result = self._enroll_leads(leads)
        return self._enroll_notification(result)

    def action_open_enroll_wizard(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'outreach.enroll.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_campaign_id': self.id},
        }

    def _action_view(self, model, domain, name, context=None):
        return {
            'type': 'ir.actions.act_window',
            'name': name,
            'res_model': model,
            'view_mode': 'list,form',
            'domain': domain,
            'context': context or {},
        }

    def action_view_enrollments(self):
        self.ensure_one()
        return self._action_view('outreach.enrollment', [('campaign_id', '=', self.id)], _('Prospects'),
                                 {'default_campaign_id': self.id})

    def action_view_replied(self):
        self.ensure_one()
        return self._action_view('outreach.enrollment', [('campaign_id', '=', self.id), ('reply_count', '>', 0)],
                                 _('Replied Prospects'))

    def action_view_handover(self):
        self.ensure_one()
        return self._action_view('outreach.enrollment', [('campaign_id', '=', self.id), ('handover_date', '!=', False)],
                                 _('Handed Over'))

    def action_view_messages(self):
        self.ensure_one()
        return self._action_view('outreach.message', [('campaign_id', '=', self.id)], _('Messages'))

    def action_view_pending(self):
        self.ensure_one()
        return self._action_view('outreach.message', [('campaign_id', '=', self.id), ('state', '=', 'pending')],
                                 _('Awaiting Approval'))

    def action_view_leads(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('crm.crm_lead_all_leads')
        action['domain'] = [('id', 'in', self.enrollment_ids.lead_id.ids)]
        action['context'] = {}
        return action

    # ------------------------------------------------------------------
    # Enrollment
    # ------------------------------------------------------------------
    def _enroll_leads(self, leads):
        """Enroll leads into the campaign. Returns a dict with created records and skip reasons."""
        self.ensure_one()
        Enrollment = self.env['outreach.enrollment']
        Suppression = self.env['outreach.suppression']
        skipped = {}

        def skip(reason):
            skipped[reason] = skipped.get(reason, 0) + 1

        existing_leads = set(Enrollment.search([('campaign_id', '=', self.id)]).lead_id.ids)
        busy_emails = set()
        if self.skip_other_campaigns:
            busy = Enrollment.search([
                ('campaign_id', '!=', self.id),
                ('state', 'in', ('queued', 'active', 'pending_approval', 'replied', 'conversing', 'handover')),
            ])
            busy_emails = set(busy.mapped('email'))
        seen = set()
        vals_list = []
        Gateway = self.env['outreach.whatsapp.gateway']
        uses_whatsapp = self.has_whatsapp_steps
        for lead in leads:
            email = email_normalize(lead.email_from or '') or False
            wa_number = Gateway._normalize_phone(lead.phone, lead.country_id) if uses_whatsapp else ''
            if not email and not (uses_whatsapp and wa_number):
                skip(_('No valid email or phone'))
                continue
            key = email or wa_number
            if lead.id in existing_leads or key in seen:
                skip(_('Already in this campaign'))
                continue
            if (email and Suppression._is_suppressed(email)) or lead.is_blacklisted \
                    or (wa_number and Suppression._is_phone_suppressed(wa_number)):
                skip(_('Suppressed / blacklisted'))
                continue
            if lead.stage_id.is_won or not lead.active:
                skip(_('Won or archived'))
                continue
            if email and email in busy_emails:
                skip(_('In another active campaign'))
                continue
            seen.add(key)
            vals_list.append({
                'campaign_id': self.id,
                'lead_id': lead.id,
                'email': email,
                'wa_number': wa_number or False,
                'wa_status': 'unknown' if wa_number else 'none',
                'state': 'queued',
            })
        created = Enrollment.create(vals_list) if vals_list else Enrollment
        if self.state == 'running':
            created._activate()
        return {'created': created, 'skipped': skipped}

    def _enroll_notification(self, result):
        skipped = result['skipped']
        lines = [_('%s prospect(s) enrolled.', len(result['created']))]
        for reason, count in skipped.items():
            lines.append('%s: %s' % (reason, count))
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'title': _('Enrollment'),
                'message': '\n'.join(lines),
                'type': 'success' if result['created'] else 'warning',
                'sticky': bool(skipped),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    # ------------------------------------------------------------------
    # Engine
    # ------------------------------------------------------------------
    def _process_due(self, ignore_window=False, batch=25):
        """Process due enrollments of this campaign. Returns number processed."""
        self.ensure_one()
        if self.state != 'running':
            return 0
        if not ignore_window and not self._in_send_window():
            return 0
        Enrollment = self.env['outreach.enrollment']
        now = fields.Datetime.now()
        processed = 0
        # 1) conversation follow-ups (not counted in the cold quota)
        conversing = Enrollment.search([
            ('campaign_id', '=', self.id), ('state', '=', 'conversing'),
            ('next_action_date', '<=', now), ('reply_pending', '=', False),
        ], limit=batch)
        for enrollment in conversing:
            enrollment._safe_run('_run_conversation_followup')
            processed += 1
        # 2) cold sequence steps, limited by quotas
        quota = min(self._remaining_quota(), self.env['outreach.enrollment']._global_remaining_quota(), batch)
        if quota <= 0:
            return processed
        due = Enrollment.search([
            ('campaign_id', '=', self.id), ('state', '=', 'active'),
            ('next_action_date', '<=', now),
        ], order='next_action_date asc, id asc', limit=quota)
        gateway = self.whatsapp_gateway_id
        for enrollment in due:
            if enrollment._next_channel() == 'whatsapp' and gateway and not gateway._throttle_ok():
                if enrollment.wa_status == 'unknown':
                    try:
                        with self.env.cr.savepoint():
                            enrollment._ensure_wa_chat()  # lookup only, nothing is sent
                    except Exception as exc:  # noqa: BLE001
                        _logger.info('WhatsApp number check failed for enrollment %s: %s', enrollment.id, exc)
                if enrollment._next_channel() == 'whatsapp':
                    continue  # keep human-like spacing between cold WhatsApp messages
            enrollment._safe_run('_run_next_step')
            processed += 1
        return processed

    @api.model
    def _cron_process_campaigns(self):
        now = fields.Datetime.now()
        expired = self.search([('state', '=', 'running'), ('date_end', '!=', False), ('date_end', '<', now)])
        for campaign in expired:
            campaign.write({'state': 'done'})
            campaign.message_post(body=_('Campaign automatically completed (end date reached).'))
        scheduled = self.search([('state', '=', 'running')])
        for campaign in scheduled:
            if campaign.date_start and campaign.date_start > now:
                continue
            try:
                count = campaign._process_due()
            except Exception:  # noqa: BLE001
                _logger.exception('AI Outreach: failed to process campaign %s', campaign.id)
                count = 0
            self.env['outreach.enrollment']._cron_commit(count)

    @api.model
    def _cron_auto_enroll(self):
        for campaign in self.search([('state', '=', 'running'), ('auto_enroll', '=', True)]):
            leads = self.env['crm.lead'].search(
                Domain.AND([campaign._get_lead_domain(),
                            [('id', 'not in', campaign.enrollment_ids.lead_id.ids)]]), limit=500)
            if leads:
                result = campaign._enroll_leads(leads)
                if result['created']:
                    campaign.message_post(body=_('%s new lead(s) auto-enrolled.', len(result['created'])))
            self.env['outreach.enrollment']._cron_commit(1)


class OutreachCampaignStep(models.Model):
    _name = 'outreach.campaign.step'
    _description = 'AI Outreach - Sequence Step'
    _order = 'campaign_id, sequence, id'

    campaign_id = fields.Many2one('outreach.campaign', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True, default=lambda self: _('Step'))
    step_type = fields.Selection([
        ('initial', 'First Touch'),
        ('follow_up', 'Follow-up'),
        ('breakup', 'Break-up / Last Touch'),
    ], required=True, default='follow_up')
    template_id = fields.Many2one('outreach.template', string='Framework / Template', required=True,
                                  domain="[('step_type', '=', step_type)]")
    use_ai = fields.Boolean(related='template_id.use_ai')
    delay_days = fields.Integer(string='Wait (days)', default=3,
                                help='Days to wait after the previous step (0 for the first step).')
    condition = fields.Selection([
        ('always', 'Always (if no reply)'),
        ('opened', 'Only if previous email was opened'),
        ('not_opened', 'Only if previous email was NOT opened'),
    ], default='always', required=True,
        help='Open conditions need open tracking enabled; steps whose condition fails are skipped.')
    thread_mode = fields.Selection([
        ('new', 'New email (new subject)'),
        ('reply', 'Reply in same thread ("Re:")'),
    ], default='reply', required=True)
    channel = fields.Selection([('email', 'Email'), ('whatsapp', 'WhatsApp')], default='email', required=True)
    attachment_id = fields.Many2one('ir.attachment', string='WhatsApp Attachment',
                                    help='File sent with the WhatsApp message (e.g. company profile PDF). '
                                         'Needs Evolution API, or WAHA Plus (media sending).')
    product_id = fields.Many2one('outreach.product', string='Focus Solution',
                                 help='Force this step to focus on one solution (e.g. a pivot step).')
    instructions = fields.Text(string='Step Instructions', help='Extra instructions for this step only.')

    sent_count = fields.Integer(compute='_compute_stats')
    reply_count = fields.Integer(compute='_compute_stats')
    reply_rate = fields.Float(compute='_compute_stats', digits=(5, 1))

    def _compute_stats(self):
        Message = self.env['outreach.message']
        domain = [('step_id', 'in', self.ids), ('direction', '=', 'out'), ('state', '=', 'sent')]
        sent = dict(Message._read_group(domain, ['step_id'], ['__count']))
        replied = dict(Message._read_group(domain + [('got_reply', '=', True)], ['step_id'], ['__count']))
        for step in self:
            step.sent_count = sent.get(step, 0)
            step.reply_count = replied.get(step, 0)
            step.reply_rate = (step.reply_count / step.sent_count * 100) if step.sent_count else 0

    def _next_step(self):
        self.ensure_one()
        steps = self.campaign_id.step_ids.sorted(lambda s: (s.sequence, s.id))
        index = list(steps).index(self)
        return steps[index + 1] if index + 1 < len(steps) else self.browse()
