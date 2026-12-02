# -*- coding: utf-8 -*-
from odoo import _, fields, models

P = 'baramej_outreach.'


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # xAI connection
    outreach_xai_api_key = fields.Char(string='xAI API Key', config_parameter=P + 'xai_api_key')
    outreach_xai_base_url = fields.Char(string='API Base URL', config_parameter=P + 'xai_base_url',
                                        default='https://api.x.ai/v1')
    outreach_xai_model = fields.Char(string='Writing Model', config_parameter=P + 'xai_model',
                                     default='grok-4.20-0309-non-reasoning')
    outreach_xai_reply_model = fields.Char(string='Reply Model', config_parameter=P + 'xai_reply_model',
                                           help='Optional stronger model for classifying and answering replies.')
    outreach_xai_temperature = fields.Float(string='Creativity (temperature)', config_parameter=P + 'xai_temperature',
                                            default=0.7)
    outreach_xai_timeout = fields.Integer(string='Timeout (s)', config_parameter=P + 'xai_timeout', default=90)
    outreach_price_in = fields.Float(string='Input $ / 1M tokens', config_parameter=P + 'price_input_per_m',
                                     default=0.2, digits=(10, 4))
    outreach_price_out = fields.Float(string='Output $ / 1M tokens', config_parameter=P + 'price_output_per_m',
                                      default=0.5, digits=(10, 4))
    outreach_ai_persona = fields.Char(string='Extra Persona Instruction', config_parameter=P + 'ai_persona')

    # Automation
    outreach_approval_mode = fields.Selection([
        ('auto', 'Fully automatic'),
        ('approve', 'Approve every outreach email'),
        ('approve_first', 'Approve first email of each prospect'),
    ], string='Outreach Approval', config_parameter=P + 'approval_mode', default='auto')
    outreach_reply_mode = fields.Selection([
        ('auto', 'AI replies automatically'),
        ('draft', 'AI drafts, a human approves'),
    ], string='Reply Handling', config_parameter=P + 'reply_mode', default='auto')
    outreach_confidence_threshold = fields.Float(string='Min. AI Confidence', config_parameter=P + 'confidence_threshold',
                                                 default=0.7)
    outreach_max_ai_replies = fields.Integer(string='Max AI Replies / Prospect', config_parameter=P + 'max_ai_replies',
                                             default=8)
    outreach_followup_days = fields.Integer(string='Conversation Follow-up After (days)',
                                            config_parameter=P + 'conversation_followup_days', default=3)
    outreach_max_followups = fields.Integer(string='Max Conversation Follow-ups',
                                            config_parameter=P + 'max_conversation_followups', default=2)
    outreach_snooze_days = fields.Integer(string='"Not Now" Snooze (days)', config_parameter=P + 'snooze_days',
                                          default=60)
    outreach_handover_interested = fields.Boolean(string='Interested (before a meeting is requested)',
                                                  config_parameter=P + 'handover_interested', default=False,
                                                  help='Off: the AI keeps the conversation going and books the demo; '
                                                       'the handover happens when a meeting/pricing is requested.')
    outreach_handover_meeting = fields.Boolean(string='Meeting / demo request', config_parameter=P + 'handover_meeting',
                                               default=True)
    outreach_handover_pricing = fields.Boolean(string='Pricing / proposal request',
                                               config_parameter=P + 'handover_pricing', default=True)
    outreach_handover_referral = fields.Boolean(string='Referral / wrong person', config_parameter=P + 'handover_referral',
                                                default=True)
    outreach_handover_objection = fields.Boolean(string='Objections', config_parameter=P + 'handover_objection')
    outreach_handover_negative = fields.Boolean(string='Negative sentiment', config_parameter=P + 'handover_negative',
                                                default=True)
    outreach_handover_ack = fields.Boolean(string='Acknowledge before handing over',
                                           config_parameter=P + 'handover_ack', default=True,
                                           help='When a prospect asks for a meeting, pricing or something the AI cannot '
                                                'answer, reply right away ("I\'ll confirm with the team and get back to '
                                                'you") instead of leaving them on seen, then hand over.')
    outreach_ai_after_handover = fields.Boolean(string='AI keeps answering after handover',
                                                config_parameter=P + 'ai_after_handover', default=True,
                                                help='Until a salesperson replies themselves (from the WhatsApp phone, '
                                                     'or "Take Over" on the prospect), the AI keeps answering '
                                                     'questions and acknowledging requests - no prospect left on seen.')
    outreach_polite_close = fields.Boolean(string='Polite reply to "not interested"',
                                           config_parameter=P + 'polite_close', default=True)
    outreach_suppress_not_interested = fields.Boolean(string='Add final "not interested" to Do Not Contact',
                                                      config_parameter=P + 'suppress_not_interested', default=False,
                                                      help='Off (recommended): only people who explicitly ask not to be '
                                                           'contacted are blocked.')
    outreach_max_persuasion = fields.Integer(string='Persuasion attempts on push-back',
                                             config_parameter=P + 'max_persuasion_attempts', default=3,
                                             help='How many times the AI handles "we already have a system" / '
                                                  '"not interested" with a new angle before closing politely.')
    outreach_reply_debounce = fields.Integer(string='Wait for prospect to finish typing (s)',
                                             config_parameter=P + 'reply_debounce_seconds', default=3,
                                             help='Replies start processing instantly; this short pause lets the AI '
                                                  'answer several quick messages at once. 0 = no pause (max 20).')
    outreach_mirror_language = fields.Boolean(string='Reply in prospect\'s language',
                                              config_parameter=P + 'mirror_language', default=True)

    # Deliverability
    outreach_global_daily_limit = fields.Integer(string='Global Daily Limit', config_parameter=P + 'global_daily_limit',
                                                 default=300)
    outreach_spam_threshold = fields.Integer(string='Spam Score Requiring Approval',
                                             config_parameter=P + 'spam_threshold', default=4)
    outreach_unsubscribe_footer = fields.Char(string='Unsubscribe Footer (HTML)',
                                              config_parameter=P + 'unsubscribe_footer',
                                              help='Use {unsubscribe_url} as placeholder.')
    outreach_digest_enabled = fields.Boolean(string='Daily Digest to Managers', config_parameter=P + 'digest_enabled',
                                             default=True)
    outreach_log_retention = fields.Integer(string='Keep AI Logs (days)', config_parameter=P + 'log_retention_days',
                                            default=90)

    # WhatsApp
    outreach_wa_country_code = fields.Char(string='Default Country Code', config_parameter=P + 'wa_default_country_code',
                                           default='968', help='Used for local numbers without a country code.')
    outreach_wa_create_leads = fields.Boolean(string='Create leads from unknown WhatsApp senders',
                                              config_parameter=P + 'wa_create_leads', default=True)
    outreach_wa_ai_reply_unknown = fields.Boolean(string='AI answers new WhatsApp inquiries',
                                                  config_parameter=P + 'wa_ai_reply_unknown', default=True,
                                                  help='People who message your number without being in a campaign get '
                                                       'an AI answer (in the inbound campaign below).')
    outreach_wa_inbound_campaign_id = fields.Many2one('outreach.campaign', string='Inbound campaign',
                                                      config_parameter=P + 'wa_inbound_campaign_id',
                                                      help='Campaign (solutions, tone, knowledge) used for new inbound '
                                                           'WhatsApp inquiries. Empty = latest running campaign of '
                                                           'that WhatsApp number.')
    outreach_wa_notify_handover = fields.Boolean(string='WhatsApp alert to salesperson on handover',
                                                 config_parameter=P + 'wa_notify_handover', default=True)
    outreach_wa_notify_numbers = fields.Char(string='Also alert these numbers',
                                             config_parameter=P + 'wa_notify_numbers',
                                             help='Comma separated, e.g. +96891234567, +96899876543')
    outreach_wa_optout_line = fields.Char(string='Opt-out line (first WhatsApp message)',
                                          config_parameter=P + 'wa_optout_line',
                                          help='Optional. Leave empty for natural, human-like messages '
                                               '(STOP / unsubscribe replies are always honoured).')

    # Voice notes (Whisper)
    outreach_whisper_enabled = fields.Boolean(string='Transcribe voice notes (Whisper)',
                                              config_parameter=P + 'whisper_enabled', default=False)
    outreach_whisper_url = fields.Char(string='Whisper URL', config_parameter=P + 'whisper_url',
                                       default='http://localhost:9000/v1',
                                       help='OpenAI-compatible endpoint, e.g. http://whisper:9000/v1 (self-hosted) '
                                            'or https://api.openai.com/v1 (cloud).')
    outreach_whisper_api_key = fields.Char(string='Whisper API Key', config_parameter=P + 'whisper_api_key',
                                           help='Optional for the self-hosted server (WHISPER_API_KEY).')
    outreach_whisper_model = fields.Char(string='Whisper Model', config_parameter=P + 'whisper_model',
                                         default='whisper-1',
                                         help='Self-hosted servers ignore it or use the model they loaded; '
                                              'OpenAI cloud: whisper-1 or gpt-4o-mini-transcribe.')
    outreach_whisper_language = fields.Char(string='Language hint', config_parameter=P + 'whisper_language',
                                            help='Empty = auto detect (Arabic and English). Or "ar" / "en".')

    def action_outreach_test_whisper(self):
        """Send one second of silence to the Whisper server to check URL, key and model."""
        import io
        import wave
        self.ensure_one()
        self.execute()
        buffer = io.BytesIO()
        with wave.open(buffer, 'wb') as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            wav.writeframes(b'\x00\x00' * 16000)
        import time as _time
        started = _time.time()
        self.env['outreach.ai.service']._transcribe(buffer.getvalue(), 'test.wav', 'audio/wav', force=True)
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'title': _('Whisper is reachable'),
                       'message': _('Test transcription answered in %.1f s. Voice notes will be transcribed and '
                                    'answered by the AI.', _time.time() - started),
                       'type': 'success', 'sticky': False},
        }

    def action_outreach_open_gateways(self):
        return self.env['ir.actions.act_window']._for_xml_id('baramej_ai_outreach.outreach_whatsapp_gateway_action')

    def action_outreach_speed_test(self):
        """Time a realistic reply with the configured model(s) vs. the fastest available model."""
        import time as _time
        self.ensure_one()
        self.execute()
        service = self.env['outreach.ai.service']
        config = service._get_config()
        available = service._list_models()
        candidates = []
        for model in (config['reply_model'] or config['model'], config['model']):
            if model and model not in candidates:
                candidates.append(model)
        fast = next((m for m in available if 'non-reasoning' in m), False)
        if fast and fast not in candidates:
            candidates.append(fast)
        campaign = self.env['outreach.campaign'].search([], limit=1)
        system = 'You are a B2B sales assistant for %s.' % self.env.company.name
        if campaign:
            knowledge = self.env['outreach.knowledge']._build_context(campaign.product_ids)
            system += '\n' + campaign.product_ids._prompt_block() + '\n' + knowledge
        messages = [
            {'role': 'system', 'content': system},
            {'role': 'user', 'content': 'The prospect wrote on WhatsApp: "I already have Focus, can we integrate?". '
                                        'Return ONLY JSON {"intent": "...", "reply_body": "short WhatsApp reply"}'},
        ]
        results = []
        for model in candidates:
            started = _time.time()
            try:
                service._chat(messages, purpose='test', model=model, temperature=0.4, max_tokens=300)
                results.append('%s: %.1f s' % (model, _time.time() - started))
            except Exception as exc:  # noqa: BLE001
                results.append('%s: failed (%s)' % (model, str(exc)[:80]))
        tip = ''
        if fast:
            tip = _(' Tip: use the fastest one as Reply Model for WhatsApp.')
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'title': _('AI reply speed (real prompt)'), 'message': ' | '.join(results) + tip,
                       'type': 'info', 'sticky': True},
        }

    def action_outreach_test_connection(self):
        self.ensure_one()
        self.execute()  # save first
        models_list = self.env['outreach.ai.service']._list_models()
        current = self.env['outreach.ai.service']._get_config()['model']
        warning = '' if current in models_list else _(' Warning: the configured model "%s" is not in this list.',
                                                       current)
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'title': _('Connected to xAI'),
                'message': _('Available models: %(models)s.%(warning)s',
                             models=', '.join(models_list) or '-', warning=warning),
                'type': 'warning' if warning else 'success', 'sticky': True,
            },
        }
