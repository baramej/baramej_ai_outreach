# -*- coding: utf-8 -*-
"""WhatsApp Web gateway connector.

Two self-hosted engines are supported, chosen per gateway:
* WAHA (WhatsApp HTTP API) - this file
* Evolution API v2 - see outreach_whatsapp_evolution.py (overrides the same methods)
"""
import base64
import logging
import random
import re
import time
import uuid
from datetime import timedelta

import requests

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

WEBHOOK_EVENTS = ['message', 'message.any', 'message.ack', 'session.status']


class WhatsAppNotAvailable(UserError):
    """The prospect cannot be reached on WhatsApp (no number / not registered)."""


def digits_only(value):
    return re.sub(r'\D', '', value or '')


class OutreachWhatsappGateway(models.Model):
    _name = 'outreach.whatsapp.gateway'
    _description = 'AI Outreach - WhatsApp Gateway'
    _inherit = ['mail.thread']
    _order = 'sequence, id'

    name = fields.Char(required=True, default=lambda self: _('Baramej WhatsApp'))
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    provider = fields.Selection([
        ('waha', 'WAHA (WhatsApp HTTP API)'),
        ('evolution', 'Evolution API v2'),
    ], string='Gateway Engine', required=True, default='waha', tracking=True,
        help='WAHA Core is free but text-only (media needs WAHA Plus). '
             'Evolution API is free and sends/receives files, images and voice notes.')
    base_url = fields.Char(string='Server URL', required=True, default='http://localhost:3000',
                           help='URL of your WAHA / Evolution server as reachable FROM Odoo, e.g. https://wa.baramej.com')
    api_key = fields.Char(string='API Key', groups='baramej_ai_outreach.group_outreach_manager',
                          help='WAHA: value of WAHA_API_KEY (sent as X-Api-Key). '
                               'Evolution: AUTHENTICATION_API_KEY of the server (sent as apikey).')
    session = fields.Char(string='Session / Instance', required=True, default='default',
                          help='WAHA: session name (Core supports only "default"). '
                               'Evolution: instance name, created automatically on "Connect".')
    webhook_token = fields.Char(default=lambda self: uuid.uuid4().hex, required=True, copy=False, readonly=True,
                                groups='baramej_ai_outreach.group_outreach_manager')
    webhook_secret = fields.Char(string='Webhook Secret', default=lambda self: uuid.uuid4().hex, copy=False,
                                 groups='baramej_ai_outreach.group_outreach_manager',
                                 help='WAHA signs every webhook with HMAC-SHA512 using this key; Evolution sends it as the X-Outreach-Secret header.')
    odoo_public_url = fields.Char(string='Odoo URL for the WhatsApp server',
                                  help='URL of Odoo as reachable FROM the WAHA / Evolution server. Defaults to web.base.url.')
    webhook_url = fields.Char(compute='_compute_webhook_url', groups='baramej_ai_outreach.group_outreach_manager')

    status = fields.Selection([
        ('unknown', 'Unknown'),
        ('STOPPED', 'Stopped'),
        ('STARTING', 'Starting'),
        ('SCAN_QR_CODE', 'Scan QR Code'),
        ('PASSKEY_REQUIRED', 'Passkey Required'),
        ('PASSKEY_CONFIRMATION_REQUIRED', 'Passkey Confirmation Required'),
        ('WORKING', 'Connected'),
        ('FAILED', 'Failed'),
    ], default='unknown', readonly=True, tracking=True, string='Status')
    status_date = fields.Datetime(readonly=True)
    me_id = fields.Char(string='Connected Number', readonly=True)
    me_name = fields.Char(string='Profile Name', readonly=True)
    engine = fields.Char(string='Engine Detail', readonly=True)
    tier = fields.Char(readonly=True, help='CORE (free, 1 session, text) or PLUS (media, many sessions).')
    qr_image = fields.Binary(string='QR Code', readonly=True, attachment=False)
    qr_date = fields.Datetime(readonly=True)
    last_error = fields.Text(readonly=True)

    daily_limit = fields.Integer(string='New Messages / Day', default=30,
                                 help='Maximum sequence (cold) WhatsApp messages per day for this number. '
                                      'Replies to prospects are not limited.')
    min_delay = fields.Integer(string='Min Gap (s)', default=90, help='Minimum seconds between two cold messages.')
    max_delay = fields.Integer(string='Max Gap (s)', default=240, help='Maximum seconds between two cold messages.')
    simulate_typing = fields.Boolean(default=True, help='Show "typing..." for a few seconds before each message.')
    next_send_after = fields.Datetime(readonly=True, copy=False)
    sent_today = fields.Integer(compute='_compute_sent_today')
    can_send_files = fields.Boolean(string='Send Files', default=False,
                                    help='WAHA Core cannot send media: enable only with WAHA Plus. '
                                         'Always available with Evolution API.')

    _session_uniq = models.Constraint('UNIQUE(base_url, session)', 'This session / instance is already configured.')

    @api.onchange('provider')
    def _onchange_provider(self):
        for gw in self:
            if gw.provider == 'evolution':
                gw.can_send_files = True
                if gw.base_url in (False, '', 'http://localhost:3000'):
                    gw.base_url = 'http://localhost:8080'
                if gw.session == 'default':
                    gw.session = 'baramej'
            elif gw.base_url == 'http://localhost:8080':
                gw.base_url = 'http://localhost:3000'

    def _files_supported(self):
        self.ensure_one()
        return self.provider == 'evolution' or self.can_send_files

    # ------------------------------------------------------------------
    @api.depends('webhook_token', 'odoo_public_url')
    def _compute_webhook_url(self):
        base = self.env['ir.config_parameter'].sudo().get_param('web.base.url', '')
        for gw in self:
            root = (gw.odoo_public_url or base or '').rstrip('/')
            gw.webhook_url = '%s/outreach/whatsapp/webhook/%s' % (root, gw.sudo().webhook_token)

    def _compute_sent_today(self):
        today_start = fields.Datetime.to_datetime(fields.Date.context_today(self))
        data = dict(self.env['outreach.message']._read_group([
            ('wa_gateway_id', 'in', self.ids), ('direction', '=', 'out'), ('state', '=', 'sent'),
            ('kind', 'in', ('outreach', 'followup')), ('sent_date', '>=', today_start)],
            ['wa_gateway_id'], ['__count']))
        for gw in self:
            gw.sent_today = data.get(gw, 0)

    @api.model
    def _get_default(self):
        return self.search([('active', '=', True)], limit=1)

    # ------------------------------------------------------------------
    # Low level HTTP
    # ------------------------------------------------------------------
    def _api(self, method, path, json=None, params=None, timeout=30, raw=False, accept=None):
        self.ensure_one()
        gw = self.sudo()
        url = '%s%s' % (gw.base_url.rstrip('/'), path)
        headers = dict(gw._auth_headers(), Accept=accept or 'application/json')
        try:
            resp = requests.request(method, url, json=json, params=params, headers=headers, timeout=timeout)
        except requests.exceptions.RequestException as exc:
            raise UserError(_('Cannot reach the WhatsApp gateway at %(url)s: %(err)s', url=gw.base_url, err=exc)) from exc
        if resp.status_code == 401:
            raise UserError(_('WhatsApp gateway refused the API key (HTTP 401). Check the API Key on the gateway.'))
        if resp.status_code >= 400:
            raise UserError(_('WhatsApp gateway error HTTP %(code)s on %(path)s: %(body)s',
                              code=resp.status_code, path=path, body=(resp.text or '')[:500]))
        if raw:
            return resp
        if not resp.content:
            return {}
        try:
            return resp.json()
        except ValueError:
            return {'raw': resp.text}

    def _auth_headers(self):
        gw = self.sudo()
        if gw.provider == 'evolution':
            return {'apikey': gw.api_key or ''}
        return {'X-Api-Key': gw.api_key or ''}

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------
    def _session_config(self):
        self.ensure_one()
        gw = self.sudo()
        return {
            'metadata': {'odoo.gateway': str(gw.id)},
            'webhooks': [{
                'url': gw.webhook_url,
                'events': WEBHOOK_EVENTS,
                'hmac': {'key': gw.webhook_secret} if gw.webhook_secret else None,
                'retries': {'policy': 'exponential', 'delaySeconds': 2, 'attempts': 6},
            }],
        }

    @staticmethod
    def _engine_name(value):
        if isinstance(value, dict):
            return value.get('engine') or value.get('name') or ''
        return value or ''

    def _update_from_info(self, info):
        self.ensure_one()
        me = info.get('me') or {}
        vals = {
            'status': info.get('status') if info.get('status') in dict(self._fields['status'].selection) else 'unknown',
            'status_date': fields.Datetime.now(),
            'engine': self._engine_name(info.get('engine')) or self.engine,
            'last_error': False,
        }
        if me:
            vals.update({'me_id': me.get('id'), 'me_name': me.get('pushName')})
        if vals['status'] == 'WORKING':
            vals.update({'qr_image': False})
        self.write(vals)

    def action_refresh_status(self):
        for gw in self:
            try:
                info = gw._api('GET', '/api/sessions/%s' % gw.session)
                gw._update_from_info(info)
                version = gw._api('GET', '/api/version') if not gw.tier else {}
                if version.get('tier'):
                    gw.tier = version['tier']
                    gw.engine = gw._engine_name(version.get('engine')) or gw.engine
            except UserError as exc:
                gw.write({'last_error': str(exc), 'status': 'unknown', 'status_date': fields.Datetime.now()})
                if len(self) == 1 and not self.env.context.get('silent'):
                    raise
        return True

    def action_start(self):
        """Create (or update) the WAHA session with our webhook and start it."""
        self.ensure_one()
        config = self._session_config()
        exists = True
        try:
            self._api('GET', '/api/sessions/%s' % self.session)
        except UserError as exc:
            if '404' not in str(exc):
                raise
            exists = False
        if exists:
            self._api('PUT', '/api/sessions/%s' % self.session, json={'name': self.session, 'config': config})
            self._api('POST', '/api/sessions/%s/start' % self.session)
        else:
            self._api('POST', '/api/sessions', json={'name': self.session, 'start': True, 'config': config})
        time.sleep(2)
        self.with_context(silent=True).action_refresh_status()
        if self.status in ('SCAN_QR_CODE', 'STARTING'):
            return self.action_get_qr()
        return self._notify(_('Session "%(s)s" status: %(st)s', s=self.session,
                              st=dict(self._fields['status'].selection).get(self.status)))

    def action_get_qr(self):
        self.ensure_one()
        resp = self._api('GET', '/api/%s/auth/qr' % self.session, raw=True, accept='image/png')
        content_type = resp.headers.get('Content-Type', '')
        if 'json' in content_type:
            data = resp.json()
            image = data.get('data') or ''
        else:
            image = base64.b64encode(resp.content).decode()
        self.write({'qr_image': image, 'qr_date': fields.Datetime.now(), 'status': 'SCAN_QR_CODE'})
        return {'type': 'ir.actions.client', 'tag': 'soft_reload'}

    def action_logout(self):
        self.ensure_one()
        self._api('POST', '/api/sessions/%s/logout' % self.session)
        self.write({'status': 'STOPPED', 'me_id': False, 'me_name': False, 'qr_image': False})
        return True

    def action_stop(self):
        self.ensure_one()
        self._api('POST', '/api/sessions/%s/stop' % self.session)
        self.with_context(silent=True).action_refresh_status()
        return True

    def action_send_test(self):
        self.ensure_one()
        number = self.env.user.partner_id.phone
        if not number:
            raise UserError(_('Add a phone number on your user profile to receive the test message.'))
        chat = self._resolve_chat(number)
        self._send_text(chat['chat_id'], _('Test from Odoo AI Outreach - the WhatsApp gateway is working.'))
        return self._notify(_('Test message sent to %s.', number))

    def _notify(self, message, kind='success'):
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'message': message, 'type': kind, 'sticky': False,
                           'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}}}

    @api.model
    def _cron_health_check(self):
        for gw in self.search([('active', '=', True), ('provider', '=', 'waha')]):
            previous = gw.status
            gw.with_context(silent=True).action_refresh_status()
            if gw.status == 'STOPPED':
                try:
                    gw._api('POST', '/api/sessions/%s/start' % gw.session)
                except UserError as exc:
                    gw.last_error = str(exc)
            if previous == 'WORKING' and gw.status not in ('WORKING', 'STARTING'):
                gw._alert_disconnected()
            self.env['outreach.enrollment']._cron_commit(1)

    def _alert_disconnected(self):
        self.ensure_one()
        group = self.env.ref('baramej_ai_outreach.group_outreach_manager', raise_if_not_found=False)
        partners = group.all_user_ids.filtered(lambda u: not u.share).partner_id if group else self.env['res.partner']
        self.message_post(
            body=_('WhatsApp gateway disconnected (status: %s). Open the gateway and scan the QR code again.',
                   dict(self._fields['status'].selection).get(self.status)),
            partner_ids=partners.ids, subtype_xmlid='mail.mt_comment')

    # ------------------------------------------------------------------
    # Numbers
    # ------------------------------------------------------------------
    @api.model
    def _normalize_phone(self, number, country=None):
        """Return international digits without '+' (e.g. 96891234567) or ''."""
        raw = (number or '').strip()
        if not raw:
            return ''
        has_plus = raw.startswith('+')
        digits = digits_only(raw)
        if digits.startswith('00'):
            return digits[2:]
        if has_plus:
            return digits
        default_cc = self.env['outreach.ai.service']._param('wa_default_country_code', '968') or '968'
        cc = str(country.phone_code) if country and country.phone_code else default_cc
        digits = digits.lstrip('0')
        if digits.startswith(cc) and len(digits) > 9:
            return digits
        return cc + digits if digits else ''

    def _resolve_chat(self, number):
        """Check that the number uses WhatsApp. Returns dict(chat_id, lid, pn_digits)."""
        self.ensure_one()
        digits = digits_only(number)
        if not digits:
            raise WhatsAppNotAvailable(_('No phone number.'))
        data = self._api('GET', '/api/contacts/check-exists', params={'phone': digits, 'session': self.session})
        if not data.get('numberExists'):
            raise WhatsAppNotAvailable(_('+%s is not registered on WhatsApp.', digits))
        chat_id = data.get('chatId') or '%s@c.us' % digits
        pn = data.get('pn') or ''
        return {
            'chat_id': chat_id,
            'lid': chat_id if chat_id.endswith('@lid') else False,
            'pn_digits': digits_only(pn.split('@')[0]) if pn else digits,
        }

    def _lid_to_digits(self, lid):
        self.ensure_one()
        try:
            data = self._api('GET', '/api/%s/lids/%s' % (self.session, lid.replace('@', '%40')))
        except UserError:
            return ''
        pn = data.get('pn') or ''
        return digits_only(pn.split('@')[0]) if pn else ''

    # ------------------------------------------------------------------
    # Sending
    # ------------------------------------------------------------------
    def _check_ready(self):
        self.ensure_one()
        if self.status != 'WORKING':
            self.with_context(silent=True).action_refresh_status()
        if self.status != 'WORKING':
            raise UserError(_('WhatsApp gateway "%(name)s" is not connected (status: %(st)s).',
                              name=self.name, st=self.status))

    def _throttle_ok(self):
        self.ensure_one()
        if self.next_send_after and self.next_send_after > fields.Datetime.now():
            return False
        return not self.daily_limit or self.sent_today < self.daily_limit

    def _after_cold_send(self):
        self.ensure_one()
        delay = random.randint(max(self.min_delay, 5), max(self.max_delay, self.min_delay, 5))
        self.next_send_after = fields.Datetime.now() + timedelta(seconds=delay)

    def _start_typing(self, chat_id):
        if not self.simulate_typing or self.env.context.get('no_typing'):
            return
        try:
            self._api('POST', '/api/startTyping', json={'session': self.session, 'chatId': chat_id}, timeout=10)
        except UserError as exc:
            _logger.info('startTyping failed: %s', exc)

    def _typing_keepalive(self, chat_id, interval=6, max_seconds=150):
        """Renew the 'typing...' indicator every few seconds while the AI works (WhatsApp drops it after
        ~20 s). Runs in a small background thread that only talks to WAHA (no database access).
        Returns a threading.Event - set() it to stop."""
        if not self.simulate_typing or self.env.context.get('no_typing'):
            return None
        import threading
        gw = self.sudo()
        url = '%s/api/startTyping' % gw.base_url.rstrip('/')
        headers = dict(gw._auth_headers(), Accept='application/json')
        payload = {'session': gw.session, 'chatId': chat_id}
        stop = threading.Event()

        def renew():
            elapsed = 0
            while not stop.wait(interval) and elapsed < max_seconds:
                elapsed += interval
                try:
                    requests.post(url, json=payload, headers=headers, timeout=5)
                except requests.exceptions.RequestException:
                    pass

        threading.Thread(target=renew, name='wa-typing-keepalive', daemon=True).start()
        return stop

    def _stop_typing(self, chat_id):
        if not self.simulate_typing or self.env.context.get('no_typing'):
            return
        try:
            self._api('POST', '/api/stopTyping', json={'session': self.session, 'chatId': chat_id}, timeout=10)
        except UserError as exc:
            _logger.info('stopTyping failed: %s', exc)

    def _typing(self, chat_id, text, quick=False):
        if not self.simulate_typing or self.env.context.get('no_typing') or self.env.context.get('typing_started'):
            return
        try:
            self._api('POST', '/api/startTyping', json={'session': self.session, 'chatId': chat_id}, timeout=10)
            pause = min(1 + len(text or '') / 120.0, 3) if quick else min(2 + len(text or '') / 60.0, 7)
            time.sleep(pause)
            self._api('POST', '/api/stopTyping', json={'session': self.session, 'chatId': chat_id}, timeout=10)
        except UserError as exc:
            _logger.info('Typing indicator failed: %s', exc)

    def _send_seen(self, chat_id, message_ids=None):
        try:
            self._api('POST', '/api/sendSeen', json={'session': self.session, 'chatId': chat_id}, timeout=10)
        except UserError as exc:
            _logger.info('sendSeen failed: %s', exc)

    @staticmethod
    def _extract_id(data):
        if not isinstance(data, dict):
            return False
        value = data.get('id')
        if isinstance(value, dict):
            return value.get('_serialized') or value.get('id')
        if value:
            return value
        key = (data.get('_data') or {}).get('id') or (data.get('key') or {})
        if isinstance(key, dict):
            return key.get('_serialized') or key.get('id')
        return key or False

    def _send_text(self, chat_id, text, quick=False):
        self.ensure_one()
        self._typing(chat_id, text, quick=quick)
        data = self._api('POST', '/api/sendText', json={
            'session': self.session, 'chatId': chat_id, 'text': text, 'linkPreview': True,
        })
        return self._extract_id(data)

    def _send_file(self, chat_id, attachment, caption=''):
        self.ensure_one()
        if not self._files_supported():
            return False
        data = self._api('POST', '/api/sendFile', timeout=90, json={
            'session': self.session, 'chatId': chat_id, 'caption': caption or '',
            'file': {
                'mimetype': attachment.mimetype or 'application/octet-stream',
                'filename': attachment.name,
                'data': attachment.datas.decode() if isinstance(attachment.datas, bytes) else attachment.datas,
            },
        })
        return self._extract_id(data)

    def _download_media(self, url):
        """Download inbound media from WAHA (needs the API key)."""
        self.ensure_one()
        if not url:
            return None
        if url.startswith('/'):
            url = self.base_url.rstrip('/') + url
        try:
            resp = requests.get(url, headers=self._auth_headers(), timeout=60)
            if resp.status_code < 400 and len(resp.content) < 20 * 1024 * 1024:
                return resp.content
        except requests.exceptions.RequestException as exc:
            _logger.info('Media download failed: %s', exc)
        return None

    def _fetch_inbound_media(self, media):
        """Return the bytes of an inbound media message (normalised payload: data=base64 or url)."""
        self.ensure_one()
        if media.get('data'):
            data = media['data']
            if isinstance(data, str) and data.startswith('data:') and ',' in data:
                data = data.split(',', 1)[1]
            try:
                return base64.b64decode(data)
            except (ValueError, TypeError):
                return None
        return self._download_media(media.get('url'))

    # ------------------------------------------------------------------
    # Webhooks (called by the controller with sudo)
    # ------------------------------------------------------------------
    def _handle_webhook(self, data):
        self.ensure_one()
        event = data.get('event')
        payload = data.get('payload') or {}
        if data.get('environment', {}).get('tier') and data['environment']['tier'] != self.tier:
            self.tier = data['environment']['tier']
        if event == 'session.status':
            previous = self.status
            status = payload.get('status')
            if status in dict(self._fields['status'].selection):
                vals = {'status': status, 'status_date': fields.Datetime.now()}
                me = data.get('me') or {}
                if me.get('id'):
                    vals.update({'me_id': me.get('id'), 'me_name': me.get('pushName')})
                if status == 'WORKING':
                    vals['qr_image'] = False
                self.write(vals)
                if previous == 'WORKING' and status in ('STOPPED', 'FAILED', 'SCAN_QR_CODE'):
                    self._alert_disconnected()
            return 'status'
        if event == 'message.ack':
            self.env['outreach.message']._register_wa_ack(
                self._extract_id(payload) or payload.get('id'), payload.get('ack'))
            return 'ack'
        if event == 'message':
            return self._handle_incoming(payload)
        if event == 'message.any':
            # Only used to detect a salesperson replying from the phone ("app"); inbound comes via "message".
            if payload.get('fromMe') and payload.get('source') == 'app':
                return self._handle_human_reply(payload)
            return 'ignored'
        return 'ignored'

    def _handle_incoming(self, payload):
        self.ensure_one()
        if payload.get('fromMe'):
            return 'own'
        sender = payload.get('from') or ''
        if not sender or sender.endswith(('@g.us', '@newsletter', '@broadcast')) or sender.startswith('status@'):
            return 'ignored'
        wa_id = self._extract_id(payload) or payload.get('id')
        Message = self.env['outreach.message']
        if wa_id and Message.search_count([('wa_message_id', '=', wa_id)], limit=1):
            return 'duplicate'
        Enrollment = self.env['outreach.enrollment']
        digits = ''
        if sender.endswith('@c.us') or sender.endswith('@s.whatsapp.net'):
            digits = digits_only(sender.split('@')[0])
        domain_lid = [('wa_lid', '=', sender)] if sender.endswith('@lid') else [('id', '=', 0)]
        enrollment = Enrollment.search(
            ['|', '|', ('wa_chat_id', '=', sender)] + domain_lid + [('wa_number', '=', digits or 'n/a'),
                                                                     ('state', '!=', 'queued')],
            order='write_date desc', limit=1)
        if not enrollment and sender.endswith('@lid'):
            digits = self._lid_to_digits(sender)
            if digits:
                enrollment = Enrollment.search([('wa_number', '=', digits), ('state', '!=', 'queued')],
                                               order='write_date desc', limit=1)
                if enrollment and not enrollment.wa_lid:
                    enrollment.wa_lid = sender

        body = (payload.get('body') or '').strip()
        media_kind = False
        attachment = self.env['ir.attachment']
        if payload.get('hasMedia'):
            media = payload.get('media') or {}
            mimetype = media.get('mimetype') or ''
            media_kind = 'voice note' if mimetype.startswith('audio') else \
                'image' if mimetype.startswith('image') else \
                'video' if mimetype.startswith('video') else 'document'
            content = self._fetch_inbound_media(media)
            if content:
                attachment = self.env['ir.attachment'].create({
                    'name': media.get('filename') or 'whatsapp-%s%s' % (
                        media_kind.replace(' ', '-'), '.ogg' if media_kind == 'voice note' else ''),
                    'raw': content, 'mimetype': mimetype or 'application/octet-stream',
                })
            if media_kind == 'voice note' and content:
                transcript = self.env['outreach.ai.service']._transcribe(
                    content, filename=attachment.name or 'voice.ogg', mimetype=mimetype)
                if transcript:
                    # The AI can now answer the voice note like any text message.
                    body = '%s%s' % ((body + '\n') if body else '', _('[Voice note] %s', transcript))
                    media_kind = 'voice note (transcribed)'
            if not body:
                body = '[%s]' % media_kind.capitalize()

        if enrollment:
            lead = enrollment.lead_id
            if attachment:
                attachment.write({'res_model': 'crm.lead', 'res_id': lead.id})
            lead.message_post(
                body=_('WhatsApp from +%(num)s: %(body)s', num=enrollment.wa_number or digits, body=body),
                attachment_ids=attachment.ids, subtype_xmlid='mail.mt_note')
            enrollment._register_inbound_whatsapp(body, wa_message_id=wa_id, media_kind=media_kind)
            if enrollment._ai_will_answer() and enrollment.wa_chat_id:
                self._send_seen(enrollment.wa_chat_id, [wa_id] if wa_id else None)  # blue ticks right away
            return 'registered'
        return self._handle_unknown_sender(digits, sender, payload, body, attachment, media_kind)

    def _handle_human_reply(self, payload):
        chat = payload.get('to') or ''
        if not chat or chat.endswith(('@g.us', '@newsletter', '@broadcast')):
            return 'ignored'
        digits = digits_only(chat.split('@')[0]) if chat.endswith(('@c.us', '@s.whatsapp.net')) else ''
        Enrollment = self.env['outreach.enrollment']
        enrollment = Enrollment.search(['|', '|', ('wa_chat_id', '=', chat), ('wa_lid', '=', chat),
                                        ('wa_number', '=', digits or 'n/a')], order='write_date desc', limit=1)
        if not enrollment or enrollment.human_active:
            return 'ignored'
        enrollment.human_active = True
        enrollment.lead_id.message_post(
            body=_('A salesperson replied from WhatsApp: %s - the AI is now paused for this prospect.',
                   (payload.get('body') or '')[:300]), subtype_xmlid='mail.mt_note')
        return 'human'

    def _handle_unknown_sender(self, digits, sender, payload, body, attachment, media_kind=False):
        if not self.env['outreach.ai.service']._param_bool('wa_create_leads', True):
            return 'unknown'
        Lead = self.env['crm.lead']
        name = (payload.get('_data') or {}).get('notifyName') or (payload.get('_data') or {}).get('pushName') \
            or payload.get('pushName') or ''
        phone = ('+' + digits) if digits else sender
        lead = Lead.search([('phone', '=', phone)], limit=1) if digits else Lead
        if not lead:
            lead = Lead.create({
                'name': _('WhatsApp inquiry - %s', name or phone),
                'contact_name': name,
                'phone': phone,
                'description': body,
                'tag_ids': [(4, self.env.ref('baramej_ai_outreach.crm_tag_ai_outreach').id)],
            })
        if attachment:
            attachment.write({'res_model': 'crm.lead', 'res_id': lead.id})
        lead.message_post(body=_('WhatsApp from %(num)s: %(body)s', num=phone, body=body),
                          attachment_ids=attachment.ids, subtype_xmlid='mail.mt_note')
        lead.activity_schedule('mail.mail_activity_data_todo',
                               summary=_('New WhatsApp message from %s', name or phone),
                               user_id=(lead.user_id or self.env.ref('base.user_admin')).id)
        # Let the AI answer straight away, inside the inbound campaign (or the running campaign of this number).
        service = self.env['outreach.ai.service']
        if not service._param_bool('wa_ai_reply_unknown', True) or not digits:
            return 'lead'
        Campaign = self.env['outreach.campaign']
        campaign = Campaign.browse(service._param_int('wa_inbound_campaign_id', 0)).exists()
        if not campaign:
            campaign = Campaign.search([('state', '=', 'running'), ('whatsapp_gateway_id', '=', self.id)],
                                       order='launch_date desc, id desc', limit=1)
        if not campaign:
            return 'lead'
        Enrollment = self.env['outreach.enrollment']
        enrollment = Enrollment.search([('campaign_id', '=', campaign.id), ('lead_id', '=', lead.id)], limit=1)
        if not enrollment:
            enrollment = Enrollment.create({
                'campaign_id': campaign.id, 'lead_id': lead.id, 'state': 'queued',
                'wa_number': digits, 'wa_chat_id': sender, 'wa_status': 'valid',
                'wa_lid': sender if sender.endswith('@lid') else False,
            })
        enrollment._register_inbound_whatsapp(body, wa_message_id=self._extract_id(payload) or payload.get('id'),
                                              media_kind=media_kind)
        wa_id = self._extract_id(payload) or payload.get('id')
        self._send_seen(sender, [wa_id] if wa_id else None)
        return 'lead_ai'
