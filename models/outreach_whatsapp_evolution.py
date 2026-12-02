# -*- coding: utf-8 -*-
"""Evolution API v2 connector for the WhatsApp gateway.

Every method below checks ``self.provider``: WAHA gateways fall through to the original implementation in
outreach_whatsapp_gateway.py, Evolution gateways talk to Evolution API v2 (Baileys engine).

Evolution webhooks are converted into the same payload shape WAHA sends, so the rest of the module
(inbound routing, AI replies, handover, acks) is shared by both engines.
"""
import base64
import logging
import threading
import time

import requests

from odoo import _, fields, models
from odoo.exceptions import UserError

from .outreach_whatsapp_gateway import WhatsAppNotAvailable, digits_only

_logger = logging.getLogger(__name__)

EVO_EVENTS = ['MESSAGES_UPSERT', 'MESSAGES_UPDATE', 'CONNECTION_UPDATE', 'QRCODE_UPDATED']
EVO_STATE = {'open': 'WORKING', 'connecting': 'SCAN_QR_CODE', 'close': 'STOPPED', 'closed': 'STOPPED'}
EVO_ACK = {'ERROR': -1, 'PENDING': 0, 'SERVER_ACK': 1, 'DELIVERY_ACK': 2, 'READ': 3, 'PLAYED': 4}
MEDIA_TYPES = {
    'audioMessage': 'audio', 'imageMessage': 'image', 'videoMessage': 'video',
    'documentMessage': 'document', 'stickerMessage': 'image', 'ptvMessage': 'video',
}


def _jid(value):
    """Evolution accepts digits or a full JID; plain digits become a phone JID."""
    value = value or ''
    return value if '@' in value else '%s@s.whatsapp.net' % digits_only(value)


class OutreachWhatsappGatewayEvolution(models.Model):
    _inherit = 'outreach.whatsapp.gateway'

    def _is_evo(self):
        return self.provider == 'evolution'

    # ------------------------------------------------------------------
    # Session / instance
    # ------------------------------------------------------------------
    def _evo_webhook(self):
        gw = self.sudo()
        return {
            'enabled': True,
            'url': gw.webhook_url,
            'byEvents': False,
            'base64': True,
            'headers': {'x-outreach-secret': gw.webhook_secret or ''},
            'events': EVO_EVENTS,
        }

    def _evo_set_webhook(self):
        hook = self._evo_webhook()
        try:
            self._api('POST', '/webhook/set/%s' % self.session, json={'webhook': hook})
        except UserError as exc:
            if 'HTTP 400' not in str(exc):
                raise
            # Older v2 builds use the flat field names.
            self._api('POST', '/webhook/set/%s' % self.session, json={
                'enabled': True, 'url': hook['url'], 'webhookByEvents': False, 'webhookBase64': True,
                'events': hook['events']})

    def _evo_instance_info(self):
        data = self._api('GET', '/instance/fetchInstances', params={'instanceName': self.session})
        items = data if isinstance(data, list) else [data] if isinstance(data, dict) and data else []
        for item in items:
            inst = item.get('instance') if isinstance(item.get('instance'), dict) else item
            if (inst.get('name') or inst.get('instanceName')) in (self.session, None):
                return inst
        return {}

    def action_refresh_status(self):
        evo = self.filtered(lambda g: g.provider == 'evolution')
        res = super(OutreachWhatsappGatewayEvolution, self - evo).action_refresh_status() if self - evo else True
        for gw in evo:
            try:
                state = gw._api('GET', '/instance/connectionState/%s' % gw.session)
                raw = ((state.get('instance') or {}).get('state') or state.get('state') or '').lower()
                vals = {'status': EVO_STATE.get(raw, 'unknown'), 'status_date': fields.Datetime.now(),
                        'last_error': False, 'tier': 'EVOLUTION', 'engine': 'BAILEYS'}
                if vals['status'] == 'WORKING':
                    vals['qr_image'] = False
                    try:
                        info = gw._evo_instance_info()
                        owner = info.get('ownerJid') or info.get('owner') or ''
                        if owner:
                            vals.update({'me_id': owner, 'me_name': info.get('profileName') or gw.me_name})
                    except UserError:
                        pass
                gw.write(vals)
            except UserError as exc:
                status = 'STOPPED' if '404' in str(exc) else 'unknown'
                gw.write({'last_error': str(exc), 'status': status, 'status_date': fields.Datetime.now()})
                if len(self) == 1 and not self.env.context.get('silent'):
                    raise
        return res

    def action_start(self):
        if not self._is_evo():
            return super().action_start()
        self.ensure_one()
        exists = True
        try:
            exists = bool(self._evo_instance_info())
        except UserError as exc:
            if '404' not in str(exc):
                raise
            exists = False
        if exists:
            self._evo_set_webhook()
        else:
            data = self._api('POST', '/instance/create', json={
                'instanceName': self.session, 'qrcode': True, 'integration': 'WHATSAPP-BAILEYS',
                'webhook': self._evo_webhook(),
                'rejectCall': False, 'groupsIgnore': True, 'alwaysOnline': False,
                'readMessages': False, 'readStatus': False, 'syncFullHistory': False,
            })
            qr = (data.get('qrcode') or {}).get('base64')
            if qr:
                self._evo_store_qr(qr)
        time.sleep(1)
        self.with_context(silent=True).action_refresh_status()
        if self.status != 'WORKING':
            return self.action_get_qr()
        return self._notify(_('Instance "%(s)s" status: %(st)s', s=self.session,
                              st=dict(self._fields['status'].selection).get(self.status)))

    def _evo_store_qr(self, image):
        if isinstance(image, str) and image.startswith('data:') and ',' in image:
            image = image.split(',', 1)[1]
        self.write({'qr_image': image, 'qr_date': fields.Datetime.now(), 'status': 'SCAN_QR_CODE'})

    def action_get_qr(self):
        if not self._is_evo():
            return super().action_get_qr()
        self.ensure_one()
        data = self._api('GET', '/instance/connect/%s' % self.session)
        image = data.get('base64') or (data.get('qrcode') or {}).get('base64')
        if image:
            self._evo_store_qr(image)
        else:
            self.with_context(silent=True).action_refresh_status()
        return {'type': 'ir.actions.client', 'tag': 'soft_reload'}

    def action_logout(self):
        if not self._is_evo():
            return super().action_logout()
        self.ensure_one()
        self._api('DELETE', '/instance/logout/%s' % self.session)
        self.write({'status': 'STOPPED', 'me_id': False, 'me_name': False, 'qr_image': False})
        return True

    def action_stop(self):
        if not self._is_evo():
            return super().action_stop()
        self.ensure_one()
        self._api('POST', '/instance/restart/%s' % self.session)
        self.with_context(silent=True).action_refresh_status()
        return True

    def _cron_health_check(self):
        super()._cron_health_check()  # WAHA gateways
        for gw in self.search([('active', '=', True), ('provider', '=', 'evolution')]):
            previous = gw.status
            gw.with_context(silent=True).action_refresh_status()
            if gw.status == 'STOPPED' and previous == 'WORKING':
                try:  # reconnect with the saved credentials
                    gw._api('GET', '/instance/connect/%s' % gw.session)
                    time.sleep(2)
                    gw.with_context(silent=True).action_refresh_status()
                except UserError as exc:
                    gw.last_error = str(exc)
            if previous == 'WORKING' and gw.status not in ('WORKING', 'STARTING'):
                gw._alert_disconnected()
            self.env['outreach.enrollment']._cron_commit(1)

    # ------------------------------------------------------------------
    # Numbers
    # ------------------------------------------------------------------
    def _resolve_chat(self, number):
        if not self._is_evo():
            return super()._resolve_chat(number)
        self.ensure_one()
        digits = digits_only(number)
        if not digits:
            raise WhatsAppNotAvailable(_('No phone number.'))
        data = self._api('POST', '/chat/whatsappNumbers/%s' % self.session, json={'numbers': [digits]})
        row = (data[0] if isinstance(data, list) and data else data) or {}
        if not row.get('exists'):
            raise WhatsAppNotAvailable(_('+%s is not registered on WhatsApp.', digits))
        jid = row.get('jid') or _jid(digits)
        pn = digits_only((row.get('number') or '').split('@')[0]) or digits
        if jid.endswith('@lid'):
            return {'chat_id': jid, 'lid': jid, 'pn_digits': pn}
        return {'chat_id': jid, 'lid': False, 'pn_digits': digits_only(jid.split('@')[0]) or pn}

    def _lid_to_digits(self, lid):
        if not self._is_evo():
            return super()._lid_to_digits(lid)
        return ''  # Evolution puts the phone JID in the webhook (remoteJidAlt / senderPn) instead.

    # ------------------------------------------------------------------
    # Presence / read receipts
    # ------------------------------------------------------------------
    def _evo_presence(self, chat_id, presence, delay_ms, timeout=10):
        gw = self.sudo()
        url = '%s/chat/sendPresence/%s' % (gw.base_url.rstrip('/'), gw.session)
        try:
            requests.post(url, json={'number': chat_id, 'presence': presence, 'delay': int(delay_ms)},
                          headers=gw._auth_headers(), timeout=timeout)
        except requests.exceptions.RequestException as exc:
            _logger.info('Evolution sendPresence failed: %s', exc)

    def _start_typing(self, chat_id):
        if not self._is_evo():
            return super()._start_typing(chat_id)
        if not self.simulate_typing or self.env.context.get('no_typing'):
            return
        # Evolution holds the request for "delay" ms, so fire it in the background.
        threading.Thread(target=self._evo_presence, args=(chat_id, 'composing', 8000, 15),
                         name='evo-typing', daemon=True).start()

    def _typing_keepalive(self, chat_id, interval=6, max_seconds=150):
        if not self._is_evo():
            return super()._typing_keepalive(chat_id, interval=interval, max_seconds=max_seconds)
        if not self.simulate_typing or self.env.context.get('no_typing'):
            return None
        stop = threading.Event()
        gw = self.sudo()
        url = '%s/chat/sendPresence/%s' % (gw.base_url.rstrip('/'), gw.session)
        headers = gw._auth_headers()

        def renew():
            elapsed = 0
            while not stop.wait(interval) and elapsed < max_seconds:
                elapsed += interval
                try:
                    requests.post(url, json={'number': chat_id, 'presence': 'composing', 'delay': 1000},
                                  headers=headers, timeout=interval + 5)
                except requests.exceptions.RequestException:
                    pass

        threading.Thread(target=renew, name='evo-typing-keepalive', daemon=True).start()
        return stop

    def _stop_typing(self, chat_id):
        if not self._is_evo():
            return super()._stop_typing(chat_id)
        if not self.simulate_typing or self.env.context.get('no_typing'):
            return
        threading.Thread(target=self._evo_presence, args=(chat_id, 'paused', 0, 10),
                         name='evo-typing-stop', daemon=True).start()

    def _send_seen(self, chat_id, message_ids=None):
        if not self._is_evo():
            return super()._send_seen(chat_id, message_ids)
        ids = [m for m in (message_ids or []) if m]
        if not ids:
            ids = self.env['outreach.message'].search([
                ('direction', '=', 'in'), ('channel', '=', 'whatsapp'), ('wa_message_id', '!=', False),
                ('enrollment_id.wa_chat_id', '=', chat_id)], order='id desc', limit=3).mapped('wa_message_id')
        if not ids:
            return
        try:
            self._api('POST', '/chat/markMessageAsRead/%s' % self.session, timeout=10, json={
                'readMessages': [{'remoteJid': chat_id, 'fromMe': False, 'id': mid} for mid in ids]})
        except UserError as exc:
            _logger.info('Evolution markMessageAsRead failed: %s', exc)

    # ------------------------------------------------------------------
    # Sending
    # ------------------------------------------------------------------
    def _send_text(self, chat_id, text, quick=False):
        if not self._is_evo():
            return super()._send_text(chat_id, text, quick=quick)
        self.ensure_one()
        payload = {'number': chat_id, 'text': text, 'linkPreview': True}
        if self.simulate_typing and not self.env.context.get('no_typing') \
                and not self.env.context.get('typing_started'):
            pause = min(1 + len(text or '') / 120.0, 3) if quick else min(2 + len(text or '') / 60.0, 7)
            payload['delay'] = int(pause * 1000)  # Evolution shows "typing..." for this long, then sends
        data = self._api('POST', '/message/sendText/%s' % self.session, json=payload, timeout=60)
        return self._extract_id(data)

    def _send_file(self, chat_id, attachment, caption=''):
        if not self._is_evo():
            return super()._send_file(chat_id, attachment, caption=caption)
        self.ensure_one()
        mimetype = attachment.mimetype or 'application/octet-stream'
        mediatype = 'image' if mimetype.startswith('image/') else 'video' if mimetype.startswith('video/') \
            else 'document'
        datas = attachment.datas.decode() if isinstance(attachment.datas, bytes) else attachment.datas
        data = self._api('POST', '/message/sendMedia/%s' % self.session, timeout=120, json={
            'number': chat_id, 'mediatype': mediatype, 'mimetype': mimetype,
            'caption': caption or '', 'media': datas, 'fileName': attachment.name,
        })
        return self._extract_id(data)

    def _fetch_inbound_media(self, media):
        if not self._is_evo() or media.get('data'):
            return super()._fetch_inbound_media(media)
        key = media.get('key')
        if not key:
            return None
        try:
            data = self._api('POST', '/chat/getBase64FromMediaMessage/%s' % self.session, timeout=90,
                             json={'message': {'key': key}, 'convertToMp4': False})
        except UserError as exc:
            _logger.info('Evolution media download failed: %s', exc)
            return None
        b64 = data.get('base64') if isinstance(data, dict) else None
        if not b64:
            return None
        try:
            return base64.b64decode(b64.split(',', 1)[1] if b64.startswith('data:') else b64)
        except (ValueError, TypeError):
            return None

    # ------------------------------------------------------------------
    # Webhooks
    # ------------------------------------------------------------------
    def _handle_webhook(self, data):
        if not self._is_evo():
            return super()._handle_webhook(data)
        self.ensure_one()
        event = (data.get('event') or '').lower().replace('_', '.')
        payload = data.get('data') or {}
        if data.get('instance') and data['instance'] != self.session:
            return 'other-instance'
        if event == 'connection.update':
            status = EVO_STATE.get((payload.get('state') or '').lower())
            if not status:
                return 'ignored'
            previous = self.status
            vals = {'status': status, 'status_date': fields.Datetime.now()}
            if status == 'WORKING':
                vals['qr_image'] = False
                owner = payload.get('wuid') or data.get('sender')
                if owner:
                    vals['me_id'] = owner
                if payload.get('profileName'):
                    vals['me_name'] = payload['profileName']
            self.write(vals)
            if previous == 'WORKING' and status != 'WORKING':
                self._alert_disconnected()
            return 'status'
        if event == 'qrcode.updated':
            image = (payload.get('qrcode') or {}).get('base64') or payload.get('base64')
            if image:
                self._evo_store_qr(image)
            return 'qr'
        if event == 'messages.update':
            rows = payload if isinstance(payload, list) else [payload]
            for row in rows:
                ack = EVO_ACK.get((row.get('status') or '').upper())
                wa_id = row.get('keyId') or (row.get('key') or {}).get('id') or row.get('id')
                if ack is not None and wa_id:
                    self.env['outreach.message']._register_wa_ack(wa_id, ack)
            return 'ack'
        if event == 'messages.upsert':
            rows = payload if isinstance(payload, list) else [payload]
            result = 'ignored'
            for row in rows:
                normalized = self._evo_normalize_message(row)
                if not normalized:
                    continue
                if normalized['fromMe']:
                    result = self._evo_handle_own_message(normalized)
                else:
                    result = self._handle_incoming(normalized)
            return result
        return 'ignored'

    def _evo_normalize_message(self, row):
        """Convert an Evolution message into the WAHA-like payload used by _handle_incoming."""
        key = row.get('key') or {}
        remote = key.get('remoteJid') or ''
        if not remote:
            return None
        lid = False
        if remote.endswith('@lid'):
            alt = key.get('remoteJidAlt') or key.get('senderPn') or row.get('senderPn') or ''
            if alt:
                lid, remote = remote, _jid(alt)
        message = row.get('message') or {}
        if 'documentWithCaptionMessage' in message:
            message = dict(message, **((message['documentWithCaptionMessage'] or {}).get('message') or {}))
        if 'ephemeralMessage' in message:
            message = dict(message, **((message['ephemeralMessage'] or {}).get('message') or {}))
        body = message.get('conversation') or (message.get('extendedTextMessage') or {}).get('text') or ''
        media = {}
        for field, kind in MEDIA_TYPES.items():
            part = message.get(field)
            if isinstance(part, dict):
                body = body or part.get('caption') or ''
                mimetype = (part.get('mimetype') or '').split(';')[0].strip()
                if not mimetype:
                    mimetype = {'audio': 'audio/ogg', 'image': 'image/jpeg', 'video': 'video/mp4'}.get(
                        kind, 'application/octet-stream')
                media = {
                    'mimetype': mimetype,
                    'filename': part.get('fileName') or part.get('title') or False,
                    'data': message.get('base64') or row.get('base64') or False,
                    'key': key,
                }
                break
        return {
            'id': key.get('id'),
            'from': remote,
            'to': remote,
            'lid': lid,
            'fromMe': bool(key.get('fromMe')),
            'body': body,
            'hasMedia': bool(media),
            'media': media,
            'source': row.get('source') or '',
            'pushName': row.get('pushName') or '',
            '_data': {'pushName': row.get('pushName') or ''},
        }

    def _evo_handle_own_message(self, payload):
        """A message from our own number. Sent by Odoo -> ignore; typed by a salesperson on the phone -> pause AI."""
        wa_id = payload.get('id')
        if wa_id and self.env['outreach.message'].search_count(
                ['|', ('wa_message_id', '=', wa_id), ('wa_message_key', '=', wa_id)], limit=1):
            return 'own'
        # Baileys (API) messages report source "web"/"unknown"; the phone app reports android / ios.
        if payload.get('source') not in ('android', 'ios'):
            return 'own'
        return self._handle_human_reply(payload)
