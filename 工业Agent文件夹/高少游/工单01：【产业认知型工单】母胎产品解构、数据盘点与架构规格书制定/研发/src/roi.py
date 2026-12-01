# -*- coding: utf-8 -*-
"""ROI 测算：保守 / 基准 / 乐观三档。"""

DOWNTIME_H = 476
FAULTS = 652
ORDERS = 1140
REPEAT_RATE = 0.31


def annual_benefit(rate=0.50, price=3.0, repair_cut=0.30, repair_cost=1.1,
                   days_saved=0.9, hourly=40):
    downtime = DOWNTIME_H * rate * price
    repair = FAULTS * REPEAT_RATE * repair_cut * repair_cost
    workorder = ORDERS * days_saved * 8 * hourly / 10000
    total = downtime + repair + workorder
    return {"downtime": round(downtime, 1), "repair": round(repair, 1),
            "workorder": round(workorder, 1), "total": round(total, 1)}


def three_scenarios():
    return {
        "conservative": annual_benefit(0.50, 3.0, 0.30, 1.1, 0.9, 40),
        "base": annual_benefit(0.62, 3.4, 0.42, 1.2, 1.2, 45),
        "optimistic": annual_benefit(0.72, 3.7, 0.55, 1.3, 1.5, 50),
        "assumptions": {"downtime_hours": DOWNTIME_H, "faults_per_year": FAULTS,
                        "orders_per_year": ORDERS, "repeat_rate": REPEAT_RATE},
    }
