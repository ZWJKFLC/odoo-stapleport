import secrets

from odoo import _, fields, models
from odoo.exceptions import ValidationError

from .. import epay


class PaymentTransaction(models.Model):
    _inherit = 'payment.transaction'

    stapleport_order = fields.Char(string='EPay order', readonly=True, copy=False)
    stapleport_trade = fields.Char(string='EPay trade', readonly=True, copy=False)
    stapleport_quote = fields.Json(string='Stapleport quote', readonly=True, copy=False)

    _stapleport_order_unique = models.Constraint('UNIQUE(stapleport_order)', 'Duplicate EPay order.')
    _stapleport_trade_unique = models.Constraint('UNIQUE(stapleport_trade)', 'Duplicate EPay trade.')

    def _stapleport_gateway(self):
        epay.require(self.operation == 'online_redirect' and self.payment_method_code == 'stapleport'
                     and not self.tokenize and not self.token_id
                     and self.is_live == (self.provider_id.state == 'enabled'))
        return self.provider_id._stapleport_gateway()

    def _stapleport_check_quote(self, quote):
        epay.require(quote and quote['amount'] == epay.amount_text(self.amount)
                     and quote['currency'] == self.currency_id.name
                     and quote['store'] == self.provider_id.stapleport_store)

    def _get_specific_rendering_values(self, processing_values):
        if self.provider_code != 'stapleport':
            return super()._get_specific_rendering_values(processing_values)

        try:
            epay.require(self.try_lock_for_update() and self.state == 'draft')
            gateway = self._stapleport_gateway()
            store = self.provider_id.stapleport_store
            if not self.stapleport_order:
                quote = gateway.quote(self.amount, self.currency_id.name)
                self.write({
                    'stapleport_order': secrets.token_hex(16),
                    'stapleport_quote': dict(quote, store=store),
                })
            self._stapleport_check_quote(self.stapleport_quote)
            trade, url = gateway.create(self.stapleport_order, self.stapleport_quote,
                                        store + epay.NOTIFY, store + epay.RETURN)
            epay.require(not self.stapleport_trade or self.stapleport_trade == trade)
            self.write({'stapleport_trade': trade, 'provider_reference': trade})
            return {'api_url': url}
        except epay.GatewayError:
            raise ValidationError(_('Cannot open Stapleport checkout. If you already paid, contact the merchant.')) from None

    def _extract_amount_data(self, payment_data):
        if self.provider_code != 'stapleport':
            return super()._extract_amount_data(payment_data)
        return None

    def _apply_updates(self, payment_data):
        if self.provider_code != 'stapleport':
            return super()._apply_updates(payment_data)

        self.ensure_one()
        epay.require(self.is_live and self.state in ('draft', 'done'))
        self._stapleport_check_quote(self.stapleport_quote)
        epay.require(self.stapleport_trade and self.stapleport_trade == self.provider_reference)
        self._stapleport_gateway().verify(
            payment_data, self.stapleport_order, self.stapleport_trade, self.stapleport_quote,
        )
        epay.require(self.try_lock_for_update() and self.state in ('draft', 'done'))
        if self.state == 'draft':
            epay.require(self._set_done())
