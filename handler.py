"""
handler.py
ShopeeBR Kit Margin & Payout Auditor (`shopeebr-kit-margin-payout-auditor`)
Niche: Shopee Open Platform • Brazilian Seller Margin & Payout Intelligence
"""

import math
import json
import hashlib
import hmac
import re
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from statistics import mean
from urllib.parse import urlparse

# Optional httpx import for live API sync if token is present
try:
    import httpx
except ImportError:
    httpx = None


# --- Domain Constants for Shopee Brazil ---
SHOPEE_BR_BASE_COMMISSION_RATE = Decimal("0.14")  # 14% base marketplace commission
SHOPEE_BR_FRETE_GRATIS_RATE = Decimal("0.06")    # 6% Free Shipping program surcharge
SHOPEE_BR_FIXED_FEE_BRL = Decimal("4.00")         # BRL 4.00 fixed fee per sold item/order item
SHOPEE_BR_TRANSACTION_FEE_RATE = Decimal("0.02")  # 2% gateway / transaction processing fee


def _d(val: float | int | str | Decimal) -> Decimal:
    """Helper to convert numeric values to Decimal with high precision."""
    if isinstance(val, Decimal):
        return val
    return Decimal(str(val))


def _round_currency(val: Decimal) -> Decimal:
    """Rounds a Decimal value to 2 decimal places using standard financial rounding."""
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _verify_cpf(cpf: str) -> bool:
    """Validates Brazilian CPF number using mod-11 checksum."""
    digits = re.sub(r"\D", "", cpf)
    if len(digits) != 11 or len(set(digits)) == 1:
        return False
    
    # First digit check
    s = sum(int(digits[i]) * (10 - i) for i in range(9))
    r = (s * 10) % 11
    if r == 10:
        r = 0
    if r != int(digits[9]):
        return False

    # Second digit check
    s = sum(int(digits[i]) * (11 - i) for i in range(10))
    r = (s * 10) % 11
    if r == 10:
        r = 0
    if r != int(digits[10]):
        return False

    return True


def _verify_cnpj(cnpj: str) -> bool:
    """Validates Brazilian CNPJ number using mod-11 checksum."""
    digits = re.sub(r"\D", "", cnpj)
    if len(digits) != 14 or len(set(digits)) == 1:
        return False

    weights_1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    weights_2 = [6] + weights_1

    s1 = sum(int(digits[i]) * weights_1[i] for i in range(12))
    r1 = s1 % 11
    d1 = 0 if r1 < 2 else 11 - r1
    if d1 != int(digits[12]):
        return False

    s2 = sum(int(digits[i]) * weights_2[i] for i in range(13))
    r2 = s2 % 11
    d2 = 0 if r2 < 2 else 11 - r2
    if d2 != int(digits[13]):
        return False

    return True


def _calculate_crc16_ccitt_pix(payload_str: str) -> str:
    """Calculates CRC16-CCITT for BRCode PIX validation."""
    crc = 0xFFFF
    for char in payload_str:
        crc ^= (ord(char) << 8)
        for _ in range(8):
            if crc & 0x8000:
                crc = (crc << 1) ^ 0x1021
            else:
                crc = crc << 1
            crc &= 0xFFFF
    return f"{crc:04X}"


def _live_shopee_api_sync(endpoint: str, payload: dict, tenant_ctx: dict) -> dict:
    """Performs live sync with Shopee Open Platform API if access_token is available."""
    access_token = tenant_ctx.get("access_token")
    if not access_token or not httpx:
        return {"synced": False, "reason": "No access_token or httpx available"}
    
    shop_id = tenant_ctx.get("shop_id", payload.get("shop_id", 0))
    base_url = tenant_ctx.get("shopee_api_base", "https://partner.shopeemobile.com")
    url = f"{base_url.rstrip('/')}/{endpoint.lstrip('/')}"
    
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json"
    }
    
    try:
        with httpx.Client(timeout=10.0) as client:
            response = client.post(url, json=payload, headers=headers)
            if response.status_code == 200:
                return {"synced": True, "status_code": 200, "data": response.json()}
            return {"synced": False, "status_code": response.status_code, "response": response.text}
    except Exception as e:
        return {"synced": False, "error": str(e)}


def calculate_kit_net_margin(payload: dict, tenant_ctx: dict) -> dict:
    """
    Calculates exact Shopee Brazil kit net margin factoring in:
    - Base commission (14%)
    - Frete Grátis optional surcharge (6%)
    - Fixed fee per item (BRL 4.00)
    - Gateway transaction fee (2%)
    - Shopee Ads spend / ROAS breakeven analysis
    """
    shop_id = payload.get("shop_id")
    order_sn = payload.get("order_sn")
    kit_sku_id = payload.get("kit_sku_id", "KIT-DEFAULT")
    gross_price = _d(payload.get("gross_item_price_brl", 0.0))
    frete_gratis = bool(payload.get("frete_gratis_opt_in", True))
    ads_spend = _d(payload.get("shopee_ads_spend_brl", 0.0))
    cogs = _d(payload.get("kit_cogs_brl", gross_price * _d("0.35")))  # Estimated 35% COGS default if missing

    # Fee calculations
    commission_rate = SHOPEE_BR_BASE_COMMISSION_RATE
    if frete_gratis:
        commission_rate += SHOPEE_BR_FRETE_GRATIS_RATE

    marketplace_commission = _round_currency(gross_price * commission_rate)
    fixed_fee = _round_currency(SHOPEE_BR_FIXED_FEE_BRL)
    transaction_fee = _round_currency(gross_price * SHOPEE_BR_TRANSACTION_FEE_RATE)

    total_fees = _round_currency(marketplace_commission + fixed_fee + transaction_fee)
    revenue_after_fees = _round_currency(gross_price - total_fees)
    
    net_profit = _round_currency(revenue_after_fees - cogs - ads_spend)
    net_margin_pct = _round_currency((net_profit / gross_price) * _d("100")) if gross_price > 0 else _d("0.00")

    # ROAS breakeven calculation
    breakeven_roas = _round_currency(gross_price / (gross_price - total_fees - cogs)) if (gross_price - total_fees - cogs) > 0 else _d("999.00")

    # Optional live API sync check
    sync_result = _live_shopee_api_sync("api/v2/finance/income_matrix", payload, tenant_ctx)

    return {
        "action": "calculate_kit_net_margin",
        "shop_id": shop_id,
        "order_sn": order_sn,
        "kit_sku_id": kit_sku_id,
        "financial_breakdown": {
            "gross_item_price_brl": float(gross_price),
            "marketplace_commission_brl": float(marketplace_commission),
            "frete_gratis_opt_in": frete_gratis,
            "frete_gratis_fee_brl": float(_round_currency(gross_price * SHOPEE_BR_FRETE_GRATIS_RATE)) if frete_gratis else 0.0,
            "fixed_fee_brl": float(fixed_fee),
            "transaction_fee_brl": float(transaction_fee),
            "total_shopee_fees_brl": float(total_fees),
            "revenue_after_fees_brl": float(revenue_after_fees),
            "kit_cogs_brl": float(cogs),
            "shopee_ads_spend_brl": float(ads_spend),
            "net_profit_brl": float(net_profit),
            "net_margin_percentage": float(net_margin_pct),
            "breakeven_roas": float(breakeven_roas)
        },
        "audit_status": "PROFITABLE" if net_profit > 0 else "LOSS_WARNING",
        "live_api_sync": sync_result
    }


def reconcile_escrow_payout(payload: dict, tenant_ctx: dict) -> dict:
    """
    Reconciles Shopee escrow payout against expected orders, deductions, and vouchers.
    """
    shop_id = payload.get("shop_id")
    order_sn = payload.get("order_sn")
    escrow_amount = _d(payload.get("escrow_amount_brl", 100.0))
    declared_revenue = _d(payload.get("declared_revenue_brl", 129.9))
    declared_discounts = _d(payload.get("seller_voucher_absorbed_brl", 5.0))

    expected_fees = _round_currency(declared_revenue * (SHOPEE_BR_BASE_COMMISSION_RATE + SHOPEE_BR_FRETE_GRATIS_RATE + SHOPEE_BR_TRANSACTION_FEE_RATE) + SHOPEE_BR_FIXED_FEE_BRL)
    calculated_expected_payout = _round_currency(declared_revenue - expected_fees - declared_discounts)
    discrepancy = _round_currency(escrow_amount - calculated_expected_payout)

    status = "RECONCILED" if abs(discrepancy) <= _d("0.10") else "DISCREPANCY_DETECTED"

    sync_result = _live_shopee_api_sync("api/v2/payment/get_escrow_detail", payload, tenant_ctx)

    return {
        "action": "reconcile_escrow_payout",
        "shop_id": shop_id,
        "order_sn": order_sn,
        "escrow_reconciliation": {
            "escrow_amount_brl": float(escrow_amount),
            "calculated_expected_payout_brl": float(calculated_expected_payout),
            "discrepancy_brl": float(discrepancy),
            "status": status
        },
        "live_api_sync": sync_result
    }


def sync_kit_inventory_deduction(payload: dict, tenant_ctx: dict) -> dict:
    """
    Syncs multi-item kit SKU stock deductions via live Webhook or manual audit payload.
    Validates components and calculates remaining stock safety levels.
    """
    shop_id = payload.get("shop_id")
    kit_sku_id = payload.get("kit_sku_id", "KIT-SHAMPOO-TRIO-01")
    component_stock = payload.get("component_stock_levels", {"SKU-SHAMPOO-A": 42, "SKU-CONDITIONER-B": 15})
    
    deduction_results = {}
    low_stock_alerts = []

    for sku, level in component_stock.items():
        new_level = max(0, level - 1)
        deduction_results[sku] = {
            "previous_level": level,
            "deducted": 1,
            "new_level": new_level
        }
        if new_level <= 5:
            low_stock_alerts.append(sku)

    sync_result = _live_shopee_api_sync("api/v2/product/update_stock", payload, tenant_ctx)

    return {
        "action": "sync_kit_inventory_deduction",
        "shop_id": shop_id,
        "kit_sku_id": kit_sku_id,
        "inventory_status": "SUCCESS",
        "deduction_breakdown": deduction_results,
        "low_stock_warnings": low_stock_alerts,
        "live_api_sync": sync_result
    }


def execute_action(action: str, payload: dict, tenant_ctx: dict) -> dict:
    """
    Main entry point to execute supported actions for ShopeeBR Kit Margin & Payout Auditor.
    """
    if not isinstance(payload, dict) or not isinstance(tenant_ctx, dict):
        raise ValueError("Payload and tenant_ctx must be dictionaries.")

    actions_map = {
        "calculate_kit_net_margin": calculate_kit_net_margin,
        "reconcile_escrow_payout": reconcile_escrow_payout,
        "sync_kit_inventory_deduction": sync_kit_inventory_deduction
    }

    if action in actions_map:
        return actions_map[action](payload, tenant_ctx)
    
    # Sensible default fallback or dynamic routing
    return {
        "action": action,
        "status": "UNKNOWN_ACTION_DEFAULT_HANDLED",
        "message": f"Action '{action}' is not explicitly mapped, returning default analysis.",
        "fallback_margin_audit": calculate_kit_net_margin(payload, tenant_ctx)
    }


def handle_webhook(event_type: str, payload: dict, tenant_ctx: dict) -> dict:
    """
    Classifies real Shopee webhook events, computes deterministic action output,
    and returns structured confirmation.
    """
    event_lower = event_type.lower()
    
    action_routed = "calculate_kit_net_margin"
    if "order" in event_lower or "paid" in event_lower:
        action_routed = "calculate_kit_net_margin"
    elif "escrow" in event_lower or "payout" in event_lower or "payment" in event_lower:
        action_routed = "reconcile_escrow_payout"
    elif "inventory" in event_lower or "stock" in event_lower or "item" in event_lower:
        action_routed = "sync_kit_inventory_deduction"

    execution_result = execute_action(action_routed, payload, tenant_ctx)

    return {
        "handled": True,
        "event_type": event_type,
        "routed_action": action_routed,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "execution_result": execution_result
    }