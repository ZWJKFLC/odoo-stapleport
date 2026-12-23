from odoo import http
from odoo.http import request

from .. import epay


class StapleportController(http.Controller):
    @http.route(epay.NOTIFY, type='http', auth='public', methods=['GET'], save_session=False)
    def notify(self, **kwargs):
        try:
            args = request.httprequest.args
            epay.require(len(request.httprequest.query_string) <= 8192
                         and all(len(values) == 1 for _, values in args.lists()))
            order = args.get('out_trade_no', '')
            epay.require(epay.ID.fullmatch(order))
            tx = request.env['payment.transaction'].sudo().search([
                ('provider_code', '=', 'stapleport'), ('stapleport_order', '=', order),
            ])
            epay.require(len(tx) == 1)
            with request.env.cr.savepoint():
                tx._handle_notification_data('stapleport', args.to_dict())
                epay.require(tx.state == 'done')
        except epay.GatewayError:
            return self._reply('fail', 400)
        return self._reply('success', 200)

    @http.route(epay.PREFLIGHT, type='http', auth='public', methods=['POST'], csrf=False, save_session=False)
    def preflight(self, **kwargs):
        try:
            req = request.httprequest
            epay.require(req.headers.get('X-Collect-Checkout') == '1'
                         and req.mimetype == 'application/x-www-form-urlencoded'
                         and not req.query_string and 0 < (req.content_length or 0) <= 8192)
            args = req.form
            order = args.get('out_trade_no', '')
            epay.require(epay.ID.fullmatch(order) and all(len(values) == 1 for _, values in args.lists()))
            tx = request.env['payment.transaction'].sudo().search([
                ('provider_code', '=', 'stapleport'), ('stapleport_order', '=', order),
            ])
            epay.require(len(tx) == 1)
            epay.verify_checkout(args.to_dict(), tx.provider_id.stapleport_key,
                                 order, tx.stapleport_trade, tx.stapleport_quote)
            payable = tx._stapleport_payable()
            if payable is None:
                return self._reply('retry', 503)
            return self._reply('payable' if payable else 'blocked', 200)
        except epay.GatewayError:
            return self._reply('fail', 400)

    @staticmethod
    def _reply(body, status):
        return request.make_response(body, status=status, headers=[
            ('Content-Type', 'text/plain; charset=utf-8'), ('Cache-Control', 'no-store'),
        ])

    @http.route(epay.RETURN, type='http', auth='public', methods=['GET'], save_session=False)
    def payment_return(self, **kwargs):
        response = request.redirect('/payment/status')
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Cache-Control'] = 'no-store'
        return response
