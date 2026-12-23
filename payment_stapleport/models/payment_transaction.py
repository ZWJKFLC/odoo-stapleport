import secrets

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .. import epay


class PaymentTransaction(models.Model):
    _inherit = 'payment.transaction'

    stapleport_order = fields.Char(string='EPay order', readonly=True, copy=False)
    stapleport_trade = fields.Char(string='EPay trade', readonly=True, copy=False)
    stapleport_quote = fields.Json(string='Stapleport quote', readonly=True, copy=False)

    stapleport_live = fields.Boolean(string='Live Collect payment', readonly=True, copy=False)

    _sql_constraints = [
        ('stapleport_order_unique', 'UNIQUE(stapleport_order)', 'Duplicate EPay order.'),
        ('stapleport_trade_unique', 'UNIQUE(stapleport_trade)', 'Duplicate EPay trade.'),
    ]

    @api.model
    def _get_specific_create_values(self, provider_code, values):
        result = super()._get_specific_create_values(provider_code, values)
        if provider_code == 'stapleport':
            provider = self.env['payment.provider'].browse(values['provider_id'])
            result['stapleport_live'] = provider.state == 'enabled'
        return result

    def _stapleport_lock(self):
        self.ensure_one()
        self.env.cr.execute(
            'SELECT id FROM payment_transaction WHERE id = %s FOR UPDATE SKIP LOCKED', (self.id,),
        )
        return bool(self.env.cr.fetchone())

    def _stapleport_lock_tx(self):
        self.ensure_one()
        epay.require(self._stapleport_lock())
        self.invalidate_recordset()

    def action_stapleport_close(self):
        self.ensure_one()
        if not self.env.user.has_group('base.group_system'):
            raise AccessError(_('Only a system administrator can close a Collect checkout.'))
        self.check_access('write')
        try:
            self._stapleport_lock_tx()
            epay.require(self.provider_code == 'stapleport' and self.stapleport_order
                         and self.state == 'draft' and self._set_canceled())
        except epay.GatewayError:
            raise ValidationError(_('This checkout cannot be closed. Refresh the transaction.')) from None

    def _stapleport_gateway(self, verifying=False):
        provider = self.provider_id
        epay.require(self.operation == 'online_redirect' and self.payment_method_code == 'stapleport'
                     and not self.tokenize and not self.token_id and self.provider_code == 'stapleport')
        if verifying and self.stapleport_live and provider.state == 'disabled':
            return epay.Gateway(provider.stapleport_origin, provider.stapleport_pid,
                                provider.stapleport_key, 'bsc')
        epay.require(self.stapleport_live == (provider.state == 'enabled'))
        return provider._stapleport_gateway()

    def _stapleport_sales(self):
        quote = self.stapleport_quote or {}
        if 'sale_order_ids' not in self._fields or not self.sale_order_ids:
            return None if quote.get('sales') else []
        orders = self.sale_order_ids.sorted('id')
        self.env.cr.execute(
            'SELECT id FROM sale_order WHERE id IN %s ORDER BY id FOR UPDATE SKIP LOCKED',
            (tuple(orders.ids),),
        )
        epay.require(len(self.env.cr.fetchall()) == len(orders))
        orders.invalidate_recordset()
        peers = orders.transaction_ids - self
        if peers:
            self.env.cr.execute(
                'SELECT id FROM payment_transaction WHERE id IN %s ORDER BY id FOR SHARE SKIP LOCKED',
                (tuple(peers.ids),),
            )
            epay.require(len(self.env.cr.fetchall()) == len(peers))
            peers.invalidate_recordset()
        for other in peers:
            if other.state in ('cancel', 'error') or other.operation == 'validation':
                continue
            if other.state == 'pending' or other.id > self.id:
                return None
            if (other.state == 'draft' and other.stapleport_trade
                    and other.stapleport_live and self.stapleport_live):
                return None
        currency = self.currency_id
        sales = []
        remaining = 0
        for order in orders:
            if (order.state not in ('draft', 'sent', 'sale') or order.is_expired
                    or order.currency_id != currency or order.company_id != self.company_id
                    or self not in order.transaction_ids
                    or currency.compare_amounts(order.amount_total, order.amount_paid) <= 0):
                return None
            sales.append([order.id, currency.round(order.amount_total),
                          currency.round(order.amount_paid), order.partner_invoice_id.id])
            remaining += order.amount_total - order.amount_paid
        if 'sales' in quote and sales != quote['sales']:
            return None
        if currency.compare_amounts(self.amount, remaining) != 0:
            if (len(orders) != 1 or self.amount > remaining or orders.state == 'sale'
                    or not orders.require_payment or (quote and 'sales' not in quote)
                    or currency.compare_amounts(
                        self.amount + orders.amount_paid, orders._get_prepayment_required_amount(),
                    ) != 0):
                return None
        return sales

    def _stapleport_payable(self):
        self._stapleport_lock_tx()
        if self.state != 'draft' or self.stapleport_trade != self.provider_reference:
            return False
        try:
            self._stapleport_gateway(verifying=True)
            self._stapleport_check_quote(self.stapleport_quote)
        except epay.GatewayError:
            return False
        if self._stapleport_sales() is None:
            return False
        return None if self.provider_id.state == 'disabled' else True

    def _stapleport_check_quote(self, quote):
        epay.require(quote and quote['amount'] == epay.amount_text(self.amount)
                     and quote['currency'] == self.currency_id.name
                     and quote['store'] == self.provider_id.stapleport_store
                     and quote['origin'] == self.provider_id.stapleport_origin
                     and quote['pid'] == self.provider_id.stapleport_pid
                     and quote['network'] == ('bsc' if self.stapleport_live else 'sp-testnet'))

    def _get_specific_rendering_values(self, processing_values):
        if self.provider_code != 'stapleport':
            return super()._get_specific_rendering_values(processing_values)

        try:
            self._stapleport_lock_tx()
            epay.require(self.state == 'draft')
            self.env.cr.execute(
                'SELECT id FROM payment_provider WHERE id = %s FOR SHARE SKIP LOCKED',
                (self.provider_id.id,),
            )
            epay.require(self.env.cr.fetchone())
            self.provider_id.invalidate_recordset()
            sales = self._stapleport_sales()
            epay.require(sales is not None)
            gateway = self._stapleport_gateway()
            store = self.provider_id.stapleport_store
            if not self.stapleport_order:
                quote = gateway.quote(self.amount, self.currency_id.name)
                self.write({
                    'stapleport_order': secrets.token_hex(16),
                    'stapleport_quote': dict(quote, store=store, sales=sales),
                })
            self._stapleport_check_quote(self.stapleport_quote)
            trade, url = gateway.create(self.stapleport_order, self.stapleport_quote,
                                        store + epay.NOTIFY, store + epay.RETURN)
            epay.require(not self.stapleport_trade or self.stapleport_trade == trade)
            self.write({'stapleport_trade': trade, 'provider_reference': trade})
            return {'api_url': url}
        except epay.GatewayError:
            raise ValidationError(_('Cannot open Stapleport checkout. If you already paid, contact the merchant.')) from None

    def _process_notification_data(self, payment_data):
        super()._process_notification_data(payment_data)
        if self.provider_code != 'stapleport':
            return

        epay.require(self.stapleport_live and self.state in ('draft', 'done'))
        self._stapleport_check_quote(self.stapleport_quote)
        epay.require(self.stapleport_trade and self.stapleport_trade == self.provider_reference)
        order, trade, quote = self.stapleport_order, self.stapleport_trade, self.stapleport_quote
        self._stapleport_gateway(verifying=True).verify(payment_data, order, trade, quote)
        self._stapleport_lock_tx()
        epay.require(self.state in ('draft', 'done') and self.stapleport_live
                     and self.stapleport_order == order and self.stapleport_quote == quote
                     and self.stapleport_trade == self.provider_reference == trade)
        self._stapleport_check_quote(quote)
        if self.state == 'draft':
            epay.require(self._stapleport_sales() is not None)
            epay.require(self._set_done())
