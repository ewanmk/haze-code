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

PRELUDE = '\nimport sys, unittest\nfrom datetime import date\n\ndef one(name):\n    result = unittest.TextTestRunner(stream=sys.stderr).run(unittest.defaultTestLoader.loadTestsFromName("_check." + name))\n    assert result.testsRun == 1 and result.wasSuccessful()\n'

CASES = [('test_isbn13', "one('test_isbn.IsbnTest.test_isbn13')"), ('test_isbn10_with_x_check_digit', "one('test_isbn.IsbnTest.test_isbn10_with_x_check_digit')"), ('test_two_days_late_is_free', "one('test_fines.FineTest.test_two_days_late_is_free')"), ('test_third_day_charges_all_three', "one('test_fines.FineTest.test_third_day_charges_all_three')"), ('test_cap', "one('test_fines.FineTest.test_cap')"), ('test_due_date_skips_closed_days', "one('test_loans.LoanTest.test_due_date_skips_closed_days')"), ('test_standard_limit_is_three', "one('test_loans.LoanTest.test_standard_limit_is_three')"), ('test_renew_twice_only', "one('test_loans.LoanTest.test_renew_twice_only')"), ('test_first_come_first_served', "one('test_holds.HoldTest.test_first_come_first_served')"), ('test_cancelled_hold_does_not_block_renewal', "one('test_holds.HoldTest.test_cancelled_hold_does_not_block_renewal')"), ('test_uncollected_hold_passes_on', "one('test_holds.HoldTest.test_uncollected_hold_passes_on')"), ('test_set_aside_copy_is_not_lent_to_others', "one('test_holds.HoldTest.test_set_aside_copy_is_not_lent_to_others')"), ('test_ranking', "one('test_search.SearchTest.test_ranking')"), ('test_all_words_must_match', "one('test_search.SearchTest.test_all_words_must_match')"), ('closed days over Christmas', '\nfrom library.calendar import next_open\nassert next_open(date(2026, 12, 24)) == date(2026, 12, 29) and next_open(date(2026, 12, 31)) == date(2027, 1, 2)'), ('fines follow the rules on other dates', '\nfrom library.fines import fine_for\nassert fine_for(date(2026, 12, 23), date(2026, 12, 30), "standard") == 50\nassert fine_for(date(2026, 3, 6), date(2026, 3, 10), "junior") == 20\nassert fine_for(date(2026, 3, 10), date(2026, 5, 20), "junior") == 500')]
finish([(name, passed(python(code))) for name, code in CASES])
