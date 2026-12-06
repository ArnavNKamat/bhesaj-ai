"""Phase 3 tests: demand forecasting, predictive stockout, expiry intelligence,
analytics routes, role enforcement, facility isolation, and non-mutation guarantees.
"""

import math
from datetime import date, timedelta

from intelligence.expiry import analyze_expiry_for_pair
from intelligence.forecasting import (
    compute_forecast_from_daily_map,
    forecast_for_pair,
)
from intelligence.stockout import calculate_safety_stock, predict_stockout

TODAY = date(2026, 12, 5)


def _daily_series(week1_total, week2_total, week3_total, today=TODAY):
    """Build 21 daily observations ending yesterday whose weekly sums match exact totals."""
    yesterday = today - timedelta(days=1)
    series = {}
    for w_idx, total in enumerate((week1_total, week2_total, week3_total)):
        start = yesterday - timedelta(days=(2 - w_idx) * 7 + 6)
        base, rem = divmod(total, 7)
        for d_off in range(7):
            series[start + timedelta(days=d_off)] = base + (1 if d_off < rem else 0)
    return series


def _forecast_stub(daily_demand, stdev=2.0, has_data=True):
    return {
        "has_sufficient_data": has_data,
        "daily_demand_exact": daily_demand,
        "daily_demand": round(daily_demand, 2),
        "daily_stdev_exact": stdev if has_data else None,
        "confidence": "high" if has_data else "insufficient",
    }


def _batch(qty, days_to_expiry, batch_num="B-1", batch_id=1, fac_id=1, med_id=1, today=TODAY):
    return {
        "id": batch_id,
        "facility_id": fac_id,
        "medicine_id": med_id,
        "batch_number": batch_num,
        "quantity_remaining": qty,
        "expiry_date": (today + timedelta(days=days_to_expiry)).isoformat(),
    }


def _delivery(qty, days_from_today, status="scheduled", delivery_id=1, today=TODAY):
    return {
        "id": delivery_id,
        "quantity": qty,
        "expected_date": (today + timedelta(days=days_from_today)).isoformat(),
        "status": status,
        "supplier_name": "Northwind Medical Supplies",
    }


# -- 1. Forecasting tests ------------------------------------------------------

def test_weighted_moving_average_and_conversions():
    # Example from specification: W1=100, W2=120, W3=150 -> 131.67/wk, 18.81/day
    series = _daily_series(100, 120, 150)
    fc = compute_forecast_from_daily_map(series, today=TODAY)
    assert fc["has_sufficient_data"] is True
    assert fc["confidence"] == "high"
    assert fc["complete_weeks_used"] == 3
    assert fc["weekly_demand"] == 131.67
    assert fc["daily_demand"] == 18.81
    assert fc["monthly_demand"] == round((131.66666666666666 / 7) * 30, 2)


def test_forecasting_missing_oldest_period_uses_remaining_complete_weeks():
    # Only W2 and W3 complete (14 days); W1 has only 3 days (incomplete -> ignored).
    yesterday = TODAY - timedelta(days=1)
    series = _daily_series(70, 140, 210)
    # Remove 4 days from W1 so W1 is incomplete.
    for d_off in range(4):
        del series[yesterday - timedelta(days=20 - d_off)]

    fc = compute_forecast_from_daily_map(series, today=TODAY)
    assert fc["has_sufficient_data"] is True
    assert fc["complete_weeks_used"] == 2
    assert fc["confidence"] == "medium"
    # (1 * 140 + 2 * 210) / 3 = 560 / 3 = 186.67
    assert fc["weekly_demand"] == 186.67


def test_forecasting_incomplete_recent_week_and_partial_today():
    # 21 complete days ending yesterday, PLUS a partial record on TODAY:
    # TODAY must not disturb the 3 complete 7-day periods.
    series = _daily_series(70, 70, 140)
    series[TODAY] = 999
    fc = compute_forecast_from_daily_map(series, today=TODAY)
    expected_weekly = round((1 * 70 + 2 * 70 + 3 * 140) / 6, 2)
    assert fc["weekly_demand"] == expected_weekly

    # Now if only the last 4 days before today exist (incomplete recent week):
    partial_only = {TODAY - timedelta(days=d): 10 for d in range(1, 5)}
    fc_partial = compute_forecast_from_daily_map(partial_only, today=TODAY)
    assert fc_partial["has_sufficient_data"] is False
    assert fc_partial["confidence"] == "insufficient"
    assert fc_partial["daily_demand"] == 0.0

    # If yesterday wasn't logged yet (latest obs = today - 2 days) but 21 consecutive
    # days exist ending today - 2, anchor cleanly on the latest complete week.
    shifted = _daily_series(70, 140, 210, today=TODAY - timedelta(days=1))
    fc_shifted = compute_forecast_from_daily_map(shifted, today=TODAY)
    assert fc_shifted["has_sufficient_data"] is True
    assert fc_shifted["confidence"] == "high"
    assert fc_shifted["weekly_demand"] == round((70 + 280 + 630) / 6, 2)


def test_forecasting_insufficient_and_zero_consumption():
    empty_fc = compute_forecast_from_daily_map({}, today=TODAY)
    assert empty_fc["has_sufficient_data"] is False
    assert empty_fc["confidence"] == "insufficient"
    assert empty_fc["daily_stdev"] is None

    zero_series = _daily_series(0, 0, 0)
    zero_fc = compute_forecast_from_daily_map(zero_series, today=TODAY)
    assert zero_fc["has_sufficient_data"] is True
    assert zero_fc["daily_demand"] == 0.0
    assert zero_fc["weekly_demand"] == 0.0
    assert zero_fc["monthly_demand"] == 0.0


def test_different_facilities_and_medicines_have_distinct_forecasts(db):
    today = date.today()
    fac_pnj_para = forecast_for_pair(db, 1, 1, today=today)   # Panaji Paracetamol (~18/day)
    fac_prn_para = forecast_for_pair(db, 10, 1, today=today)  # Pernem Paracetamol (~6/day)
    fac_pnj_salb = forecast_for_pair(db, 1, 10, today=today)  # Panaji Salbutamol (~1/day)

    assert fac_pnj_para["daily_demand"] != fac_prn_para["daily_demand"]
    assert fac_pnj_para["daily_demand"] > fac_pnj_salb["daily_demand"] * 3


# -- 2. Stockout tests ---------------------------------------------------------

def test_stockout_basic_days_of_supply_zero_demand_and_no_inventory():
    # 40 units / 10 per day = 4 days
    res = predict_stockout([_batch(40, 90)], [], _forecast_stub(10.0), today=TODAY)
    assert res["usable_stock"] == 40
    assert res["basic_days_of_supply"] == 4.0
    assert res["days_remaining"] == 4
    assert res["predicted_stockout_date"] == (TODAY + timedelta(days=4)).isoformat()
    assert res["risk_level"] == "HIGH"

    # Zero demand -> no ZeroDivisionError, SAFE
    zero_res = predict_stockout([_batch(40, 90)], [], _forecast_stub(0.0, stdev=0.0), today=TODAY)
    assert zero_res["basic_days_of_supply"] is None
    assert zero_res["days_remaining"] is None
    assert zero_res["risk_level"] == "SAFE"

    # No usable inventory with positive demand -> Day 0 CRITICAL
    empty_res = predict_stockout([], [], _forecast_stub(5.0), today=TODAY)
    assert empty_res["usable_stock"] == 0
    assert empty_res["days_remaining"] == 0
    assert empty_res["risk_level"] == "CRITICAL"


def test_stockout_excludes_expired_and_cancelled_handles_deliveries():
    # Expired batch (500u) must be ignored; usable batch has 20u at 5/day -> 4 days
    batches = [_batch(500, -1, "EXP-1", 1), _batch(20, 60, "OK-1", 2)]
    cancelled = [_delivery(200, 2, status="cancelled", delivery_id=1)]
    res_no_deliv = predict_stockout(batches, cancelled, _forecast_stub(5.0), today=TODAY)
    assert res_no_deliv["usable_stock"] == 20
    assert res_no_deliv["days_remaining"] == 4

    # Delivery arriving BEFORE stockout (day 2) extends supply past horizon -> SAFE
    arrives_before = [_delivery(400, 2, status="in_transit", delivery_id=2)]
    res_before = predict_stockout(batches, arrives_before, _forecast_stub(5.0), today=TODAY)
    assert res_before["predicted_stockout_date"] is None
    assert res_before["risk_level"] == "SAFE"

    # Delivery arriving AFTER stockout (day 10 > day 4) must NOT prevent earlier stockout
    arrives_after = [_delivery(400, 10, status="scheduled", delivery_id=3)]
    res_after = predict_stockout(batches, arrives_after, _forecast_stub(5.0), today=TODAY)
    assert res_after["days_remaining"] == 4
    assert "after the projected stockout date" in res_after["explanation"]

    # Overdue delayed delivery (day -2) is excluded from projected stock
    overdue_delayed = [_delivery(400, -2, status="delayed", delivery_id=4)]
    res_overdue = predict_stockout(batches, overdue_delayed, _forecast_stub(5.0), today=TODAY)
    assert res_overdue["days_remaining"] == 4
    assert len(res_overdue["overdue_deliveries"]) == 1


def test_stockout_safety_stock_risk_tiers_expiry_mid_horizon_and_insufficient():
    # Safety stock formula: 1.65 * 2.0 * sqrt(7)
    ss = calculate_safety_stock(2.0, lead_time_days=7, z_score=1.65)
    assert ss == round(1.65 * 2.0 * math.sqrt(7), 2)

    # Risk tiers: CRITICAL (<=3), HIGH (<=7), MEDIUM (<=14), LOW (>14), SAFE (no stockout)
    assert predict_stockout([_batch(30, 90)], [], _forecast_stub(10.0), today=TODAY)["risk_level"] == "CRITICAL"
    assert predict_stockout([_batch(60, 90)], [], _forecast_stub(10.0), today=TODAY)["risk_level"] == "HIGH"
    assert predict_stockout([_batch(120, 90)], [], _forecast_stub(10.0), today=TODAY)["risk_level"] == "MEDIUM"

    low_res = predict_stockout([_batch(200, 90)], [], _forecast_stub(10.0, stdev=4.0), today=TODAY)
    assert low_res["risk_level"] == "LOW"
    assert low_res["safety_stock_breach"] is True

    safe_res = predict_stockout([_batch(700, 90)], [], _forecast_stub(10.0, stdev=1.0), today=TODAY)
    assert safe_res["risk_level"] == "SAFE"

    # Batch expires mid-projection: 500 units expire on day 5, demand = 10/day -> stockout on day 6
    expiring_mid = predict_stockout([_batch(500, 5)], [], _forecast_stub(10.0), today=TODAY)
    assert expiring_mid["days_remaining"] == 6
    assert expiring_mid["expired_units_in_horizon"] > 400

    # Insufficient data
    insuff = predict_stockout([_batch(50, 90)], [], _forecast_stub(0.0, has_data=False), today=TODAY)
    assert insuff["risk_level"] == "INSUFFICIENT_DATA"
    assert insuff["safety_stock"] is None


# -- 3. Expiry tests -----------------------------------------------------------

def test_expiry_risk_tiers_and_insufficient_demand_guard():
    fc_high_demand = _forecast_stub(10.0)
    batches = [
        _batch(10, -1, "B-EXP", 1),
        _batch(10, 5, "B-CRIT", 2),
        _batch(10, 12, "B-HIGH", 3),
        _batch(10, 25, "B-WARN", 4),
        _batch(10, 45, "B-UPC", 5),
        _batch(50, 90, "B-SAFE", 6),
    ]
    # Check each tier individually with sufficient demand so earlier batches don't block later ones
    tiers = [
        analyze_expiry_for_pair([b], fc_high_demand, today=TODAY)[0]["expiry_risk"]
        for b in batches
    ]
    assert tiers == ["EXPIRED", "CRITICAL", "HIGH", "WARNING", "UPCOMING", "SAFE"]

    # >60 days away MUST NOT be marked SAFE when demand cannot consume all units before expiry
    slow_demand = _forecast_stub(0.5)
    oversized = analyze_expiry_for_pair([_batch(500, 90, "B-OVER")], slow_demand, today=TODAY)[0]
    assert oversized["expiry_risk"] != "SAFE"
    assert oversized["estimated_wastage"] == 455


def test_expiry_fefo_multiple_batches_zero_demand_and_insufficient_data():
    # Prompt example: Batch 1 = 100u exp +10d, Batch 2 = 200u exp +90d, demand = 5/day
    batches = [
        _batch(100, 10, "LOT-1", 1),
        _batch(200, 90, "LOT-2", 2),
    ]
    results = analyze_expiry_for_pair(batches, _forecast_stub(5.0), today=TODAY)
    by_num = {r["batch_number"]: r for r in results}
    assert by_num["LOT-1"]["estimated_wastage"] == 50
    assert by_num["LOT-2"]["estimated_wastage"] == 0
    assert by_num["LOT-2"]["expiry_risk"] == "SAFE"

    # Zero demand -> all units at risk, not SAFE
    zero_res = analyze_expiry_for_pair([_batch(50, 90, "LOT-Z")], _forecast_stub(0.0), today=TODAY)[0]
    assert zero_res["estimated_wastage"] == 50
    assert zero_res["expiry_risk"] != "SAFE"

    # Insufficient data -> wastage unavailable
    insuff_res = analyze_expiry_for_pair(
        [_batch(50, 90, "LOT-I")], _forecast_stub(0.0, has_data=False), today=TODAY
    )[0]
    assert insuff_res["estimated_wastage"] is None
    assert insuff_res["expiry_risk"] == "INSUFFICIENT_DATA"


# -- 4. Integration, role permissions & read-only guarantees -------------------

def test_analytics_routes_and_filters_for_authorized_roles(login, db):
    for role_user in ("admin", "coordinator"):
        client = login(role_user)
        for path in (
            "/analytics/",
            "/analytics/forecasting",
            "/analytics/stockout",
            "/analytics/expiry",
            "/analytics/?facility_id=1",
            "/analytics/forecasting?confidence=high",
            "/analytics/stockout?risk=CRITICAL",
            "/analytics/expiry?risk=WARNING",
        ):
            assert client.get(path).status_code == 200, (role_user, path)

        assert client.get("/analytics/forecasting?confidence=bogus").status_code == 400
        assert client.get("/analytics/stockout?risk=BOGUS").status_code == 400
        assert client.get("/analytics/expiry?risk=BOGUS").status_code == 400
        assert client.get("/analytics/?facility_id=999").status_code == 400


def test_facility_manager_isolated_on_all_analytics_routes(login):
    manager_a = login("manager.a")
    for path in (
        "/analytics/",
        "/analytics/forecasting",
        "/analytics/stockout",
        "/analytics/expiry",
    ):
        page = manager_a.get(path).get_data(as_text=True)
        assert "Panaji Central Health Centre" in page
        assert "Bambolim Medical Institute Store" not in page
        assert manager_a.get(f"{path}?facility_id=2").status_code == 403
        assert manager_a.get(f"{path}?facility_id=1").status_code == 200


def test_analytics_predictions_do_not_modify_database(client, login, db):
    # Anonymous users redirected
    for path in ("/analytics/", "/analytics/forecasting", "/analytics/stockout", "/analytics/expiry"):
        assert client.get(path).status_code == 302

    tables = ("inventory_batches", "consumption", "deliveries", "transfers",
              "procurement", "alerts", "inventory_transactions")
    before_counts = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
    before_units = db.execute("SELECT SUM(quantity_remaining) FROM inventory_batches").fetchone()[0]

    admin = login("admin")
    for path in ("/analytics/", "/analytics/forecasting", "/analytics/stockout", "/analytics/expiry"):
        assert admin.get(path).status_code == 200

    after_counts = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
    after_units = db.execute("SELECT SUM(quantity_remaining) FROM inventory_batches").fetchone()[0]
    assert after_counts == before_counts
    assert after_units == before_units
