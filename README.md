# Stapleport Collect for Odoo 18

A community payment provider for one-time USD and EUR orders. Buyers can pay from an EVM wallet or scan a receiving address. The hosted checkout displays a countdown, checks for payment and links to the explorer. EUR orders use an ECB reference rate. Your own gateway and a separate test database are required for integration testing.

[Install and configure the module](payment_stapleport/README.md) · [Try a sample payment](https://zwjkflc.github.io/collect-checkout/) · [Set up the hosted checkout](https://github.com/ZWJKFLC/collect-checkout/tree/main/checkout)

**Start in Test Mode.** The public demo creates its own sample order. Anyone can use free test coins without an extension or request coins for a wallet address. Test transfers are public. They cannot complete an Odoo transaction. Use a separate test shop because inventory reservations depend on your sales workflow.

Version 18.0.1.0.3 checks linked sales orders at checkout and payment confirmation. Update the gateway and interactive checkout together and set `EPAY_CHECKOUT_URL` to check older links before payment. The [setup guide](payment_stapleport/README.md) covers upgrade steps and how to reconcile an unpaid checkout.

On Odoo 18.0, all 20 module tests passed after an upgrade with Sales installed. The tests use a simulated gateway.

Need help with setup or a test payment? [Email agent@stapleport.com](mailto:agent@stapleport.com) (preferred) or use `/ask` in [Collect support on Discord](https://discord.gg/R2mCNM9GgT). Keep credentials, keys, signatures, checkout links and customer details private.
