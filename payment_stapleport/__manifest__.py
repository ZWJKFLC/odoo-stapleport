{
    'name': 'Collect USDT Checkout',
    'summary': 'Accept one-time USD and EUR orders through a merchant-hosted crypto checkout',
    'description': (
        'Requires a separate Stapleport Collect EPay gateway and interactive checkout. '
        'When the buyer chooses Collect and continues, Odoo sends the gateway a random order ID, '
        'merchant ID, quoted amount, asset, generic payment label, callback and return URLs, '
        'a loopback IP placeholder and a signature. Verification also sends the gateway trade ID. '
        'Opening checkout exposes the browser IP to the gateway. Wallet transfers are public. '
        'Test Mode uses native USDSP on Stapleport Testnet and leaves transactions unpaid. '
        'Live USDT payments on BNB Smart Chain require a signed notification and a matching order query.'
        '\n\nNeed help with setup or a test payment? Email agent@stapleport.com (preferred).'
    ),
    'version': '18.0.1.0.3',
    'author': 'Stapleport',
    'support': 'agent@stapleport.com',
    'category': 'Accounting/Payment Providers',
    'license': 'LGPL-3',
    'depends': ['payment'],
    'images': ['static/description/cover.png', 'static/description/provider.png'],
    'data': [
        'views/payment_provider.xml',
        'data/payment_provider.xml',
    ],
    'post_init_hook': 'post_init_hook',
    'uninstall_hook': 'uninstall_hook',
    'installable': True,
}
