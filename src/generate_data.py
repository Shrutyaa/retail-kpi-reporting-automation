"""Generate deterministic synthetic retail sales data.

All data in this project is synthetic. It is generated locally with a fixed
random seed and does not describe any real retailer, customer or transaction.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

SEED = 42

CATEGORIES = {
    # category: (mean unit price in GBP, price spread, cost ratio, return probability, weight)
    "Electronics": (145.0, 55.0, 0.72, 0.055, 0.22),
    "Home and Kitchen": (68.0, 26.0, 0.58, 0.040, 0.24),
    "Clothing": (46.0, 17.0, 0.48, 0.110, 0.26),
    "Beauty": (29.0, 10.0, 0.45, 0.025, 0.16),
    "Sports and Outdoors": (74.0, 28.0, 0.60, 0.050, 0.12),
}

REGIONS = {
    "London": 0.27,
    "South East": 0.21,
    "Midlands": 0.18,
    "North": 0.19,
    "Scotland": 0.09,
    "Wales": 0.06,
}

CHANNELS = {"Online": 0.62, "Store": 0.38}

# Monthly demand multipliers: quiet January, summer lift, peak in November
# and December. Index 0 is January.
MONTH_MULTIPLIERS = [0.82, 0.86, 0.97, 1.00, 1.03, 1.06,
                     1.08, 1.05, 1.02, 1.10, 1.34, 1.42]


def generate_orders(year: int = 2025, base_orders_per_month: int = 2400,
                    seed: int = SEED) -> pd.DataFrame:
    """Return one year of synthetic orders, one row per order line.

    The same seed always produces the same data, so every KPI in this
    project can be reproduced exactly.
    """
    rng = np.random.default_rng(seed)
    category_names = list(CATEGORIES)
    category_weights = np.array([CATEGORIES[c][4] for c in category_names])
    category_weights = category_weights / category_weights.sum()
    region_names = list(REGIONS)
    region_weights = np.array(list(REGIONS.values()))
    region_weights = region_weights / region_weights.sum()
    channel_names = list(CHANNELS)
    channel_weights = np.array(list(CHANNELS.values()))

    frames = []
    order_counter = 1
    for month in range(1, 13):
        n_orders = int(round(base_orders_per_month * MONTH_MULTIPLIERS[month - 1]))
        days_in_month = pd.Period(year=year, month=month, freq="M").days_in_month

        categories = rng.choice(category_names, size=n_orders, p=category_weights)
        mean_price = np.array([CATEGORIES[c][0] for c in categories])
        spread = np.array([CATEGORIES[c][1] for c in categories])
        cost_ratio = np.array([CATEGORIES[c][2] for c in categories])
        return_prob = np.array([CATEGORIES[c][3] for c in categories])

        unit_price = np.clip(rng.normal(mean_price, spread), 4.0, None).round(2)
        unit_cost = (unit_price * np.clip(
            rng.normal(cost_ratio, 0.04), 0.25, 0.92)).round(2)
        units = rng.choice([1, 2, 3, 4], size=n_orders,
                           p=[0.68, 0.21, 0.08, 0.03])
        # Discounts are more common in the November and December peak.
        discount_mean = 0.13 if month in (11, 12) else 0.07
        discount_rate = np.clip(
            rng.normal(discount_mean, 0.05, size=n_orders), 0.0, 0.40).round(4)
        returned = (rng.random(n_orders) < return_prob).astype(int)
        days = rng.integers(1, days_in_month + 1, size=n_orders)

        frame = pd.DataFrame({
            "order_id": [f"ORD-{i:06d}" for i in
                         range(order_counter, order_counter + n_orders)],
            "order_date": [f"{year}-{month:02d}-{int(d):02d}" for d in days],
            "region": rng.choice(region_names, size=n_orders, p=region_weights),
            "category": categories,
            "channel": rng.choice(channel_names, size=n_orders, p=channel_weights),
            "customer_id": [f"CUST-{i:05d}" for i in
                            rng.integers(1, 9001, size=n_orders)],
            "units": units.astype(int),
            "unit_price": unit_price,
            "unit_cost": unit_cost,
            "discount_rate": discount_rate,
            "returned": returned,
        })
        order_counter += n_orders
        frames.append(frame)

    orders = pd.concat(frames, ignore_index=True)
    orders = orders.sort_values(["order_date", "order_id"]).reset_index(drop=True)
    return orders


if __name__ == "__main__":
    data = generate_orders()
    print(f"Generated {len(data)} synthetic orders")
    print(data.head().to_string(index=False))
