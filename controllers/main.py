# -*- coding: utf-8 -*-
import base64
import logging
import re
from urllib.parse import unquote

from odoo import http
from odoo.http import request

from ..models.outreach_tools import check_signature

_logger = logging.getLogger(__name__)

PIXEL = base64.b64decode('R0lGODlhAQABAIAAAP///wAAACH5BAEAAAAALAAAAAABAAEAAAICRAEAOw==')
TOKEN_RE = re.compile(r'^[0-9a-f]{32}$')


class OutreachController(http.Controller):

    @http.route('/outreach/o/<string:token>.gif', type='http', auth='public', methods=['GET'], csrf=False,
                save_session=False)
    def track_open(self, token, **kwargs):
        try:
            message = request.env['outreach.message'].sudo()._find_by_token(token)
            if message and message.state == 'sent':
                message._register_open()
        except Exception:  # noqa: BLE001
            _logger.exception('AI Outreach: open tracking failed')
        return request.make_response(PIXEL, headers=[
            ('Content-Type', 'image/gif'),
            ('Cache-Control', 'no-store, no-cache, must-revalidate, max-age=0'),
        ])

    @http.route('/outreach/c/<string:token>', type='http', auth='public', methods=['GET'], csrf=False,
                save_session=False)
    def track_click(self, token, u='', s='', **kwargs):
        url = unquote(u or '')
        secret = request.env['ir.config_parameter'].sudo().get_param('database.secret', '')
        if not url.lower().startswith(('http://', 'https://')) or not check_signature(secret, token + url, s):
            return request.not_found()
        try:
            message = request.env['outreach.message'].sudo()._find_by_token(token)
            if message and message.state == 'sent':
                message._register_click()
        except Exception:  # noqa: BLE001
            _logger.exception('AI Outreach: click tracking failed')
        return request.redirect(url, code=302, local=False)

    def _get_enrollment(self, token):
        if not token or not TOKEN_RE.match(token):
            return request.env['outreach.enrollment'].sudo().browse()
        return request.env['outreach.enrollment'].sudo().search([('token', '=', token)], limit=1)

    @http.route('/outreach/unsubscribe/<string:token>', type='http', auth='public', methods=['GET', 'POST'],
                csrf=False, website=False, save_session=False)
    def unsubscribe(self, token, **kwargs):
        enrollment = self._get_enrollment(token)
        if not enrollment:
            return request.render('baramej_ai_outreach.unsubscribe_page', {'state': 'invalid', 'company': None})
        company = enrollment.campaign_id.user_id.company_id or request.env.company
        if request.httprequest.method == 'POST':
            # Covers both the confirmation button and RFC 8058 one-click (List-Unsubscribe-Post).
            enrollment._unsubscribe_public()
            return request.render('baramej_ai_outreach.unsubscribe_page', {
                'state': 'done', 'company': company, 'email': enrollment.email})
        return request.render('baramej_ai_outreach.unsubscribe_page', {
            'state': 'confirm', 'company': company, 'email': enrollment.email, 'token': token})


class OutreachWhatsappWebhook(http.Controller):

    @http.route('/outreach/whatsapp/webhook/<string:token>', type='http', auth='public', methods=['POST'],
                csrf=False, save_session=False)
    def whatsapp_webhook(self, token, **kwargs):
        import hashlib
        import hmac
        import json

        if not TOKEN_RE.match(token or ''):
            return request.not_found()
        gateway = request.env['outreach.whatsapp.gateway'].sudo().search([('webhook_token', '=', token)], limit=1)
        if not gateway:
            return request.not_found()
        raw = request.httprequest.get_data() or b''
        if gateway.provider == 'evolution':
            # Evolution does not sign webhooks: the secret URL token authenticates the call, plus our custom
            # header when the Evolution build forwards webhook headers.
            received = request.httprequest.headers.get('X-Outreach-Secret')
            if received is not None and gateway.webhook_secret and \
                    not hmac.compare_digest(gateway.webhook_secret, received):
                _logger.warning('AI Outreach: rejected Evolution webhook with invalid secret header')
                return request.make_json_response({'ok': False, 'error': 'invalid secret'}, status=401)
        elif gateway.webhook_secret:
            expected = hmac.new(gateway.webhook_secret.encode(), raw, hashlib.sha512).hexdigest()
            received = request.httprequest.headers.get('X-Webhook-Hmac', '')
            if not hmac.compare_digest(expected, received):
                _logger.warning('AI Outreach: rejected WhatsApp webhook with invalid signature')
                return request.make_json_response({'ok': False, 'error': 'invalid signature'}, status=401)
        try:
            data = json.loads(raw.decode() or '{}')
        except ValueError:
            return request.make_json_response({'ok': False, 'error': 'invalid json'}, status=400)
        try:
            from odoo import SUPERUSER_ID
            result = gateway.with_user(SUPERUSER_ID)._handle_webhook(data)
        except Exception:  # noqa: BLE001
            _logger.exception('AI Outreach: WhatsApp webhook processing failed')
            return request.make_json_response({'ok': False}, status=500)
        return request.make_json_response({'ok': True, 'result': result})
