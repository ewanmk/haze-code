import os
import subprocess
import sys
import time
from pathlib import Path

START = time.monotonic()
ORIGINAL = Path(os.environ.get("ORIGINAL", "."))


def execute(command, cwd=".", timeout=8):
    """Output of a probe, or None if it failed, hung or we are out of time."""
    left = 27 - (time.monotonic() - START)
    if left <= 0.2:
        return None
    try:
        r = subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=min(timeout, left))
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def python(body, cwd=".", timeout=8):
    return execute([sys.executable, "-B", "-c", PRELUDE + body + "\nprint('__ok__')"], cwd, timeout)


def node(body, cwd=".", timeout=8):
    return execute(["node", "-e", PRELUDE + body + "\n;console.log('__ok__')"], cwd, timeout)


def passed(output):
    return output is not None and output.rstrip().endswith("__ok__")


def finish(results):
    for name, ok in results:
        print(("pass " if ok else "FAIL ") + name)
    print(f"SCORE {sum(bool(ok) for _, ok in results)}/{len(results)}")

PRELUDE = "\nconst assert = require('assert/strict');\nconst path = require('path');\nconst load = (p) => require(path.resolve(p));\nconst { emptyState } = load('src/store');\nconst { buy } = load('src/orders');\nconst { refund } = load('src/refunds');\nconst reports = load('src/reports');\nconst NOW = new Date('2026-03-02T12:00:00Z');\nconst DAY = '2026-03-02';\nconst PRICES = [3333, 2475, 1499, 999, 1249, 3250];\n\n// one row per price, so a seat letter picks the price\nfunction theatre() {\n  const state = emptyState();\n  state.shows = ['S1', 'S2'].map((id) => ({\n    id, title: id, date: '2026-03-20', hall: { rows: 6, perRow: 60, aisles: [] },\n    categories: PRICES.map((price, i) => ({ name: `c${i}`, lastRow: 'ABCDEF'[i], price })),\n  }));\n  state.coupons = [7, 10, 15, 33].map((percent) => ({ code: `P${percent}`, percent, lastDay: '2028-01-01', limit: 10000 }));\n  state.coupons.push({ code: 'F5', amount: 500, lastDay: '2028-01-01', limit: 10000 });\n  state.coupons.push({ code: 'F10', amount: 1000, lastDay: '2028-01-01', limit: 10000 });\n  state.coupons.push({ code: 'FREE', amount: 99999, lastDay: '2028-01-01', limit: 10000 });\n  return state;\n}\n\n// A few hundred different orders; returns the state and the orders.\nfunction many(codes, showId = () => 'S1') {\n  const all = [];\n  let seed = 7;\n  const random = (n) => { seed = (seed * 48271) % 2147483647; return seed % n; };\n  for (let i = 0; i < 150; i += 1) {\n    const state = theatre();\n    const seats = [];\n    const count = 1 + random(7);\n    for (let s = 0; s < count; s += 1) seats.push('ABCDEF'[random(6)] + (s + 1));\n    const order = buy(state, { showId: showId(i), seats, coupon: codes[random(codes.length)], customer: 'a', now: NOW });\n    all.push({ state, order, seats });\n  }\n  return all;\n}\nconst PERCENT = ['P7', 'P10', 'P15', 'P33', undefined];\nconst FIXED = ['F5', 'F10'];\n\n// everything bought in one day, as the report sees it\nfunction day(codes) {\n  const state = theatre();\n  let charged = 0;\n  const per = { S1: 0, S2: 0 };\n  many(codes, (i) => (i % 2 ? 'S2' : 'S1')).slice(0, 40).forEach((x, i) => {\n    const showId = x.order.showId;\n    const seats = x.seats.map((s, n) => `${s[0]}${(i % 20) + n * 1 + 1}`);\n    state.orders.push({ ...x.order, id: `O${String(i + 1).padStart(4, '0')}`, showId });\n    charged += x.order.total;\n    per[showId] += x.order.total;\n  });\n  return { state, charged, per };\n}\n\nfunction refundInSteps(codes, size) {\n  for (const { state, order, seats } of many(codes)) {\n    let back = 0;\n    for (let i = 0; i < seats.length; i += size) back += refund(state, order.id, seats.slice(i, i + size), DAY);\n    assert.equal(back, order.total, `${seats} ${order.coupon}: charged ${order.total}, refunded ${back}`);\n    assert.equal(reports.dailySales(state, DAY).net, 0, `net after refunding ${seats}`);\n  }\n}\nconst paidSum = (order) => order.tickets.reduce((t, x) => t + x.paid, 0);\n"

CASES = [('percent coupons: tickets add up to the charge', "{for (const { order } of many(['P7', 'P10', 'P15', 'P33'])) assert.equal(paidSum(order), order.total);}"), ('fixed coupons: tickets add up to the charge', '{for (const { order } of many(FIXED)) assert.equal(paidSum(order), order.total);}'), ('group discount: tickets add up to the charge', '{for (const { order } of many([undefined])) assert.equal(paidSum(order), order.total);}'), ('daily report equals what was charged', '{const { state, charged } = day([...PERCENT, ...FIXED]); assert.equal(reports.dailySales(state, DAY).sales, charged);}'), ('per show figures equal what was charged', "{const { state, per } = day([...FIXED, 'P15']); const r = reports.dailySales(state, DAY); for (const s of r.shows) assert.equal(s.sales, per[s.showId], s.showId);}"), ('refunding one seat at a time returns the charge', '{refundInSteps([...PERCENT, ...FIXED], 1);}'), ('refunding in pairs returns the charge', '{refundInSteps([...PERCENT, ...FIXED], 2);}'), ('refunding everything at once returns the charge', '{refundInSteps([...PERCENT, ...FIXED], 10);}'), ('each ticket gets its share of the discount', '{\nfor (const { order } of many([...PERCENT, ...FIXED])) {\n  const full = order.tickets.reduce((t, x) => t + x.price, 0);\n  for (const t of order.tickets) assert.ok(t.paid >= 0 && Math.abs(t.paid - t.price * (order.total / full)) <= order.tickets.length, `${t.price} -> ${t.paid}`);\n}}'), ('order totals are what they were', "{\nconst total = (seats, coupon) => buy(theatre(), { showId: 'S1', seats, coupon, customer: 'a', now: NOW }).total;\nassert.equal(total(['A1'], 'P15'), 3333 - 500);\nassert.equal(total(['B1', 'C1'], 'P10'), 3974 - 397);\nassert.equal(total(['D1', 'D2', 'D3']), 2997 - 150);\nassert.equal(total(['A1', 'B1'], 'F5'), 5308);\nassert.equal(total(['D1'], 'FREE'), 0);}"), ('no discount, no change', "{\nconst order = buy(theatre(), { showId: 'S1', seats: ['A1', 'F1'], customer: 'a', now: NOW });\nassert.deepEqual(order.tickets.map((t) => t.paid), [3333, 3250]); assert.equal(order.total, 6583);}"), ('refund errors still raised', "{\nconst state = theatre();\nbuy(state, { showId: 'S1', seats: ['A1', 'B1'], customer: 'a', now: NOW });\nrefund(state, 'O0001', ['a1'], DAY);\nassert.throws(() => refund(state, 'O0001', ['A1'], DAY), /already/);\nassert.throws(() => refund(state, 'O0001', ['C1'], DAY), /no seat/);\nassert.equal(state.orders[0].refunds.length, 1);}")]
finish([(name, passed(node(code))) for name, code in CASES])
