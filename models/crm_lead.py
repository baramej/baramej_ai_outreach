# -*- coding: utf-8 -*-
import json
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import email_normalize

from .outreach_tools import fetch_website_text

_logger = logging.getLogger(__name__)


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    outreach_industry_id = fields.Many2one('outreach.industry', string='Industry (Outreach)', tracking=True,
                                           index=True)
    outreach_research = fields.Text(string='AI Company Research')
    outreach_pain_points = fields.Text(string='AI Pain Points')
    outreach_hooks = fields.Text(string='AI Personalisation Hooks')
    outreach_research_date = fields.Datetime(string='Researched On', readonly=True)
    outreach_fit_score = fields.Integer(string='AI Fit Score', readonly=True,
                                        help='0-100: how well this company fits Baramej solutions (AI estimate).')
    outreach_fit_reason = fields.Text(string='Fit Reasoning', readonly=True)
    outreach_product_ids = fields.Many2many('outreach.product', string='AI Recommended Solutions')
    outreach_score = fields.Integer(string='Engagement Score', readonly=True, index=True)
    outreach_enrollment_ids = fields.One2many('outreach.enrollment', 'lead_id', string='Outreach Journeys')
    outreach_enrollment_count = fields.Integer(compute='_compute_outreach_stats')
    outreach_status = fields.Char(compute='_compute_outreach_stats', string='Outreach Status')

    @api.depends('outreach_enrollment_ids.state')
    def _compute_outreach_stats(self):
        labels = dict(self.env['outreach.enrollment']._fields['state'].selection)
        for lead in self:
            enrollments = lead.outreach_enrollment_ids.sorted('write_date', reverse=True)
            lead.outreach_enrollment_count = len(enrollments)
            lead.outreach_status = labels.get(enrollments[:1].state) if enrollments else False

    # ------------------------------------------------------------------
    # Scoring
    # ------------------------------------------------------------------
    def _outreach_update_score(self, score):
        for lead in self:
            best = max([score] + lead.outreach_enrollment_ids.mapped('score'))
            vals = {'outreach_score': best}
            priority = '3' if best >= 60 else '2' if best >= 30 else '1' if best >= 10 else False
            if priority and priority > (lead.priority or '0'):
                vals['priority'] = priority
            lead.write(vals)

    # ------------------------------------------------------------------
    # AI research
    # ------------------------------------------------------------------
    def _outreach_ai_research(self):
        service = self.env['outreach.ai.service']
        industries = self.env['outreach.industry'].search([])
        products = self.env['outreach.product'].search([])
        for lead in self:
            title = desc = text = ''
            if lead.website:
                try:
                    title, desc, text = fetch_website_text(lead.website)
                except Exception as exc:  # noqa: BLE001
                    _logger.info('Website fetch failed for lead %s: %s', lead.id, exc)
            if not text and not lead.partner_name and not lead.description:
                raise UserError(_('Not enough information to research "%s" (add a website or company name).',
                                  lead.display_name))
            prompt = '\n\n'.join(filter(None, [
                'Analyse this prospect company for a B2B IT services firm in Oman.',
                'Company name: %s' % (lead.partner_name or lead.name),
                'Contact: %s - %s' % (lead.contact_name or '', lead.function or ''),
                'Country / city: %s %s' % (lead.country_id.name or '', lead.city or ''),
                'Website title: %s' % title if title else '',
                'Website description: %s' % desc if desc else '',
                'Website text (truncated):\n%s' % text if text else 'Website could not be read.',
                'Our industries (pick the closest exact name or empty): %s' % ', '.join(industries.mapped('name')),
                'Our solutions (exact names):\n%s' % '\n'.join(
                    '- %s: %s' % (p.name, p.tagline or '') for p in products),
                'Return ONLY JSON: {"summary": "3-5 factual sentences about what the company does, size signals, '
                'markets", "industry": "exact industry name from the list or empty", "pain_points": ["..."], '
                '"personalization_hooks": ["specific facts usable in a cold email opener"], '
                '"recommended_solutions": ["exact solution names"], "fit_score": 0-100, "fit_reason": "..."}. '
                'Do not invent facts that are not supported by the text.',
            ]))
            _content, data, _log = service._chat(
                [{'role': 'system', 'content': 'You are a precise B2B market research analyst. '
                                               'You only state facts supported by the provided material.'},
                 {'role': 'user', 'content': prompt}],
                purpose='research', record=lead, temperature=0.2)
            vals = {
                'outreach_research': data.get('summary') or '',
                'outreach_pain_points': '\n'.join('- %s' % p for p in (data.get('pain_points') or [])),
                'outreach_hooks': '\n'.join('- %s' % p for p in (data.get('personalization_hooks') or [])),
                'outreach_research_date': fields.Datetime.now(),
                'outreach_fit_reason': data.get('fit_reason') or '',
            }
            try:
                vals['outreach_fit_score'] = max(0, min(100, int(data.get('fit_score') or 0)))
            except (TypeError, ValueError):
                pass
            industry_name = (data.get('industry') or '').strip().lower()
            if industry_name and not lead.outreach_industry_id:
                match = industries.filtered(lambda i: i.name.lower() == industry_name)[:1]
                if match:
                    vals['outreach_industry_id'] = match.id
            names = [n.lower() for n in (data.get('recommended_solutions') or []) if isinstance(n, str)]
            recommended = products.filtered(lambda p: p.name.lower() in names)
            if recommended:
                vals['outreach_product_ids'] = [(6, 0, recommended.ids)]
            lead.write(vals)
        return True

    def action_outreach_research(self):
        if len(self) > 20:
            raise UserError(_('Please research at most 20 leads at a time.'))
        self._outreach_ai_research()
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'title': _('AI research complete'), 'type': 'success',
                       'message': _('%s lead(s) analysed.', len(self)),
                       'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}},
        }

    def action_outreach_enroll(self):
        return {
            'type': 'ir.actions.act_window', 'res_model': 'outreach.enroll.wizard', 'view_mode': 'form',
            'target': 'new', 'context': {'default_lead_ids': [(6, 0, self.ids)]},
        }

    def action_view_outreach(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Outreach Journeys'), 'res_model': 'outreach.enrollment',
            'view_mode': 'list,form', 'domain': [('lead_id', '=', self.id)],
        }

    # ------------------------------------------------------------------
    # Mail hooks: inbound replies & bounces
    # ------------------------------------------------------------------
    def _message_post_after_hook(self, message, msg_values):
        result = super()._message_post_after_hook(message, msg_values)
        if message.message_type == 'email' and self.outreach_enrollment_ids:
            try:
                self._outreach_handle_inbound(message)
            except Exception:  # noqa: BLE001
                _logger.exception('AI Outreach: failed to register inbound email on lead %s', self.id)
        return result

    def _outreach_handle_inbound(self, message):
        self.ensure_one()
        author_users = message.author_id.user_ids
        if author_users and any(not u.share for u in author_users):
            return  # internal user writing by email, not the prospect
        sender = email_normalize(message.email_from or '')
        enrollments = self.sudo().outreach_enrollment_ids.filtered(lambda e: e.state != 'queued')
        matching = enrollments.filtered(lambda e: e.email == sender) or enrollments
        target = matching.sorted('write_date', reverse=True)[:1]
        if target:
            target._register_inbound(message)

    def _message_receive_bounce(self, email, partner):
        result = super()._message_receive_bounce(email, partner)
        email = email_normalize(email or '')
        enrollments = self.sudo().outreach_enrollment_ids.filtered(
            lambda e: e.email == email and e.state not in ('bounced', 'queued'))
        enrollments._mark_bounced()
        return result

    def _outreach_debug_json(self):  # pragma: no cover - developer helper
        self.ensure_one()
        return json.dumps({'id': self.id, 'email': self.email_from})
