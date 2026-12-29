# Stapleport Collect for Odoo 18

This payment provider sends buyers to an interactive checkout on the merchant's own gateway. It supports one-time redirect payments for USD and EUR transactions. Odoo keeps the original order currency and amount. The gateway collects the quoted asset. The module does not store wallet keys.

| Odoo provider state | Gateway network | Asset | Odoo outcome |
| --- | --- | --- | --- |
| Disabled | No new checkout | None | Existing live transactions can still receive verified payments |
| Test Mode | `sp-testnet` (78756) | Native test USDSP | Stays unpaid, even after `test_paid` |
| Enabled | `bsc` (56) | Real USDT on BNB Smart Chain | Done only after a signed notification and a matching server query |

## Install

Use an Odoo 18 installation that allows custom Python modules. Start with an isolated staging database, a test gateway and shipping disabled. The add-on depends on Odoo's `payment` module and the Python packages distributed with Odoo.

1. Download [odoo-stapleport](https://github.com/ZWJKFLC/odoo-stapleport/tree/18.0) and copy the complete `payment_stapleport` directory into your custom add-ons directory. The manifest must be at `/opt/odoo/custom-addons/payment_stapleport/__manifest__.py` if using the example path.
2. Add `/opt/odoo/custom-addons` to the existing `addons_path` in your Odoo configuration and restart Odoo.
3. As an administrator, enable developer mode, open Apps, update the apps list, remove the Apps search filter and install **Collect USDT Checkout**. For a command-line install with the same configuration and the service stopped, use the following command as the Odoo service user.

```sh
odoo-bin -c /etc/odoo.conf -d staging -i payment_stapleport --stop-after-init
```

Back up the database and filestore before upgrades. Replace `-i` with `-u` when updating the module and restart the service.

## Configure the gateway

Install [Collect EPay 0.1.1](https://github.com/ZWJKFLC/collect-downloads/releases/download/2026-12-23/stapleport-collect-epay-0.1.1.zip) with [interactive checkout 1.0.1](https://github.com/ZWJKFLC/collect-checkout/tree/main/checkout) on Node.js 24. Rebuild the checkout and start it with its `server.mjs` entry point. The static demo cannot accept orders from Odoo. Serve the checkout assets, `/pay/*`, `/status/*`, `/fx/eur`, `/mapi.php` and `/api.php` from the same gateway origin.

Set the merchant ID, random shared secret, public treasury address and private persistent database according to the gateway README. Use these example settings with your own domains.

```ini
EPAY_NETWORK=sp-testnet
EPAY_ORIGIN=https://pay.example.org
EPAY_NOTIFY_URL=https://store.example.org/payment/stapleport/notify
EPAY_CHECKOUT_URL=https://store.example.org/payment/stapleport/preflight
EPAY_RETURN_URL=https://store.example.org/payment/stapleport/return
```

When upgrading, install the Odoo update first. Upgrade both gateway components and set `EPAY_CHECKOUT_URL` to activate the signed order check before payment. Keep the existing merchant credentials and gateway database. Keep the legacy checkout override off. Older gateways can still send notifications, but an outdated link may continue to show payment details. Never use a previously copied address to retry an order.

Use lowercase HTTPS hostnames on the default port with no trailing slash. Odoo must reach the gateway directly over HTTPS. The module ignores environment proxy settings and rejects HTTP redirects. Route all three Odoo endpoints to the correct database without redirects or authentication challenges. Live notifications require a public IPv4 address and a valid TLS certificate.

Keep the database, WAL and secret outside the web root. Restrict administrator and backup access. The EPay secret is stored in Odoo's database. Never enter a seed phrase or a wallet key. Disable caching and redact checkout URLs, GET query strings, request bodies and signatures in proxies, application logs and tracing. In Odoo, suppress Werkzeug access logs with `--log-handler=werkzeug:WARNING`. Apply rate limits to public endpoints. Back up both databases consistently to preserve order history.

## Configure Odoo

Open **Payment Providers** from the configuration menu in Website or Accounting. Select **Stapleport Collect** for the correct company and choose **Test Mode**. A system administrator must enter the credentials.

| Field | Example or source |
| --- | --- |
| Gateway origin | `https://pay.example.org` |
| Odoo origin | `https://store.example.org` |
| Merchant ID | Gateway `EPAY_PID`, 1–12 digits with no leading zero |
| EPay secret | Gateway `EPAY_KEY`, 32–128 printable ASCII characters without spaces |

Save and check that the Stapleport payment method is active. Enable the required USD or EUR currencies. Check website visibility and any company, country, journal or amount restrictions. Publish only to your isolated test store during testing.

## Check a payment

Create a small EUR order and choose Stapleport Collect. Check the network, amount, address and expiry before sending. The checkout supports wallet connection, address copying and an address-only QR code. For eligible test orders it also offers an automatic test payment using a temporary browser wallet, subject to faucet limits. Transactions and wallet addresses are public. Stop if the wallet reports a mismatch.

The gateway reports a verified sandbox payment as `collect_status=test_paid` and `status=0`. It sends no paid notification and offers no success return link. The Odoo transaction stays in draft and must never trigger fulfillment. Check the explorer and gateway status before retrying an interrupted payment. A new Odoo transaction can create a separate invoice.

For live use, provision a separate gateway, database, merchant ID, secret, treasury and store configuration. Review the deployment and test callbacks in staging first. Set `EPAY_NETWORK=bsc` on the live gateway and choose **Enabled** on the matching Odoo provider. Buyers need BNB for gas. Allow for network and settlement costs. Keep the original settings available until all outstanding orders are reconciled.

## Handle changed orders and open checkouts

When Sales is installed, the module checks linked sales orders before opening checkout, on signed preflight requests and again before marking a payment done. It checks the order, company, currency, total, payments already recorded and invoice address. It accepts the outstanding balance or an agreed quotation deposit. Orders that are canceled, expired, paid or superseded by a newer payment attempt can block a link. Confirm this on a second, unpaid staging quotation by canceling it and reopening its link. The gateway should withhold the payment details.

If money was already sent, check the gateway and chain before creating another transaction or shipping. Reconcile any payment against the current order manually if automatic confirmation was blocked. Review open orders before upgrading. Older transactions do not have a saved order snapshot, so the module uses the current linked orders and their outstanding balance. Review older deposits separately.

To change live credentials, domains or switch to Test Mode, first disable Collect and save. Leave the original gateway running until you reconcile all open live payments. Odoo can still verify live payment notifications that are already queued. For open live links, the gateway pauses payment instructions and retries the order check while Collect is disabled. This also pauses new confirmations on the gateway. To resume, re-enable Collect with the original settings while the link is valid. Check the gateway and chain for any transfer that needs manual review. For an expired, unpaid link only, check the gateway and chain for late transfers. A system administrator can then open the draft payment transaction and choose **Close unpaid Collect checkout**. This cancels the local transaction. Any later transfer requires manual review. Once all open live transactions are resolved, change the settings and save.

## Pricing and settlement

USD uses one payment unit per dollar. For EUR, Odoo requests the gateway's ECB reference rate from `GET /fx/eur`. Missing, invalid, future or older-than-four-UTC-day rates prevent checkout. Odoo rounds the converted amount up to the next cent when necessary. For example, EUR 0.99 at 1.0707 USD per EUR becomes 1.06 payment units. Merchants bear exchange risk.

The transaction stores a random EPay order ID and a fixed quote. Rendering the same transaction again reuses those terms. Administrators can inspect the quote and provider reference on the payment transaction. EPay receives a generic payment label and a loopback placeholder for the required client IP field.

The browser return only opens the Odoo payment status page. The notification handler verifies the EPay V1 signature, exact fields and local quote, then sends a signed order query. Both IDs, merchant, amount, label, asset, network and paid state must match. A verified retry cannot complete the same transaction twice. Failed, expired or disputed payments require reconciliation. Monitor gateway notification retries and Odoo's payment post-processing jobs. Confirmation covers the invoice payment. Treasury settlement and accounting reconciliation are separate.

This module does not implement tokenization, subscriptions, manual capture or refunds.

## Data shared at checkout

The payment form explains the data transfer before the buyer continues with Collect. The merchant gateway receives the quoted amount, asset, random order ID, merchant ID, generic label, return and notification URLs, a loopback IP placeholder and a request signature. The verification request includes the gateway trade ID. The module omits customer names, email addresses and line items from these requests. The gateway sees the browser IP on redirect. Blockchain transfers and wallet addresses are public.

## Support

Need help with setup or a test payment? [Email agent@stapleport.com](mailto:agent@stapleport.com) (preferred) or use `/ask` in [Collect support on Discord](https://discord.gg/R2mCNM9GgT). Keep credentials, keys, signatures, checkout links and customer details private.

## Run the tests

Use a disposable database and the same add-ons path. The suite exercises the Odoo models, rendered redirect form and HTTP routes. Gateway responses are simulated and no funds are needed. Include Sales for the order tests. Installing the payment module on its own skips those tests.

```sh
odoo-bin -c /etc/odoo.conf -d stapleport_test -i sale,payment_stapleport \
  --without-demo=all --test-tags=/payment_stapleport --stop-after-init \
  --log-handler=werkzeug:WARNING
```

Licensed under LGPL version 3. See [LICENSE](LICENSE) and [COPYING](COPYING).
