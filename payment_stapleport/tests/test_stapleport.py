from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import urlencode

from odoo.addons.payment.tests.http_common import PaymentHttpCommon
from odoo.exceptions import ValidationError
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

    def _checkout(self, live=True):
        if live:
            self.provider.state = 'enabled'
        tx = self._create_transaction('redirect')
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
