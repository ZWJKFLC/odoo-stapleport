from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import urlencode

from odoo import Command
from odoo.addons.payment.tests.http_common import PaymentHttpCommon
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged
from odoo.tools.mail import is_html_empty

from .. import epay


ORIGIN = 'https://pay.example.org'
STORE = 'https://store.example.org'
KEY = 'x' * 32
TRADE = 'a' * 32
LINK = ORIGIN + '/pay/' + 'b' * 32


def fx(age=0):
    stamp = datetime.now(timezone.utc).date() - timedelta(days=age)
    return dict(currency='EUR', date=stamp.isoformat(), usd='1.0707')


def signed(tx, **values):
    data = dict(pid='250', type='usdt', name=epay.NAME, money='1.06',
                trade_no=TRADE, out_trade_no=tx.stapleport_order,
                trade_status='TRADE_SUCCESS', sign_type='MD5')
    data.update(values)
    return dict(data, sign=epay.sign(data, KEY))


def checkout_form(tx):
    asset = 'usdt' if tx.stapleport_quote['network'] == 'bsc' else 'usdsp'
    data = signed(tx, trade_status='CHECKOUT', type=asset)
    data.pop('name')
    data['sign'] = epay.sign(data, KEY)
    return data


def paid(tx):
    return dict(code=1, status=1, pid=250, trade_no=TRADE, out_trade_no=tx.stapleport_order,
                name=epay.NAME, money='1.06', type='usdt', network='bsc',
                currency='USDT', collect_status='paid')


@tagged('post_install', '-at_install')
class TestStapleport(PaymentHttpCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.provider = cls._prepare_provider('stapleport', update_values={
            'stapleport_origin': ORIGIN, 'stapleport_store': STORE,
            'stapleport_pid': '250', 'stapleport_key': KEY,
        })
        cls.payment_method_id = cls.env.ref('payment_stapleport.payment_method_stapleport').id
        cls.amount = 0.99

    def _checkout(self, live=True, **values):
        if live:
            self.provider.state = 'enabled'
        tx = self._create_transaction('redirect', **values)
        result = dict(code=1, trade_no=TRADE, payurl=LINK)
        with patch.object(epay, 'request_json', side_effect=[fx(4), result, result]) as remote:
            for _ in range(2):
                html = tx._get_processing_values()['redirect_form_html']
                self.assertIn(LINK, html)
                self.assertNotIn(KEY, html)
            self.assertEqual(remote.call_args_list[0].args, (ORIGIN + '/fx/eur',))
            self.assertEqual(remote.call_args_list[1], remote.call_args_list[2])
            url, data = remote.call_args.args
            self.assertEqual(url, ORIGIN + '/mapi.php')
            self.assertEqual(data['money'], '1.06')
            self.assertEqual(data['type'], 'usdt' if live else 'usdsp')
            self.assertEqual(data['sign'], epay.sign(data, KEY))
            self.assertEqual(data['notify_url'], STORE + epay.NOTIFY)
            self.assertEqual(data['return_url'], STORE + epay.RETURN)
        self.assertEqual(tx.provider_reference, TRADE)
        self.assertEqual(tx.state, 'draft')
        return tx

    def test_protocol(self):
        data = dict(money='1.06', pid='250', type='usdsp', empty='', sign_type='MD5', zero='0')
        self.assertEqual(epay.sign(data, KEY), 'b9c35792083c0bb77fcb50e1b0111225')
        for network, asset, signature in (
            ('bsc', 'usdt', 'be4b3e29ab47e5955419dd821023f45b'),
            ('sp-testnet', 'usdsp', 'f704dacc0f89c1730f2aaeb7db03a00e'),
        ):
            form = dict(pid='250', type=asset, trade_no=TRADE, out_trade_no='b' * 32,
                        money='1.06', trade_status='CHECKOUT', sign_type='MD5', sign=signature)
            epay.verify_checkout(form, KEY, 'b' * 32, TRADE,
                                 dict(pid='250', network=network, money='1.06'))
        gateway = self.provider._stapleport_gateway()
        with patch.object(epay, 'request_json') as remote:
            self.assertEqual(gateway.quote('12.30', 'USD')['money'], '12.30')
            for amount, currency in [('0', 'EUR'), ('0.001', 'USD'), ('1', 'GBP')]:
                with self.assertRaises(epay.GatewayError):
                    gateway.quote(amount, currency)
            remote.assert_not_called()
            for invalid in (fx(5), fx(-1), dict(fx(), usd='0.0'), dict(fx(), currency='GBP'),
                            dict(fx(), date='2026-02-30')):
                remote.return_value = invalid
                with self.assertRaises(epay.GatewayError):
                    gateway.quote('1', 'EUR')

    def test_method_and_configuration(self):
        self.assertIn(self.payment_method_id, self.provider.payment_method_ids.ids)
        self.assertEqual(set(self.provider.available_currency_ids.mapped('name')), {'USD', 'EUR'})
        with self.assertRaises(ValidationError):
            self.provider.stapleport_origin = 'http://pay.example.org'

    def test_checkout_notice(self):
        html = self.env['ir.ui.view']._render_template('payment.method_form', {
            'pm_sudo': self.env['payment.method'].browse(self.payment_method_id),
            'providers_sudo': self.provider,
            'mode': 'payment',
            'is_selected': True,
            'is_html_empty': is_html_empty,
            'show_tokenize_input_mapping': {self.provider.id: False},
        })
        self.assertIn('By continuing with Collect', html)
        self.assertIn('Wallet addresses and transfers are public', html)
        self.assertNotIn(KEY, html)

    def test_redirect_host_is_fixed(self):
        tx = self._create_transaction('redirect', currency_id=self.currency_usd.id)
        result = dict(code=1, trade_no=TRADE, payurl=LINK + '?leak=1')
        with patch.object(epay, 'request_json', return_value=result), self.assertRaises(ValidationError):
            tx._get_processing_values()

    def test_testnet_never_completes(self):
        tx = self._checkout(live=False)
        response = self.url_open(epay.PREFLIGHT, data=checkout_form(tx), headers={'X-Collect-Checkout': '1'})
        self.assertEqual((response.status_code, response.text), (200, 'payable'))
        with patch.object(epay, 'request_json') as remote:
            for mode in ('test', 'enabled'):
                self.provider.state = mode
                with self.assertRaises(epay.GatewayError):
                    tx._handle_notification_data('stapleport', signed(tx))
            remote.assert_not_called()
        self.assertEqual(tx.state, 'draft')

    def test_mode_change_before_checkout(self):
        tx = self._create_transaction('redirect')
        self.provider.state = 'enabled'
        with patch.object(epay, 'request_json') as remote, self.assertRaises(ValidationError):
            tx._get_processing_values()
        remote.assert_not_called()

    def test_canceled_payment_cannot_be_completed(self):
        tx = self._checkout()
        tx._set_canceled()
        with patch.object(epay, 'request_json') as remote, self.assertRaises(epay.GatewayError):
            tx._handle_notification_data('stapleport', signed(tx))
        remote.assert_not_called()
        self.assertEqual(tx.state, 'cancel')

    def test_signed_mismatch_or_invalid_signature(self):
        tx = self._checkout()
        with patch.object(epay, 'request_json') as remote:
            for data in (signed(tx, type='usdsp'), signed(tx, money='1.07'), signed(tx, pid='1'),
                         signed(tx, param=''), signed(tx, trade_no='f' * 32),
                         dict(signed(tx), sign='0' * 32), signed(tx, sign_type='SHA256')):
                with self.assertRaises(epay.GatewayError):
                    tx._handle_notification_data('stapleport', data)
            tx.amount = 1
            with self.assertRaises(epay.GatewayError):
                tx._handle_notification_data('stapleport', signed(tx))
            remote.assert_not_called()
        self.assertEqual(tx.state, 'draft')

    def test_recheck_required(self):
        tx = self._checkout()
        with patch.object(epay, 'request_json') as remote:
            for mismatch in (dict(status=0, collect_status='test_paid'), dict(collect_status='review'),
                             dict(money='1.07'), dict(currency='USDSP'), dict(network='sp-testnet'),
                             dict(type='usdsp'), dict(pid=251), dict(code=0), dict(status=True),
                             dict(out_trade_no='e' * 32), dict(trade_no='c' * 32)):
                remote.return_value = dict(paid(tx), **mismatch)
                with self.assertRaises(epay.GatewayError):
                    tx._handle_notification_data('stapleport', signed(tx))
            remote.side_effect = epay.GatewayError()
            with self.assertRaises(epay.GatewayError):
                tx._handle_notification_data('stapleport', signed(tx))
        self.assertEqual(tx.state, 'draft')

    def test_return_duplicate_and_replay(self):
        tx = self._checkout()
        data = signed(tx)
        with patch.object(epay, 'request_json', return_value=paid(tx)) as remote:
            response = self.url_open(epay.RETURN + '?' + urlencode(data), allow_redirects=False, timeout=45)
            self.assertEqual(response.status_code, 303)
            self.assertTrue(response.headers['Location'].endswith('/payment/status'))
            duplicate = list(data.items()) + [('money', '1.06')]
            self.assertEqual(self.url_open(epay.NOTIFY + '?' + urlencode(duplicate)).status_code, 400)
            self.assertEqual(tx.state, 'draft')
            remote.assert_not_called()
            for _ in range(2):
                response = self.url_open(epay.NOTIFY + '?' + urlencode(data))
                self.assertEqual((response.status_code, response.text), (200, 'success'))
                self.assertEqual(tx.state, 'done')
            url, query = remote.call_args.args
            self.assertEqual(url, ORIGIN + '/api.php')
            self.assertEqual(query['sign'], epay.sign(query, KEY))
            self.assertEqual(query['out_trade_no'], tx.stapleport_order)
            self.assertEqual(query['trade_no'], TRADE)

    def _sale(self, amount=None):
        if 'sale.order' not in self.env:
            self.skipTest('Install Sales to exercise order reconciliation.')
        price = amount or self.amount
        pricelist = self.env['product.pricelist'].create({
            'name': 'Collect EUR', 'currency_id': self.currency_euro.id,
        })
        product = self.env['product.product'].create({'name': 'Collect product'})
        order = self.env['sale.order'].create({
            'partner_id': self.partner.id, 'pricelist_id': pricelist.id,
            'order_line': [Command.create({
                'product_id': product.id, 'product_uom_qty': 1, 'price_unit': price,
                'tax_id': [Command.clear()],
            })],
        })
        self.assertEqual(order.amount_total, price)
        return order

    def test_preflight_is_signed_and_read_only(self):
        tx = self._checkout()
        headers = {'X-Collect-Checkout': '1'}
        data = checkout_form(tx)
        wrong = dict(data, money='1.07')
        wrong['sign'] = epay.sign(wrong, KEY)
        with patch.object(epay, 'request_json') as remote:
            self.assertEqual(self.url_open(epay.PREFLIGHT, data=data).status_code, 400)
            for invalid in (signed(tx), dict(data, sign='0' * 32), wrong,
                            list(data.items()) + [('money', '1.06')]):
                response = self.url_open(epay.PREFLIGHT, data=invalid, headers=headers)
                self.assertEqual(response.status_code, 400)
            response = self.url_open(epay.PREFLIGHT, data=data, headers=headers)
            self.assertEqual((response.status_code, response.text), (200, 'payable'))
            self.assertEqual(tx.state, 'draft')
            tx._set_canceled()
            response = self.url_open(epay.PREFLIGHT, data=data, headers=headers)
            self.assertEqual((response.status_code, response.text), (200, 'blocked'))
            remote.assert_not_called()

    def test_disable_allows_verification_but_guards_open_trade(self):
        tx = self._checkout()
        with self.assertRaises(ValidationError):
            self.provider.state = 'test'
        self.provider.state = 'disabled'
        self.assertIsNone(tx._stapleport_payable())
        headers = {'X-Collect-Checkout': '1'}
        response = self.url_open(epay.PREFLIGHT, data=checkout_form(tx), headers=headers)
        self.assertEqual((response.status_code, response.text), (503, 'retry'))
        self.provider.state = 'enabled'
        response = self.url_open(epay.PREFLIGHT, data=checkout_form(tx), headers=headers)
        self.assertEqual((response.status_code, response.text), (200, 'payable'))
        self.provider.state = 'disabled'
        for update in ({'state': 'test'}, {'stapleport_key': 'y' * 32},
                       {'stapleport_pid': '251'}, {'stapleport_store': 'https://other.example.org'},
                       {'stapleport_origin': 'https://new.example.org'}):
            with self.assertRaises(ValidationError):
                self.provider.write(update)
        with patch.object(epay, 'request_json', return_value=paid(tx)):
            tx._handle_notification_data('stapleport', signed(tx))
        self.assertEqual(tx.state, 'done')
        self.provider.stapleport_key = 'y' * 32

    def test_only_admin_can_close_unpaid_draft(self):
        tx = self._checkout()
        with self.assertRaises(AccessError):
            tx.with_user(self.portal_user).action_stapleport_close()
        tx.with_user(self.admin_user).action_stapleport_close()
        self.assertEqual(tx.state, 'cancel')
        self.provider.state = 'disabled'
        self.provider.stapleport_key = 'y' * 32

    def test_sale_cancel_during_gateway_verification(self):
        order = self._sale()
        tx = self._checkout(sale_order_ids=[Command.set(order.ids)])

        def cancel_while_verifying(*args):
            order.state = 'cancel'
            return paid(tx)

        with patch.object(epay, 'request_json', side_effect=cancel_while_verifying) as remote:
            with self.assertRaises(epay.GatewayError):
                tx._handle_notification_data('stapleport', signed(tx))
            remote.assert_called_once()
        self.assertEqual(tx.state, 'draft')

    def test_sale_canceled_before_rendering(self):
        order = self._sale()
        tx = self._checkout(sale_order_ids=[Command.set(order.ids)])
        order.state = 'cancel'
        self.assertFalse(tx._stapleport_payable())
        with patch.object(epay, 'request_json') as remote, self.assertRaises(ValidationError):
            tx._get_processing_values()
        remote.assert_not_called()

    def test_sale_price_expiry_and_removal(self):
        order = self._sale()
        tx = self._checkout(sale_order_ids=[Command.set(order.ids)])
        order.order_line.price_unit = self.amount + 1
        self.assertFalse(tx._stapleport_payable())
        with patch.object(epay, 'request_json', return_value=paid(tx)), self.assertRaises(epay.GatewayError):
            tx._handle_notification_data('stapleport', signed(tx))
        self.assertEqual(tx.state, 'draft')
        order.order_line.price_unit = self.amount
        self.assertTrue(tx._stapleport_payable())
        order.validity_date = datetime.now(timezone.utc).date() - timedelta(days=1)
        self.assertFalse(tx._stapleport_payable())
        order.validity_date = False
        tx.sale_order_ids = [Command.clear()]
        self.assertFalse(tx._stapleport_payable())

    def test_sale_other_provider_keeps_native_flow(self):
        order = self._sale()
        tx = self._checkout(sale_order_ids=[Command.set(order.ids)])
        other = self._create_transaction(
            'redirect', provider_id=self.dummy_provider.id, payment_method_id=self.payment_method.id,
            reference=self.reference + ' 2', sale_order_ids=[Command.set(order.ids)],
        )
        self.assertFalse(tx._stapleport_payable())
        self.assertIn('redirect_form_html', other._get_processing_values())
        self.assertTrue(other._set_done())
        with patch.object(epay, 'request_json', return_value=paid(tx)), self.assertRaises(epay.GatewayError):
            tx._handle_notification_data('stapleport', signed(tx))
        self.assertEqual((tx.state, other.state), ('draft', 'done'))

    def test_sale_second_live_checkout_rejected(self):
        order = self._sale()
        tx = self._checkout(sale_order_ids=[Command.set(order.ids)])
        other = self._create_transaction('redirect', reference=self.reference + ' 2',
                                         sale_order_ids=[Command.set(order.ids)])
        with patch.object(epay, 'request_json') as remote, self.assertRaises(ValidationError):
            other._get_processing_values()
        remote.assert_not_called()
        self.assertFalse(other.stapleport_order)
        other._set_canceled()
        self.assertTrue(tx._stapleport_payable())

    def test_sale_existing_quote_verified_once(self):
        order = self._sale()
        tx = self._checkout(sale_order_ids=[Command.set(order.ids)])
        legacy = dict(tx.stapleport_quote)
        legacy.pop('sales')
        tx.stapleport_quote = legacy
        with patch.object(epay, 'request_json', return_value=paid(tx)):
            for _ in range(2):
                tx._handle_notification_data('stapleport', signed(tx))
        order.invalidate_recordset()
        self.assertEqual(tx.state, 'done')
        self.assertEqual(order.amount_paid, self.amount)
        self.assertFalse(tx._stapleport_payable())

    def test_sale_prepayment_matches_quote(self):
        order = self._sale(1.98)
        order.write({'require_payment': True, 'prepayment_percent': 0.5})
        tx = self._checkout(sale_order_ids=[Command.set(order.ids)])
        self.assertTrue(tx._stapleport_payable())
        order.prepayment_percent = 0.75
        self.assertFalse(tx._stapleport_payable())
        order.prepayment_percent = 0.5
        with patch.object(epay, 'request_json', return_value=paid(tx)):
            tx._handle_notification_data('stapleport', signed(tx))
        self.assertEqual(tx.state, 'done')
