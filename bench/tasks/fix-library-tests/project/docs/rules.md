# Lending rules

## Loans
* A `standard` member may have 3 books at once, a `junior` 2, a `patron` 6.
* A loan lasts 21 days. If the due date falls on a day the library is closed (Sunday, Monday or a listed
  holiday) it moves to the next open day.
* A loan can be renewed twice, unless somebody else is waiting for the book. The new due date counts from
  the day of the renewal.
* A member who owes 5.00 or more cannot borrow.

## Holds
* Holds are served first come, first served.
* When a copy comes back, the first waiting hold becomes `ready` and the copy is set aside for that member.
* A ready hold that is not collected within 7 days expires and the next one becomes ready.

## Fines
* A loan returned up to 2 days late costs nothing. From the third day on, every day late is charged,
  including the first two. Days on which the library is closed are never charged.
* 25 cents a day, 10 cents for juniors. At most 10.00 per loan.

## Search
* Case does not matter. Every word of the query must appear in the title or the author.
* Titles that start with the query come first, then other title matches, then author-only matches;
  alphabetical by title within each group.
