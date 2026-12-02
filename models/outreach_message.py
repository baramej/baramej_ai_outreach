# -*- coding: utf-8 -*-
import logging
import re
import uuid
from urllib.parse import quote

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import email_normalize, html2plaintext

from .outreach_enrollment import INTENTS
from .outreach_tools import (html_links_tracked, is_arabic, linkify, sign, spam_score, text_to_html,
                             wrap_email_html)

_logger = logging.getLogger(__name__)

SUBJECT_PREFIX_RE = re.compile(r'^\s*((re|fw|fwd|aw|sv|رد)\s*:\s*)+', re.IGNORECASE)


class OutreachMessage(models.Model):
    _name = 'outreach.message'
    _description = 'AI Outreach - Message'
    _order = 'create_date desc, id desc'
    _rec_name = 'subject'

    enrollment_id = fields.Many2one('outreach.enrollment', required=True, ondelete='cascade', index=True)
    campaign_id = fields.Many2one(related='enrollment_id.campaign_id', store=True, index=True)
    lead_id = fields.Many2one(related='enrollment_id.lead_id', store=True, index=True)
    contact = fields.Char(related='enrollment_id.display_name', string='Prospect')
    email = fields.Char(related='enrollment_id.email')
    direction = fields.Selection([('out', 'Outgoing'), ('in', 'Incoming')], required=True, index=True)
    channel = fields.Selection([('email', 'Email'), ('whatsapp', 'WhatsApp')], default='email', required=True,
                               index=True)
    wa_gateway_id = fields.Many2one('outreach.whatsapp.gateway', string='WhatsApp Gateway', ondelete='set null',
                                    index=True, readonly=True)
    wa_message_id = fields.Char(string='WhatsApp Message ID', index=True, readonly=True, copy=False)
    wa_message_key = fields.Char(index=True, readonly=True, copy=False,
                                 help='Last segment of the WhatsApp id, used to match delivery receipts.')
    wa_chat_id = fields.Char(readonly=True)
    wa_ack = fields.Selection([
        ('error', 'Error'), ('pending', 'Pending'), ('server', 'Sent'), ('device', 'Delivered'),
        ('read', 'Read'), ('played', 'Played'),
    ], string='WhatsApp Status', readonly=True)
    wa_media_kind = fields.Char(string='Media', readonly=True)
    attachment_id = fields.Many2one('ir.attachment', string='Attachment', ondelete='set null')
    kind = fields.Selection([
        ('outreach', 'Sequence Email'),
        ('followup', 'Conversation Follow-up'),
        ('ai_reply', 'AI Reply'),
        ('manual', 'Manual Email'),
        ('inbound', 'Prospect Reply'),
    ], required=True, default='outreach', index=True)
    state = fields.Selection([
        ('draft', 'Draft / Suggestion'),
        ('pending', 'Awaiting Approval'),
        ('sent', 'Sent'),
        ('failed', 'Failed'),
        ('rejected', 'Rejected'),
        ('cancelled', 'Cancelled'),
        ('received', 'Received'),
    ], default='draft', required=True, index=True)
    step_id = fields.Many2one('outreach.campaign.step', ondelete='set null')
    template_id = fields.Many2one('outreach.template', ondelete='set null')
    product_id = fields.Many2one('outreach.product', string='Solution Pitched', ondelete='set null')
    parent_id = fields.Many2one('outreach.message', string='In Reply To', ondelete='set null')

    subject = fields.Char()
    subject_base = fields.Char(compute='_compute_subject_base')
    body_text = fields.Text(string='Body (plain text)')
    body_html = fields.Html(string='Body', sanitize=True, compute='_compute_body_html', store=True, readonly=False)
    is_thread_reply = fields.Boolean()
    variant = fields.Selection([('A', 'A'), ('B', 'B')], string='A/B Variant')

    sent_date = fields.Datetime(index=True, readonly=True)
    mail_mail_id = fields.Many2one('mail.mail', string='Outgoing Mail', ondelete='set null', readonly=True)
    mail_message_id = fields.Many2one('mail.message', string='Chatter Message', ondelete='set null', readonly=True,
                                      index=True)
    message_id_header = fields.Char(string='Message-Id', readonly=True)
    failure_reason = fields.Text(readonly=True)
    got_reply = fields.Boolean(readonly=True, index=True)
    processed = fields.Boolean(default=True, index=True, readonly=True,
                               help='For incoming messages: taken into account by the reply job.')
    response_seconds = fields.Integer(string='AI Response Time (s)', readonly=True, aggregator='avg',
                                      help='Seconds between the prospect\'s message and our answer being sent.')

    ai_generated = fields.Boolean(readonly=True)
    ai_model = fields.Char(readonly=True)
    ai_tokens = fields.Integer(readonly=True)
    ai_cost = fields.Float(digits=(12, 6), readonly=True, aggregator='sum')
    ai_summary = fields.Text(string='AI Notes', readonly=True)
    intent = fields.Selection(INTENTS, readonly=True, index=True)
    sentiment = fields.Selection([('positive', 'Positive'), ('neutral', 'Neutral'), ('negative', 'Negative')],
                                 readonly=True)
    confidence = fields.Float(digits=(3, 2), readonly=True)
    needs_human = fields.Boolean(readonly=True)

    spam_score = fields.Integer(compute='_compute_spam', store=True)
    spam_flags = fields.Text(compute='_compute_spam', store=True)
    word_count = fields.Integer(compute='_compute_spam', store=True)

    token = fields.Char(default=lambda self: uuid.uuid4().hex, required=True, copy=False, index=True, readonly=True)
    open_count = fields.Integer(readonly=True)
    first_open_date = fields.Datetime(readonly=True)
    click_count = fields.Integer(readonly=True)
    first_click_date = fields.Datetime(readonly=True)

    @api.depends('subject')
    def _compute_subject_base(self):
        for msg in self:
            msg.subject_base = SUBJECT_PREFIX_RE.sub('', msg.subject or '').strip()

    @api.depends('body_text')
    def _compute_body_html(self):
        for msg in self:
            if msg.direction == 'in' or not msg.body_text:
                msg.body_html = msg.body_html
                continue
            msg.body_html = Markup(linkify(text_to_html(msg.body_text)))

    @api.depends('subject', 'body_text', 'body_html', 'direction')
    def _compute_spam(self):
        for msg in self:
            if msg.direction != 'out':
                msg.spam_score, msg.spam_flags, msg.word_count = 0, False, len((msg.body_text or '').split())
                continue
            text = msg.body_text or html2plaintext(msg.body_html or '')
            score, flags = spam_score('' if msg.channel == 'whatsapp' else msg.subject, text)
            msg.spam_score = score
            msg.spam_flags = '\n'.join(flags) or False
            msg.word_count = len(text.split())

    # ------------------------------------------------------------------
    # Sending
    # ------------------------------------------------------------------
    def _final_subject(self):
        self.ensure_one()
        if self.is_thread_reply and self.subject_base:
            return 'Re: %s' % self.subject_base
        return self.subject or self.campaign_id.name

    def _thread_references(self):
        """Message-Ids of the conversation for In-Reply-To / References headers."""
        self.ensure_one()
        refs = []
        node = self.parent_id
        guard = 0
        while node and guard < 20:
            mid = node.message_id_header or node.mail_message_id.message_id
            if mid:
                refs.insert(0, mid)
            node = node.parent_id
            guard += 1
        return refs

    def _tracking_secret(self):
        return self.env['ir.config_parameter'].sudo().get_param('database.secret', '')

    def _prepare_body(self, for_chatter=False):
        self.ensure_one()
        campaign = self.campaign_id
        enrollment = self.enrollment_id
        base_url = campaign.get_base_url()
        body = self.body_html or text_to_html(self.body_text)
        rtl = is_arabic(self.body_text or html2plaintext(body or ''))
        footer = ''
        unsubscribe_url = '%s/outreach/unsubscribe/%s' % (base_url, enrollment.token)
        footer_tpl = self.env['outreach.ai.service']._param('unsubscribe_footer', '') or \
            _('If this is not relevant for you, simply reply "no thanks" or <a href="{unsubscribe_url}" '
              'style="color:#8a94a6;">unsubscribe</a>.')
        if self.kind in ('outreach', 'followup'):
            footer = Markup(footer_tpl.replace('{unsubscribe_url}', unsubscribe_url))
        html = wrap_email_html(body, campaign._get_signature(), footer, rtl=rtl)
        if for_chatter:
            return html
        secret = self._tracking_secret()
        if campaign.track_clicks:
            def make_url(original):
                if '/outreach/unsubscribe/' in original:
                    return original
                return '%s/outreach/c/%s?u=%s&s=%s' % (base_url, self.token, quote(original, safe=''),
                                                       sign(secret, self.token + original))
            html = Markup(html_links_tracked(html, make_url))
        if campaign.track_opens:
            html = Markup(html) + Markup(
                '<img src="%s/outreach/o/%s.gif" width="1" height="1" alt="" '
                'style="display:block;border:0;width:1px;height:1px;"/>') % (base_url, self.token)
        return html

    def _send(self):
        """Send this outgoing message as a real email threaded on the CRM lead."""
        for msg in self:
            if msg.direction != 'out':
                raise UserError(_('Only outgoing messages can be sent.'))
            if msg.state == 'sent':
                continue
            enrollment = msg.enrollment_id
            campaign = msg.campaign_id
            lead = msg.lead_id
            if msg.kind != 'manual' and enrollment._is_contact_suppressed():
                msg.write({'state': 'cancelled', 'failure_reason': _('Recipient is on the suppression list.')})
                continue
            if msg.channel == 'whatsapp':
                msg._send_whatsapp()
                continue
            if not enrollment.email:
                msg.write({'state': 'failed', 'failure_reason': _('The prospect has no email address.')})
                raise UserError(_('The prospect has no email address.'))
            email_from = campaign._get_email_from()
            reply_to = campaign.reply_to or lead._notify_get_reply_to(default=email_from).get(lead.id) or email_from
            unsubscribe_url = '%s/outreach/unsubscribe/%s' % (campaign.get_base_url(), enrollment.token)
            headers = {
                'List-Unsubscribe': '<%s>' % unsubscribe_url,
                'List-Unsubscribe-Post': 'List-Unsubscribe=One-Click',
                'X-Outreach-Token': msg.token,
            }
            refs = msg._thread_references()
            if refs:
                headers['In-Reply-To'] = refs[-1]
            recipient_name = (enrollment.contact_name or '').replace('"', '')
            email_to = '"%s" <%s>' % (recipient_name, enrollment.email) if recipient_name else enrollment.email
            mail = self.env['mail.mail'].sudo().create({
                'subject': msg._final_subject(),
                'body': msg._prepare_body(for_chatter=True),
                'body_html': msg._prepare_body(),
                'email_from': email_from,
                'reply_to': reply_to,
                'email_to': email_to,
                'author_id': campaign._get_sender_partner().id,
                'model': 'crm.lead',
                'res_id': lead.id,
                'message_type': 'email_outgoing',
                'subtype_id': self.env.ref('mail.mt_note').id,
                'mail_server_id': campaign.mail_server_id.id,
                'headers': repr(headers),
                'references': ' '.join(refs) if refs else False,
                'auto_delete': False,
                'is_notification': False,
            })
            mail.send(raise_exception=False)
            if mail.state == 'exception':
                msg.write({
                    'state': 'failed', 'mail_mail_id': mail.id, 'mail_message_id': mail.mail_message_id.id,
                    'failure_reason': mail.failure_reason or _('Unknown mail server error'),
                })
                raise UserError(_('Email could not be sent: %s', mail.failure_reason or _('mail server error')))
            msg._set_response_time()
            msg.write({
                'state': 'sent',
                'sent_date': fields.Datetime.now(),
                'mail_mail_id': mail.id,
                'mail_message_id': mail.mail_message_id.id,
                'message_id_header': mail.message_id,
                'subject': msg._final_subject(),
                'failure_reason': False,
            })
            enrollment._add_score('sent')
        return True

    def _send_whatsapp(self):
        self.ensure_one()
        enrollment = self.enrollment_id
        gateway = self.campaign_id.whatsapp_gateway_id
        if not gateway:
            raise UserError(_('No WhatsApp gateway selected on campaign "%s".', self.campaign_id.name))
        if not enrollment._ensure_wa_chat():
            self.write({'state': 'failed', 'failure_reason': _('The prospect is not reachable on WhatsApp.')})
            raise UserError(_('The prospect is not reachable on WhatsApp.'))
        gateway._check_ready()
        chat_id = enrollment.wa_chat_id
        text = (self.body_text or html2plaintext(self.body_html or '')).strip()
        is_cold = self.kind in ('outreach', 'followup')
        first_contact = is_cold and not enrollment.message_ids_outreach.filtered(
            lambda m: m.channel == 'whatsapp' and m.state in ('sent', 'received') and m.id != self.id)
        optout = self.env['outreach.ai.service']._param('wa_optout_line', '') or ''
        if first_contact and self.kind == 'outreach' and optout:
            text = '%s\n\n%s' % (text, optout)
        if not is_cold:
            gateway._send_seen(chat_id)
        try:
            wa_id = gateway._send_text(chat_id, text, quick=not is_cold)
            if self.attachment_id:
                gateway._send_file(chat_id, self.attachment_id)
        except UserError as exc:
            self.write({'state': 'failed', 'failure_reason': str(exc), 'wa_gateway_id': gateway.id})
            raise
        self.write({
            'state': 'sent', 'sent_date': fields.Datetime.now(), 'wa_gateway_id': gateway.id,
            'wa_message_id': wa_id or False, 'wa_message_key': (wa_id or '').split('_')[-1] or False,
            'wa_chat_id': chat_id, 'wa_ack': 'server', 'body_text': text, 'failure_reason': False,
        })
        self._set_response_time()
        if is_cold:
            gateway._after_cold_send()
        self.lead_id.message_post(
            body=Markup('<p><b>%s</b></p><p>%s</p>') % (
                _('WhatsApp sent to +%s', enrollment.wa_number or ''), Markup('<br/>').join(text.split('\n'))),
            subtype_xmlid='mail.mt_note')
        enrollment._add_score('sent')
        return True

    def _set_response_time(self):
        for msg in self:
            parent = msg.parent_id
            if msg.kind == 'ai_reply' and parent and parent.direction == 'in' and parent.create_date:
                msg.response_seconds = int((fields.Datetime.now() - parent.create_date).total_seconds())

    @api.model
    def _register_wa_ack(self, wa_id, ack):
        if not wa_id:
            return
        key = str(wa_id).split('_')[-1]
        msg = self.sudo().search(['|', ('wa_message_id', '=', wa_id), ('wa_message_key', '=', key)], limit=1)
        if not msg:
            return
        mapping = {-1: 'error', 0: 'pending', 1: 'server', 2: 'device', 3: 'read', 4: 'played'}
        try:
            value = mapping.get(int(ack))
        except (TypeError, ValueError):
            value = None
        if not value:
            return
        order = ['error', 'pending', 'server', 'device', 'read', 'played']
        if msg.wa_ack and value != 'error' and order.index(value) <= order.index(msg.wa_ack):
            return
        msg.wa_ack = value
        if value in ('read', 'played') and not msg.open_count:
            msg._register_open()

    # ------------------------------------------------------------------
    # Tracking (called by controllers, sudo)
    # ------------------------------------------------------------------
    def _register_open(self):
        for msg in self:
            vals = {'open_count': msg.open_count + 1}
            if not msg.first_open_date:
                vals['first_open_date'] = fields.Datetime.now()
                msg.enrollment_id._add_score('open')
            msg.write(vals)

    def _register_click(self):
        for msg in self:
            vals = {'click_count': msg.click_count + 1}
            if not msg.first_click_date:
                vals['first_click_date'] = fields.Datetime.now()
                msg.enrollment_id._add_score('click')
            if not msg.open_count:
                vals['open_count'] = 1
                vals['first_open_date'] = fields.Datetime.now()
            msg.write(vals)

    # ------------------------------------------------------------------
    # Approval workflow
    # ------------------------------------------------------------------
    def action_approve(self):
        """Approve & send (works on several selected messages)."""
        sent = 0
        for msg in self.filtered(lambda m: m.state in ('pending', 'draft', 'failed') and m.direction == 'out'):
            enrollment = msg.enrollment_id
            msg._send()
            sent += 1
            if msg.kind == 'outreach' and msg.step_id and enrollment.state in ('pending_approval', 'active', 'error'):
                enrollment._advance(msg.step_id)
            elif msg.kind == 'ai_reply':
                enrollment.ai_reply_count += 1
                if enrollment.state in ('pending_approval', 'replied', 'conversing'):
                    days = self.env['outreach.ai.service']._param_int('conversation_followup_days', 3) or 3
                    enrollment.write({
                        'state': 'conversing',
                        'next_action_date': enrollment.campaign_id._next_send_slot(
                            fields.Datetime.add(fields.Datetime.now(), days=days)),
                    })
            elif msg.kind == 'followup' and enrollment.state == 'pending_approval':
                days = self.env['outreach.ai.service']._param_int('conversation_followup_days', 3) or 3
                enrollment.write({'state': 'conversing', 'next_action_date': enrollment.campaign_id._next_send_slot(
                    fields.Datetime.add(fields.Datetime.now(), days=days))})
        if len(self) > 1 or self.env.context.get('notify'):
            return {
                'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'message': _('%s email(s) sent.', sent), 'type': 'success',
                           'next': {'type': 'ir.actions.act_window_close'}},
            }
        return True

    def action_reject(self):
        for msg in self.filtered(lambda m: m.state in ('pending', 'draft')):
            msg.state = 'rejected'
            enrollment = msg.enrollment_id
            if enrollment.state == 'pending_approval':
                if msg.kind == 'outreach' and msg.step_id:
                    # skip this step and continue the sequence
                    enrollment._advance(msg.step_id)
                    enrollment.steps_done = max(enrollment.steps_done - 1, 0)
                else:
                    enrollment.write({'state': 'conversing', 'next_action_date': fields.Datetime.add(
                        fields.Datetime.now(), days=3)})
        return True

    def action_regenerate(self):
        for msg in self.filtered(lambda m: m.state in ('pending', 'draft', 'failed') and m.kind == 'outreach'
                                 and m.step_id):
            generated = msg.enrollment_id._generate_outreach(msg.step_id)
            msg.write({
                'subject': generated['subject'], 'body_text': generated['body'], 'variant': generated['variant'],
                'product_id': generated['product'].id if generated['product'] else False,
                **generated['ai_vals'],
            })
        return True

    def action_send_now(self):
        return self.with_context(notify=True).action_approve()

    def action_open_lead(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'crm.lead', 'res_id': self.lead_id.id,
                'view_mode': 'form'}

    def action_open_enrollment(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'outreach.enrollment',
                'res_id': self.enrollment_id.id, 'view_mode': 'form'}

    @api.model
    def _find_by_token(self, token):
        if not token or not re.fullmatch(r'[0-9a-f]{32}', token):
            return self.browse()
        return self.sudo().search([('token', '=', token)], limit=1)

    @api.model
    def _normalize_email(self, value):
        return email_normalize(value or '')
