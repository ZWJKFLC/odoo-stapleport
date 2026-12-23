import hashlib
import hmac
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_CEILING

import requests


NOTIFY = '/payment/stapleport/notify'
PREFLIGHT = '/payment/stapleport/preflight'
RETURN = '/payment/stapleport/return'
NAME = 'Odoo payment'
CENT = Decimal('0.01')
ID = re.compile('[0-9a-f]{32}')
ORIGIN = re.compile(r'https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}')


class GatewayError(Exception):
    pass


def verify_checkout(data, key, order_id, trade, quote):
    require(key and trade and quote)
    expected = dict(pid=quote['pid'], type='usdt' if quote['network'] == 'bsc' else 'usdsp',
                    out_trade_no=order_id, trade_no=trade, money=quote['money'],
                    trade_status='CHECKOUT', sign_type='MD5')
    signature = data.get('sign', '')
    require(isinstance(signature, str) and ID.fullmatch(signature)
            and data == dict(expected, sign=signature)
            and hmac.compare_digest(signature, sign(expected, key)))


def require(condition):
    if not condition:
        raise GatewayError()


def check_origin(origin):
    require(ORIGIN.fullmatch(origin or '') and not origin.endswith(('.localhost', '.local', '.internal')))


def sign(data, key):
    raw = '&'.join(f'{k}={v}' for k, v in sorted(data.items()) if k not in ('sign', 'sign_type') and v != '')
    return hashlib.md5((raw + key).encode()).hexdigest()


def request_json(url, data=None):
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.request(
                'GET' if data is None else 'POST', url, data=data,
                timeout=(2, 4), allow_redirects=False,
            )
            require(response.status_code == 200)
            result = response.json()
            require(isinstance(result, dict))
            return result
    except (requests.RequestException, ValueError):
        raise GatewayError() from None


def amount_text(value):
    amount = Decimal(str(value))
    require(amount.is_finite() and 0 < amount < 10**12 and amount == amount.quantize(CENT))
    return format(amount, '.2f')


@dataclass(frozen=True)
class Gateway:
    origin: str
    pid: str
    key: str = field(repr=False)
    network: str

    def __post_init__(self):
        check_origin(self.origin)
        require(re.fullmatch('[1-9][0-9]{0,11}', self.pid or ''))
        require(re.fullmatch('[!-~]{32,128}', self.key or ''))
        require(self.network in ('bsc', 'sp-testnet'))

    def quote(self, amount, currency):
        original = amount_text(amount)
        require(currency in ('USD', 'EUR'))
        rate, stamp = '1', ''
        if currency == 'EUR':
            fx = request_json(self.origin + '/fx/eur')
            rate, stamp = fx.get('usd'), fx.get('date')
            require(fx.get('currency') == 'EUR' and isinstance(rate, str)
                    and re.fullmatch(r'[0-9]{1,2}\.[0-9]{1,8}', rate) and Decimal(rate) > 0)
            require(isinstance(stamp, str) and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', stamp))
            try:
                age = (datetime.now(timezone.utc).date() - date.fromisoformat(stamp)).days
            except ValueError:
                raise GatewayError() from None
            require(0 <= age <= 4)
        money = (Decimal(original) * Decimal(rate)).quantize(CENT, rounding=ROUND_CEILING)
        return dict(amount=original, currency=currency, rate=rate, date=stamp, money=amount_text(money),
                    network=self.network, origin=self.origin, pid=self.pid)

    def _post(self, path, **data):
        data.update(pid=self.pid)
        result = request_json(self.origin + path, dict(data, sign_type='MD5', sign=sign(data, self.key)))
        require(type(result.get('code')) is int and result['code'] == 1)
        return result

    def create(self, order_id, quote, notify, back):
        require(ID.fullmatch(order_id) and quote['pid'] == self.pid and quote['origin'] == self.origin
                and quote['network'] == self.network)
        result = self._post(
            '/mapi.php', type='usdt' if self.network == 'bsc' else 'usdsp',
            out_trade_no=order_id, money=quote['money'], name=NAME,
            notify_url=notify, return_url=back, clientip='127.0.0.1',
        )
        trade, url = result.get('trade_no'), result.get('payurl')
        prefix = self.origin + '/pay/'
        require(isinstance(trade, str) and ID.fullmatch(trade))
        require(isinstance(url, str) and url.startswith(prefix) and ID.fullmatch(url[len(prefix):]))
        return trade, url

    def verify(self, data, order_id, trade, quote):
        require(self.network == quote['network'] == 'bsc' and quote['pid'] == self.pid
                and quote['origin'] == self.origin)
        expected = dict(pid=self.pid, type='usdt', out_trade_no=order_id, trade_no=trade,
                        money=quote['money'], name=NAME, trade_status='TRADE_SUCCESS', sign_type='MD5')
        signature = data.get('sign', '')
        require(isinstance(signature, str) and ID.fullmatch(signature)
                and data == dict(expected, sign=signature)
                and hmac.compare_digest(signature, sign(expected, self.key)))
        result = self._post('/api.php', act='order', out_trade_no=order_id, trade_no=trade)
        require(type(result.get('status')) is int and result['status'] == 1
                and type(result.get('pid')) is int and result['pid'] == int(self.pid)
                and result.get('network') == 'bsc' and result.get('currency') == 'USDT'
                and result.get('collect_status') == 'paid'
                and all(result.get(k) == expected[k] for k in ('trade_no', 'out_trade_no', 'money', 'type', 'name')))
