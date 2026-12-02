# -*- coding: utf-8 -*-
"""xAI Grok gateway (OpenAI-compatible Chat Completions API)."""
import json
import logging
import time

import requests

from odoo import _, api, models
from odoo.exceptions import UserError

from .outreach_tools import parse_json

_logger = logging.getLogger(__name__)

PARAM_PREFIX = 'baramej_outreach.'
RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}


class OutreachAiService(models.AbstractModel):
    _name = 'outreach.ai.service'
    _description = 'AI Outreach - xAI Grok Gateway'

    # ------------------------------------------------------------------
    # Configuration helpers
    # ------------------------------------------------------------------
    @api.model
    def _param(self, key, default=None):
        return self.env['ir.config_parameter'].sudo().get_param(PARAM_PREFIX + key, default)

    @api.model
    def _param_float(self, key, default=0.0):
        try:
            return float(self._param(key, default))
        except (TypeError, ValueError):
            return default

    @api.model
    def _param_int(self, key, default=0):
        try:
            return int(float(self._param(key, default)))
        except (TypeError, ValueError):
            return default

    @api.model
    def _param_bool(self, key, default=False):
        value = self._param(key, None)
        if value is None:
            return default
        return str(value).lower() in ('1', 'true', 'yes', 'on')

    @api.model
    def _get_config(self):
        return {
            'api_key': self._param('xai_api_key', '') or '',
            'base_url': (self._param('xai_base_url', 'https://api.x.ai/v1') or 'https://api.x.ai/v1').rstrip('/'),
            'model': self._param('xai_model', 'grok-4.20-0309-non-reasoning') or 'grok-4.20-0309-non-reasoning',
            'reply_model': self._param('xai_reply_model', '') or '',
            'temperature': self._param_float('xai_temperature', 0.7),
            'timeout': self._param_int('xai_timeout', 90) or 90,
            'price_in': self._param_float('price_input_per_m', 0.2),
            'price_out': self._param_float('price_output_per_m', 0.5),
        }

    @api.model
    def _is_configured(self):
        return bool(self._get_config()['api_key'])

    # ------------------------------------------------------------------
    # Core call
    # ------------------------------------------------------------------
    @api.model
    def _chat(self, messages, purpose='other', json_mode=True, temperature=None,
              model=None, record=None, max_tokens=None):
        """Call xAI and return (content, parsed_json_or_None, log_record)."""
        config = self._get_config()
        if not config['api_key']:
            raise UserError(_('The xAI API key is not configured. Go to AI Outreach > Configuration > Settings.'))
        payload = {
            'model': model or config['model'],
            'messages': messages,
            'temperature': config['temperature'] if temperature is None else temperature,
        }
        if max_tokens:
            payload['max_tokens'] = max_tokens
        if json_mode:
            payload['response_format'] = {'type': 'json_object'}
        headers = {
            'Authorization': 'Bearer %s' % config['api_key'],
            'Content-Type': 'application/json',
        }
        url = '%s/chat/completions' % config['base_url']
        started = time.time()
        response_json, error, status_code = None, None, None
        for attempt in range(4):
            try:
                resp = requests.post(url, headers=headers, data=json.dumps(payload), timeout=config['timeout'])
                status_code = resp.status_code
                if resp.status_code == 400 and json_mode and 'response_format' in payload \
                        and 'response_format' in (resp.text or ''):
                    # Model does not support JSON mode: retry with prompt-only JSON.
                    payload.pop('response_format', None)
                    continue
                if resp.status_code in RETRY_STATUS and attempt < 3:
                    time.sleep(min(2 ** attempt * 2, 20))
                    continue
                if resp.status_code >= 400:
                    error = 'HTTP %s: %s' % (resp.status_code, (resp.text or '')[:800])
                    break
                response_json = resp.json()
                error = None
                break
            except requests.exceptions.RequestException as exc:
                error = 'Connection error: %s' % exc
                if attempt < 3:
                    time.sleep(min(2 ** attempt * 2, 20))
                    continue
        duration = int((time.time() - started) * 1000)

        content, usage = '', {}
        if response_json:
            try:
                content = response_json['choices'][0]['message'].get('content') or ''
            except (KeyError, IndexError, TypeError):
                error = 'Unexpected response: %s' % json.dumps(response_json)[:800]
            usage = response_json.get('usage') or {}
        prompt_tokens = usage.get('prompt_tokens', 0) or 0
        completion_tokens = usage.get('completion_tokens', 0) or 0
        cost = prompt_tokens * config['price_in'] / 1e6 + completion_tokens * config['price_out'] / 1e6

        log = self.env['outreach.ai.log'].sudo().create({
            'purpose': purpose,
            'model': payload['model'],
            'prompt_tokens': prompt_tokens,
            'completion_tokens': completion_tokens,
            'cost': cost,
            'duration_ms': duration,
            'status': 'error' if error else 'ok',
            'error': error,
            'http_status': status_code,
            'res_model': record._name if record else False,
            'res_id': record.id if record else False,
            'request_preview': json.dumps(messages, ensure_ascii=False)[:6000],
            'response_preview': (content or '')[:6000],
        })
        if error:
            raise UserError(_('xAI request failed: %s', error))
        parsed = parse_json(content) if json_mode else None
        if json_mode and not parsed:
            raise UserError(_('xAI returned an answer that is not valid JSON.'))
        return content, parsed, log

    @api.model
    def _list_models(self):
        config = self._get_config()
        if not config['api_key']:
            raise UserError(_('Please enter and save your xAI API key first.'))
        resp = requests.get('%s/models' % config['base_url'], timeout=30,
                            headers={'Authorization': 'Bearer %s' % config['api_key']})
        if resp.status_code >= 400:
            raise UserError(_('xAI connection failed (HTTP %(code)s): %(body)s',
                              code=resp.status_code, body=(resp.text or '')[:400]))
        data = resp.json().get('data') or []
        return sorted(m.get('id') for m in data if m.get('id'))

    # ------------------------------------------------------------------
    # Speech to text (Whisper, OpenAI-compatible /audio/transcriptions)
    # ------------------------------------------------------------------
    @api.model
    def _whisper_config(self):
        return {
            'enabled': self._param_bool('whisper_enabled', False),
            'base_url': (self._param('whisper_url', 'http://localhost:9000/v1') or '').rstrip('/'),
            'api_key': self._param('whisper_api_key', '') or '',
            'model': self._param('whisper_model', 'whisper-1') or 'whisper-1',
            'language': (self._param('whisper_language', '') or '').strip(),
            'timeout': self._param_int('whisper_timeout', 120) or 120,
        }

    @api.model
    def _transcribe(self, content, filename='voice.ogg', mimetype='audio/ogg', force=False):
        """Return the transcript of an audio file, or '' (disabled / failed). Never raises unless force=True."""
        config = self._whisper_config()
        if not content or not config['base_url'] or not (config['enabled'] or force):
            return ''
        url = config['base_url']
        if not url.endswith('/audio/transcriptions'):
            url += '/audio/transcriptions'
        headers = {'Authorization': 'Bearer %s' % config['api_key']} if config['api_key'] else {}
        data = {'model': config['model'], 'response_format': 'json'}
        if config['language']:
            data['language'] = config['language']
        started = time.time()
        try:
            resp = requests.post(url, headers=headers, data=data, timeout=config['timeout'],
                                 files={'file': (filename or 'voice.ogg', content, mimetype or 'audio/ogg')})
            if resp.status_code >= 400:
                raise UserError(_('Whisper error HTTP %(code)s: %(body)s',
                                  code=resp.status_code, body=(resp.text or '')[:300]))
            try:
                text = (resp.json().get('text') or '').strip()
            except ValueError:
                text = (resp.text or '').strip()
        except (requests.exceptions.RequestException, UserError) as exc:
            _logger.warning('Voice note transcription failed: %s', exc)
            if force:
                if isinstance(exc, UserError):
                    raise
                raise UserError(_('Cannot reach the Whisper server at %(url)s: %(err)s',
                                  url=config['base_url'], err=exc)) from exc
            return ''
        _logger.info('Voice note transcribed in %.1fs (%s chars)', time.time() - started, len(text))
        return text

