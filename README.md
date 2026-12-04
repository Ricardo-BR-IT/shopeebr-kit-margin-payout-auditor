# ShopeeBR Kit Margin & Payout Auditor (SHOPEE)

Automates strict financial reconciliation by calculating exact Shopee Brazil commissions (14% base + 6% Frete Grátis + fixed fee), factoring in Shopee Ads ROAS breakeven, and syncing multi-item kit SKU stock deductions via live Webhooks.

- **Live Cloud Console & OAuth Install:** https://www.cronorio.com.br/platform-hub/apps/shopee/shopeebr-kit-margin-payout-auditor
- **REST Execution Endpoint:** `https://www.cronorio.com.br/platform-hub/api/shopee/shopeebr-kit-margin-payout-auditor/execute`
- **Webhook Receiver:** `https://www.cronorio.com.br/platform-hub/webhooks/shopee/shopeebr-kit-margin-payout-auditor`
- **Commercial License (Stripe / PIX):** https://www.cronorio.com.br/venture-studio/apps/shopeebr-kit-margin-payout-auditor/checkout.php?plan=Pro&amount=79

## Run Tests Locally
```bash
pytest test_handler.py -v
```
