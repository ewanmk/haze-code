# Sales rules

## Seats
* Rows are lettered from the stage: A, B, … Z, then AA, AB, … Seats are numbered from 1.
* A hold reserves seats for 10 minutes. It is over once the 10 minutes have fully passed (at exactly 10:00 it is gone).
* Holds and sold seats cannot be taken by anybody else.
* "Best available" gives neighbouring seats in one row, nearest the stage first. Seats on both sides of an
  aisle do not count as neighbours.

## Prices and discounts
* Every seat belongs to a price category of the show.
* One coupon per order. Percent coupons are rounded half up to a whole cent, fixed coupons never take an
  order below zero.
* A coupon can be used up to and including its last day, and no more often than its limit.
* Three or more seats in one order get the group discount of 5 % if that is better than the coupon. The two are
  never added together.

## Money
* The discount of an order is spread over its tickets in proportion to their price. What a customer paid for the
  order is exactly the sum of what was paid for its tickets.
* Refunding tickets gives back what was paid for them. Refunding every ticket of an order, in any number of
  steps, gives back exactly what was paid for the order.

## Waiting list
* When a show is sold out people can join the waiting list with the number of seats they want.
* Returned seats are offered in the order people joined. Somebody who wants more seats than are free is
  skipped, not removed.

## Exports
* CSV follows RFC 4180: fields with a comma, quote or line break are quoted, quotes are doubled.
