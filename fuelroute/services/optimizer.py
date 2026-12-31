"""Refuelling plans along a fixed route.

Two solvers live here:

plan_fuel_stops (used by the API)
  Exact dynamic program over (station, fuel in tank) that minimises
      fuel cost + stop_penalty * number_of_stops.
  With stop_penalty = 0 it returns the strictly cheapest plan. A small
  penalty (a few dollars, roughly the value of the time a stop takes)
  removes absurd plans like "buy 1 gallon here to save a cent, then stop
  again 12 miles later" while costing almost nothing extra.

cheapest_plan_greedy (reference implementation, used in tests)
  The classic "gas station problem" greedy, which is optimal for the
  pure cost objective (Khuller, Malekian and Mestre, "To fill or not to
  fill", 2007):

  At each station, look ahead within one full tank of range.
    * If there is a station cheaper than this one, buy only enough fuel to
      reach the FIRST such cheaper station and drive there.
    * Otherwise this is the cheapest fuel in reach: fill the tank and drive to
      the cheapest station in reach.
  The destination is treated as a station with price 0, so the plan finishes
  with an empty tank instead of buying fuel it will never burn.

The start is treated as a station where nothing can be bought (price +inf),
so the vehicle simply drives on whatever it starts with to the next station.

Nothing here touches Django or the network, which keeps it unit testable.
"""

from dataclasses import dataclass, field

import numpy as np

EPS = 1e-9


@dataclass(frozen=True)
class Candidate:
    mile: float  # position along the route
    price: float  # USD per gallon
    ref: object = None  # caller's handle (e.g. index into the station table)


@dataclass
class Purchase:
    candidate: Candidate
    gallons: float
    cost: float
    fuel_on_arrival_gallons: float


def _dedupe(candidates: list[Candidate], route_miles: float, ndigits: int = 3) -> list[Candidate]:
    """One stop per mile marker is enough (keep the cheapest), and only stops
    that are actually on the trip."""
    best_at: dict[float, Candidate] = {}
    for c in candidates:
        if -EPS <= c.mile <= route_miles + EPS:
            m = round(c.mile, ndigits)
            if m not in best_at or c.price < best_at[m].price:
                best_at[m] = c
    return sorted(best_at.values(), key=lambda c: (c.mile, c.price))


@dataclass
class FuelPlan:
    feasible: bool
    purchases: list[Purchase] = field(default_factory=list)
    total_cost: float = 0.0
    total_gallons: float = 0.0
    # When infeasible: the stretch of road with no reachable station.
    gap_start_mile: float | None = None
    gap_end_mile: float | None = None


def cheapest_plan_greedy(
    candidates: list[Candidate],
    route_miles: float,
    range_miles: float,
    mpg: float,
    start_fuel_miles: float,
) -> FuelPlan:
    if route_miles <= 0:
        return FuelPlan(feasible=True)
    stops = _dedupe(candidates, route_miles)

    destination = Candidate(mile=route_miles, price=0.0, ref="__destination__")
    nodes = stops + [destination]

    fuel = min(start_fuel_miles, range_miles)  # tracked in miles of range
    cur_mile, cur_price, cur_idx = 0.0, float("inf"), -1  # the start node
    plan = FuelPlan(feasible=True)

    while True:
        can_buy = cur_idx >= 0
        reach = range_miles if can_buy else fuel

        # Nodes ahead that are reachable with a full tank (or with current fuel at the start).
        window = []
        j = cur_idx + 1
        while j < len(nodes) and nodes[j].mile - cur_mile <= reach + EPS:
            window.append(j)
            j += 1
        if not window:
            plan.feasible = False
            plan.gap_start_mile = cur_mile
            plan.gap_end_mile = nodes[j].mile if j < len(nodes) else route_miles
            return plan

        cheaper = next((k for k in window if nodes[k].price < cur_price - EPS), None)
        if cheaper is not None:
            target = cheaper
            needed = nodes[target].mile - cur_mile
            buy = max(0.0, needed - fuel) if can_buy else 0.0
        else:
            # Cheapest fuel in reach is right here: fill up, then head for the
            # cheapest station in reach (the farthest one on ties).
            target = min(window, key=lambda k: (nodes[k].price, -nodes[k].mile))
            buy = range_miles - fuel

        if buy > EPS:
            gallons = buy / mpg
            cost = gallons * cur_price
            plan.purchases.append(
                Purchase(
                    candidate=nodes[cur_idx],
                    gallons=gallons,
                    cost=cost,
                    fuel_on_arrival_gallons=fuel / mpg,
                )
            )
            plan.total_cost += cost
            plan.total_gallons += gallons
            fuel += buy

        fuel -= nodes[target].mile - cur_mile
        cur_mile, cur_price, cur_idx = nodes[target].mile, nodes[target].price, target
        if nodes[cur_idx] is destination:
            return plan


def _first_gap(positions: list[float], route_miles: float, range_miles: float, start_fuel: float):
    """Return (gap_start, gap_end) of the first stretch that cannot be driven,
    or None if every station and the destination are reachable."""
    reach, cur = start_fuel, 0.0
    for m in positions + [route_miles]:
        if m - cur > reach + EPS:
            return cur, m
        cur, reach = m, range_miles
    return None


def plan_fuel_stops(
    candidates: list[Candidate],
    route_miles: float,
    range_miles: float,
    mpg: float,
    start_fuel_miles: float,
    stop_penalty: float = 0.0,
    resolution_miles: float = 0.1,
) -> FuelPlan:
    """Exact DP, fuel discretised to `resolution_miles` of range (0.01 gal by
    default). Stations are visited in route order; at each one the truck
    either drives past or stops and fills to any level. Backward induction:

        V_i(f) = min( W(f),                                  # drive past
                      penalty + min_{g > f} [(g - f) * p_i + W(g)] )   # stop, fill to g
        W(g)   = V_{i+1}(g - d_i)   (infinite if g < d_i)

    The inner min is a suffix minimum, so each station costs O(tank levels)
    vectorised numpy work: ~400 stations x 5,000 levels runs in a few ms.
    """
    if route_miles <= 0:
        return FuelPlan(feasible=True)

    stops = _dedupe(candidates, route_miles, ndigits=1)
    start_fuel_miles = min(start_fuel_miles, range_miles)
    gap = _first_gap([c.mile for c in stops], route_miles, range_miles, start_fuel_miles)
    if gap:
        return FuelPlan(feasible=False, gap_start_mile=gap[0], gap_end_mile=gap[1])

    unit = resolution_miles
    levels = int(round(range_miles / unit))
    n = levels + 1
    pos = [int(round(c.mile / unit)) for c in stops]
    dest = int(round(route_miles / unit))
    start_units = int(round(start_fuel_miles / unit))
    fuel_idx = np.arange(n, dtype=np.float64)
    rev_idx = np.arange(n)
    inf = np.inf

    # Backward pass. decisions[i][f] = tank level to fill to at station i when
    # arriving with f, or -1 to drive past.
    value = np.zeros(n)  # at the destination any leftover fuel is fine
    decisions: list[np.ndarray] = [None] * len(stops)
    next_pos = dest
    for i in range(len(stops) - 1, -1, -1):
        d = next_pos - pos[i]
        w = np.full(n, inf)
        if d <= levels:
            w[d:] = value[: n - d]
        unit_cost = stops[i].price * unit / mpg
        a = fuel_idx * unit_cost + w
        # Suffix min of `a` and its argmin, then shift by one for "g > f".
        a_rev = a[::-1]
        run_min = np.minimum.accumulate(a_rev)
        is_new = np.empty(n, dtype=bool)
        is_new[0] = True
        is_new[1:] = a_rev[1:] < run_min[:-1]
        arg_rev = np.maximum.accumulate(np.where(is_new, rev_idx, 0))
        suffix_min = run_min[::-1]
        suffix_arg = (n - 1 - arg_rev)[::-1]
        best_fill = np.append(suffix_min[1:], inf)
        best_fill_to = np.append(suffix_arg[1:], -1)
        stop_value = stop_penalty + best_fill - fuel_idx * unit_cost
        stop_here = stop_value < w - 1e-12
        value = np.where(stop_here, stop_value, w)
        decisions[i] = np.where(stop_here, best_fill_to, -1).astype(np.int32)
        next_pos = pos[i]

    # Forward pass: replay the decisions from the start.
    plan = FuelPlan(feasible=True)
    fuel = start_units - (pos[0] if stops else dest)
    if fuel < 0:  # guarded by _first_gap, kept as a safety net
        return FuelPlan(feasible=False, gap_start_mile=0.0, gap_end_mile=stops[0].mile if stops else route_miles)
    for i, stop in enumerate(stops):
        fill_to = int(decisions[i][fuel])
        if fill_to > fuel:
            gallons = (fill_to - fuel) * unit / mpg
            cost = gallons * stop.price
            plan.purchases.append(
                Purchase(candidate=stop, gallons=gallons, cost=cost, fuel_on_arrival_gallons=fuel * unit / mpg)
            )
            plan.total_cost += cost
            plan.total_gallons += gallons
            fuel = fill_to
        fuel -= (pos[i + 1] if i + 1 < len(stops) else dest) - pos[i]
        if fuel < 0:
            return FuelPlan(feasible=False, gap_start_mile=stop.mile, gap_end_mile=route_miles)
    return plan
