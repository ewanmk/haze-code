'use strict';

const { percentOf, sum } = require('./money');

const GROUP_SIZE = 3;
const GROUP_PERCENT = 5;

function findCoupon(state, code, today) {
  const coupon = state.coupons.find((item) => item.code === code.toUpperCase());
  if (!coupon) throw new Error(`unknown coupon: ${code}`);
  if (today > coupon.lastDay) throw new Error(`coupon ${coupon.code} has expired`);
  const used = state.orders.filter((order) => order.coupon === coupon.code).length;
  if (used >= coupon.limit) throw new Error(`coupon ${coupon.code} is used up`);
  return coupon;
}

function couponValue(coupon, subtotal) {
  if (coupon.percent) return percentOf(subtotal, coupon.percent);
  return Math.min(coupon.amount, subtotal);
}

// The better of coupon and group discount: { amount, coupon } where coupon is null if it was not used.
function bestDiscount(state, prices, code, today) {
  const subtotal = sum(prices);
  const group = prices.length >= GROUP_SIZE ? percentOf(subtotal, GROUP_PERCENT) : 0;
  if (code) {
    const coupon = findCoupon(state, code, today);
    const value = couponValue(coupon, subtotal);
    if (value >= group) return { amount: value, coupon: coupon.code };
  }
  return { amount: group, coupon: null };
}

// Spread `discount` over the prices in proportion. The shares add up to exactly `discount`:
// everyone gets the rounded-down share and the leftover cents go to the largest remainders.
function allocate(prices, discount) {
  const subtotal = sum(prices);
  if (!subtotal) return prices.map(() => 0);
  const shares = prices.map((price) => Math.floor((discount * price) / subtotal));
  const order = prices
    .map((price, index) => ({ index, rest: (discount * price) % subtotal }))
    .sort((a, b) => b.rest - a.rest || a.index - b.index);
  let left = discount - sum(shares);
  for (const { index } of order) {
    if (left <= 0) break;
    shares[index] += 1;
    left -= 1;
  }
  return shares;
}

module.exports = { GROUP_SIZE, GROUP_PERCENT, findCoupon, couponValue, bestDiscount, allocate };
