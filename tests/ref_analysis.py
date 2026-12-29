"""Wzorzec: kwalifikacja zleceń tak, jak robił ją krok 2 Symulatora w Streamlicie, zanim wyjęto ją do ``pipeline.analyze_orders``.
Test porównuje oba wyniki (te same tabele i maski), więc wspólna funkcja nie zmienia zachowania żadnego z interfejsów."""
import pandas as pd

from ltl.costs import profit
from ltl.geo import ROAD_FACTOR, add_coordinates, haversine_km
from ltl.pipeline import classify_orders, dup_priority, distance_used, geo_duplicates, mark_duplicates
from ltl.pricing import limit_estimates_by_cost


def reference_analysis(orders, price_rules, use_est, fleet, dup_params, cost, est_ratio, geocoder):
    orders = classify_orders(orders, price_rules, use_est, fleet, dup_params)
    use = orders["exclusion"] == ""
    subset = orders[use]
    pairs = [(c, p, t) for c, p, t in zip(subset["start_country"], subset["start_postal"], subset["start_city"])] + \
            [(c, p, t) for c, p, t in zip(subset["end_country"], subset["end_postal"], subset["end_city"])]
    if pairs:
        geo_stats = geocoder.prefetch(pairs)
        located = add_coordinates(subset, geocoder)
    else:
        geo_stats, located = {"missing": 0}, subset.assign(start_lat=0.0, start_lon=0.0, end_lat=0.0, end_lon=0.0,
                                                         start_geo="", end_geo="", geo_precise=True)
    for col in ("start_lat", "start_lon", "end_lat", "end_lon", "start_geo", "end_geo", "geo_precise"):
        orders[col] = located[col].reindex(orders.index)
    orders["geo_precise"] = orders["geo_precise"].fillna(True).astype(bool)
    est = haversine_km(orders.start_lat, orders.start_lon, orders.end_lat, orders.end_lon) * ROAD_FACTOR
    orders["distance_est_km"] = est.round(0)
    dist_used = distance_used(orders)                  # celowa zmiana względem dawnego kodu: dystans 0 km = brak dystansu (szacunek z położenia)
    orders = limit_estimates_by_cost(orders, dist_used, cost, est_ratio)
    prio = dup_priority(orders)                        # celowa zmiana: oferta z ceną wygrywa w duplikatach z szacunkiem
    use = orders["exclusion"] == ""
    geo_dup = geo_duplicates(orders[use], prio[use], dup_params)
    if geo_dup:
        orders = mark_duplicates(orders, geo_dup)
        use = orders["exclusion"] == ""
    orders["profit_single_eur"] = [round(profit(p, d, 2, cost)["profit"], 0) if (pd.notna(p) and pd.notna(d)) else None
                                   for p, d in zip(orders["price_used_eur"], dist_used)]
    return orders, use, geo_stats
