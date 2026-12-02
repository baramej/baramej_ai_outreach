# -*- coding: utf-8 -*-
from odoo import api, fields, models


class OutreachAiLog(models.Model):
    _name = 'outreach.ai.log'
    _description = 'AI Outreach - xAI Request Log'
    _order = 'id desc'
    _rec_name = 'purpose'

    create_date = fields.Datetime(string='Date', readonly=True, index=True)
    purpose = fields.Selection([
        ('outreach', 'Write outreach email'),
        ('reply', 'Classify & answer reply'),
        ('followup', 'Conversation follow-up'),
        ('research', 'Lead research'),
        ('preview', 'Preview'),
        ('test', 'Connection test'),
        ('other', 'Other'),
    ], required=True, default='other', index=True)
    model = fields.Char()
    prompt_tokens = fields.Integer(aggregator='sum')
    completion_tokens = fields.Integer(aggregator='sum')
    total_tokens = fields.Integer(compute='_compute_total', store=True, aggregator='sum')
    cost = fields.Float(string='Cost (USD)', digits=(12, 6), aggregator='sum')
    duration_ms = fields.Integer(string='Duration (ms)', aggregator='avg')
    status = fields.Selection([('ok', 'Success'), ('error', 'Error')], index=True)
    http_status = fields.Integer()
    error = fields.Text()
    res_model = fields.Char(string='Related Model')
    res_id = fields.Many2oneReference(string='Related Record', model_field='res_model')
    request_preview = fields.Text(string='Request')
    response_preview = fields.Text(string='Response')

    @api.depends('prompt_tokens', 'completion_tokens')
    def _compute_total(self):
        for log in self:
            log.total_tokens = log.prompt_tokens + log.completion_tokens

    def action_open_record(self):
        self.ensure_one()
        if not (self.res_model and self.res_id):
            return False
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.res_model,
            'res_id': self.res_id,
            'view_mode': 'form',
        }

    @api.autovacuum
    def _gc_old_logs(self):
        days = self.env['outreach.ai.service']._param_int('log_retention_days', 90) or 90
        limit = fields.Datetime.subtract(fields.Datetime.now(), days=days)
        self.sudo().search([('create_date', '<', limit)], limit=5000).unlink()
