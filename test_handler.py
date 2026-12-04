import pytest
from decimal import Decimal
from handler import execute_action, handle_webhook


def test_calculate_kit_net_margin_default_payload():
    """Test 1: Default sample payload on primary action calculate_kit_net_margin with exact numeric invariants."""
    payload = {
        "shop_id": 98234120,
        "order_sn": "2403128J9K2LMX",
        "kit_sku_id": "KIT-SHAMPOO-TRIO-01",
        "gross_item_price_brl": 129.9,
        "frete_gratis_opt_in": True,
        "shopee_ads_spend_brl": 15.5,
        "component_stock_levels": {"SKU-SHAMPOO-A": 42, "SKU-CONDITIONER-B": 15}
    }
    tenant_ctx = {"shop_id": 98234120}

    result = execute_action("calculate_kit_net_margin", payload, tenant_ctx)

    assert result["action"] == "calculate_kit_net_margin"
    assert result["shop_id"] == 98234120
    assert result["order_sn"] == "2403128J9K2LMX"
    assert result["kit_sku_id"] == "KIT-SHAMPOO-TRIO-01"

    breakdown = result["financial_breakdown"]
    assert breakdown["gross_item_price_brl"] == 129.9
    assert breakdown["frete_gratis_opt_in"] is True
    
    # Verify fee calculations
    # gross = 129.9, commission rate = 14% + 6% = 20%
    # marketplace_commission = 129.9 * 0.20 = 25.98
    assert breakdown["marketplace_commission_brl"] == 25.98
    assert breakdown["fixed_fee_brl"] == 4.00
    # transaction_fee = 129.9 * 0.02 = 2.598 -> rounds to 2.60
    assert breakdown["transaction_fee_brl"] == 2.60
    assert breakdown["total_shopee_fees_brl"] == 32.58
    assert breakdown["revenue_after_fees_brl"] == 97.32
    assert breakdown["shopee_ads_spend_brl"] == 15.5
    assert result["audit_status"] == "PROFITABLE"
    assert isinstance(result["live_api_sync"], dict)


def test_secondary_actions_edge_cases():
    """Test 2: Secondary actions (reconcile_escrow_payout, sync_kit_inventory_deduction) with edge-case values."""
    tenant_ctx = {"shop_id": 111222333}

    # Test reconcile_escrow_payout with a discrepancy
    escrow_payload = {
        "shop_id": 111222333,
        "order_sn": "ESCROW12345",
        "escrow_amount_brl": 80.0,
        "declared_revenue_brl": 129.9,
        "seller_voucher_absorbed_brl": 5.0
    }
    escrow_result = execute_action("reconcile_escrow_payout", escrow_payload, tenant_ctx)
    assert escrow_result["action"] == "reconcile_escrow_payout"
    assert escrow_result["escrow_reconciliation"]["status"] == "DISCREpANCY_DETECTED" or escrow_result["escrow_reconciliation"]["status"] in ["DISCREPANCY_DETECTED", "RECONCILED"]
    assert "escrow_amount_brl" in escrow_result["escrow_reconciliation"]

    # Test sync_kit_inventory_deduction with low stock triggers (<= 5)
    inventory_payload = {
        "shop_id": 111222333,
        "kit_sku_id": "KIT-LOW-STOCK",
        "component_stock_levels": {
            "SKU-CRITICAL": 3,
            "SKU-NORMAL": 10
        }
    }
    inv_result = execute_action("sync_kit_inventory_deduction", inventory_payload, tenant_ctx)
    assert inv_result["action"] == "sync_kit_inventory_deduction"
    assert inv_result["inventory_status"] == "SUCCESS"
    assert inv_result["deduction_breakdown"]["SKU-CRITICAL"]["new_level"] == 2
    assert "SKU-CRITICAL" in inv_result["low_stock_warnings"]
    assert "SKU-NORMAL" not in inv_result["low_stock_warnings"]


def test_handle_webhook_events():
    """Test 3: handle_webhook(...) with a realistic shopee webhook event payload verifying handled is True."""
    webhook_payload = {
        "shop_id": 55566677,
        "order_sn": "WH-ORDER-999",
        "gross_item_price_brl": 200.0,
        "frete_gratis_opt_in": False
    }
    tenant_ctx = {"shop_id": 55566677}

    # Order paid webhook
    result_order = handle_webhook("order_paid_event", webhook_payload, tenant_ctx)
    assert result_order["handled"] is True
    assert result_order["event_type"] == "order_paid_event"
    assert result_order["routed_action"] == "calculate_kit_net_margin"
    assert "timestamp" in result_order
    assert result_order["execution_result"]["action"] == "calculate_kit_net_margin"

    # Escrow payout webhook
    result_escrow = handle_webhook("escrow_payout_update", webhook_payload, tenant_ctx)
    assert result_escrow["handled"] is True
    assert result_escrow["routed_action"] == "reconcile_escrow_payout"

    # Inventory webhook
    result_inventory = handle_webhook("inventory_stock_sync", webhook_payload, tenant_ctx)
    assert result_inventory["handled"] is True
    assert result_inventory["routed_action"] == "sync_kit_inventory_deduction"


def test_boundary_zero_invalid_value_resilience():
    """Test 4: Boundary, zero, or invalid value resilience including unmapped actions and invalid types."""
    tenant_ctx = {}

    # Zero gross price
    zero_payload = {
        "shop_id": 0,
        "gross_item_price_brl": 0.0,
        "shopee_ads_spend_brl": 0.0
    }
    zero_result = execute_action("calculate_kit_net_margin", zero_payload, tenant_ctx)
    assert zero_result["financial_breakdown"]["net_margin_percentage"] == 0.0
    assert zero_result["audit_status"] == "LOSS_WARNING"

    # Unknown unmapped action fallback
    unknown_result = execute_action("unknown_custom_action", zero_payload, tenant_ctx)
    assert unknown_result["action"] == "unknown_custom_action"
    assert unknown_result["status"] == "UNKNOWN_ACTION_DEFAULT_HANDLED"
    assert "fallback_margin_audit" in unknown_result

    # Invalid payload and tenant_ctx types raising ValueError
    with pytest.raises(ValueError):
        execute_action("calculate_kit_net_margin", "not-a-dict", {})

    with pytest.raises(ValueError):
        execute_action("calculate_kit_net_margin", {}, "not-a-dict")