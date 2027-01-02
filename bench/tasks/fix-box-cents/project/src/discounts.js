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

// Spread `discount` over the prices in proportion.
function allocate(prices, discount) {
  const subtotal = sum(prices);
  if (!subtotal) return prices.map(() => 0);
  return prices.map((price) => Math.round((discount * price) / subtotal));
}

module.exports = { GROUP_SIZE, GROUP_PERCENT, findCoupon, couponValue, bestDiscount, allocate };
