{
    'name': 'Payment Provider: Stapleport Collect',
    'summary': 'One-time USD and EUR payments through a self-hosted Collect checkout',
    'description': (
        'Redirect buyers to a merchant-hosted Stapleport Collect checkout. '
        'Test Mode uses native USDSP on Stapleport Testnet and keeps transactions unpaid. '
        'Live mode accepts USDT on BNB Smart Chain only after a verified notification and order query.'
    ),
    'version': '19.0.1.0.0',
    'author': 'Stapleport',
    'website': 'https://collect.stapleport.com',
    'category': 'Accounting/Payment Providers',
    'license': 'LGPL-3',
    'depends': ['payment'],
    'data': [
        'views/payment_provider.xml',
        'data/payment_provider.xml',
    ],
    'post_init_hook': 'post_init_hook',
    'uninstall_hook': 'uninstall_hook',
    'installable': True,
}
