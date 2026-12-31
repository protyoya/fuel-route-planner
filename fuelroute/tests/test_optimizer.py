import itertools
import random

from django.test import SimpleTestCase

from fuelroute.services.optimizer import Candidate, cheapest_plan_greedy, plan_fuel_stops

RANGE, MPG = 500.0, 10.0


def plan(stops, miles, start_fuel=RANGE, penalty=0.0):
    cands = [Candidate(mile=m, price=p, ref=i) for i, (m, p) in enumerate(stops)]
    return plan_fuel_stops(cands, miles, RANGE, MPG, start_fuel, stop_penalty=penalty)


def greedy(stops, miles, start_fuel=RANGE):
    cands = [Candidate(mile=m, price=p, ref=i) for i, (m, p) in enumerate(stops)]
    return cheapest_plan_greedy(cands, miles, RANGE, MPG, start_fuel)


def brute_force_cost(stops, miles, start_fuel, step=10.0):
    """Exhaustive DP over fuel levels discretised to `step` miles; reference
    answer for small random instances."""
    levels = int(RANGE / step)
    nodes = sorted(stops) + [(miles, 0.0)]
    inf = float("inf")
    # best[k] = min cost to be at current node with k*step miles of fuel
    best = [inf] * (levels + 1)
    pos = 0.0
    best_start = [inf] * (levels + 1)
    best_start[int(start_fuel / step)] = 0.0
    best = best_start
    price_here = None
    for m, p in nodes:
        # optionally buy at previous node
        if price_here is not None:
            for k in range(levels + 1):
                if best[k] < inf:
                    for k2 in range(k + 1, levels + 1):
                        c = best[k] + (k2 - k) * step / MPG * price_here
                        if c < best[k2]:
                            best[k2] = c
        drive = int(round((m - pos) / step))
        nxt = [inf] * (levels + 1)
        for k in range(drive, levels + 1):
            nxt[k - drive] = best[k]
        best, pos, price_here = nxt, m, p
    return min(best)


class OptimizerTests(SimpleTestCase):
    def test_short_trip_needs_no_fuel(self):
        p = plan([(100, 3.0)], 400)
        self.assertTrue(p.feasible)
        self.assertEqual(p.purchases, [])
        self.assertEqual(p.total_cost, 0)

    def test_buys_only_what_is_needed_to_finish(self):
        # 700 mile trip, full tank: must buy exactly 200 miles worth (20 gal).
        p = plan([(300, 3.0)], 700)
        self.assertAlmostEqual(p.total_gallons, 20.0)
        self.assertAlmostEqual(p.total_cost, 60.0)

    def test_skips_expensive_station_for_cheaper_one_in_range(self):
        # Pricey stop at 100, cheap stop at 450. Never buy at 100.
        p = plan([(100, 5.0), (450, 3.0)], 900)
        self.assertEqual([x.candidate.mile for x in p.purchases], [450])
        self.assertAlmostEqual(p.total_gallons, 40.0)

    def test_fills_up_at_cheap_station_before_expensive_stretch(self):
        # Start empty-ish at a cheap station; next one is expensive.
        p = plan([(0, 2.0), (400, 5.0)], 900, start_fuel=0)
        self.assertEqual(p.purchases[0].candidate.mile, 0)
        self.assertAlmostEqual(p.purchases[0].gallons, 50.0)  # full tank
        self.assertEqual(p.purchases[1].candidate.mile, 400)
        self.assertAlmostEqual(p.purchases[1].gallons, 40.0)  # only the remainder
        self.assertAlmostEqual(p.total_cost, 50 * 2.0 + 40 * 5.0)

    def test_infeasible_gap_reported(self):
        p = plan([(450, 3.0)], 1200)
        self.assertFalse(p.feasible)
        self.assertEqual(p.gap_start_mile, 450)

    def test_gallons_balance(self):
        stops = [(120, 3.1), (380, 2.9), (610, 3.5), (890, 3.0), (1250, 2.8), (1600, 3.3)]
        p = plan(stops, 1900)
        self.assertTrue(p.feasible)
        self.assertAlmostEqual(p.total_gallons + RANGE / MPG, 1900 / MPG)

    def test_matches_brute_force_on_random_routes(self):
        rng = random.Random(7)
        checked = 0
        for _ in itertools.repeat(None, 150):
            miles = rng.randrange(600, 1600, 10)
            stops = sorted(
                {(rng.randrange(0, miles, 10), round(rng.uniform(2.7, 4.5), 2)) for _ in range(rng.randint(4, 14))}
            )
            start = rng.choice([0, 100, 250, 500])
            if start == 0 and stops[0][0] != 0:
                stops = [(0, 3.9)] + stops
            p = plan(stops, miles, start)
            g = greedy(stops, miles, start)
            ref = brute_force_cost(stops, miles, start)
            if ref == float("inf"):
                self.assertFalse(p.feasible)
                self.assertFalse(g.feasible)
                continue
            self.assertTrue(p.feasible)
            self.assertAlmostEqual(p.total_cost, ref, places=6)  # DP is exact
            self.assertAlmostEqual(g.total_cost, ref, places=6)  # and so is the greedy
            checked += 1
        self.assertGreater(checked, 50)

    def test_penalty_merges_penny_saving_stops(self):
        # Arriving empty at a chain of stations each a cent cheaper than the
        # last: the strictly cheapest plan buys "just enough" at every one of
        # them. A $5 stop penalty collapses the chain for a few cents more.
        stops = [(450, 3.10), (470, 3.09), (490, 3.08), (700, 2.80)]
        strict = plan(stops, 1100, start_fuel=450, penalty=0)
        relaxed = plan(stops, 1100, start_fuel=450, penalty=5)
        self.assertEqual([x.candidate.mile for x in strict.purchases], [450, 470, 490, 700])
        self.assertEqual([x.candidate.mile for x in relaxed.purchases], [450, 700])
        # 21 gal at +2c and 2 gal at +1c = $0.44 more, versus $10 of penalty saved.
        self.assertAlmostEqual(relaxed.total_cost - strict.total_cost, 0.44, places=6)

    def test_penalty_never_breaks_feasibility(self):
        stops = [(450, 3.0), (900, 4.0), (1350, 3.5)]
        p = plan(stops, 1800, penalty=500)
        self.assertTrue(p.feasible)
        self.assertEqual(len(p.purchases), 3)
