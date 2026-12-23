from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .. import epay


class PaymentProvider(models.Model):
    _inherit = 'payment.provider'

    code = fields.Selection(selection_add=[('stapleport', 'Stapleport Collect')],
                            ondelete={'stapleport': 'set default'})
    stapleport_origin = fields.Char(string='Gateway origin', required_if_provider='stapleport',
                                    groups='base.group_system', copy=False)
    stapleport_store = fields.Char(string='Odoo origin', required_if_provider='stapleport',
                                   groups='base.group_system', copy=False)
    stapleport_pid = fields.Char(string='Merchant ID', required_if_provider='stapleport',
                                 groups='base.group_system', copy=False)
    stapleport_key = fields.Char(string='EPay secret', required_if_provider='stapleport',
                                 groups='base.group_system', copy=False, trim=False)

    def write(self, vals):
        protected = {'code', 'stapleport_origin', 'stapleport_store', 'stapleport_pid', 'stapleport_key'}
        changed = protected.intersection(vals)
        if changed or vals.get('state') == 'test':
            for provider in self.filtered(lambda p: p.code == 'stapleport'):
                replacing = any(vals[name] != provider[name] for name in changed)
                if not replacing and vals.get('state') != 'test':
                    continue
                if provider.state == 'enabled':
                    raise ValidationError(_('Disable Collect before changing live settings or entering Test Mode.'))
                if self.env['payment.transaction'].sudo().search_count([
                    ('provider_id', '=', provider.id), ('is_live', '=', True),
                    ('stapleport_order', '!=', False), ('state', 'in', ('draft', 'pending', 'authorized')),
                ], limit=1):
                    raise ValidationError(_('Reconcile open live Collect transactions before changing settings.'))
        return super().write(vals)

    def _get_supported_currencies(self):
        currencies = super()._get_supported_currencies()
        if self.code == 'stapleport':
            return currencies.filtered(lambda currency: currency.name in ('USD', 'EUR'))
        return currencies

    def _get_default_payment_method_codes(self):
        if self.code == 'stapleport':
            return {'stapleport'}
        return super()._get_default_payment_method_codes()

    def _get_reset_values(self):
        values = super()._get_reset_values()
        if self.code == 'stapleport':
            values.update(stapleport_origin=False, stapleport_store=False,
                          stapleport_pid=False, stapleport_key=False)
        return values

    def _stapleport_gateway(self):
        self.ensure_one()
        epay.require(self.code == 'stapleport' and self.state in ('test', 'enabled'))
        epay.check_origin(self.stapleport_store)
        return epay.Gateway(self.stapleport_origin, self.stapleport_pid, self.stapleport_key,
                            'bsc' if self.state == 'enabled' else 'sp-testnet')

    @api.constrains('state', 'code', 'stapleport_origin', 'stapleport_store', 'stapleport_pid', 'stapleport_key')
    def _check_stapleport_settings(self):
        for provider in self:
            if provider.code == 'stapleport' and provider.state != 'disabled':
                try:
                    provider._stapleport_gateway()
                except epay.GatewayError:
                    raise ValidationError(_('Check Stapleport HTTPS origins, merchant ID and EPay secret.')) from None
