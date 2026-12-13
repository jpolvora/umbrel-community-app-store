import unittest
from datetime import datetime

import support  # noqa: F401  (sets up sys.path)
from ghtea_cron import CronExpression


class TestCronParse(unittest.TestCase):
    def test_daily_4am(self):
        expr = CronExpression("0 4 * * *")
        self.assertTrue(expr.matches(datetime(2026, 1, 5, 4, 0)))
        self.assertFalse(expr.matches(datetime(2026, 1, 5, 4, 1)))
        self.assertFalse(expr.matches(datetime(2026, 1, 5, 5, 0)))

    def test_lists_ranges_steps(self):
        expr = CronExpression("0,30 9-17/2 * * 1-5")
        self.assertTrue(expr.matches(datetime(2026, 1, 5, 9, 30)))  # Monday
        self.assertFalse(expr.matches(datetime(2026, 1, 5, 10, 0)))
        self.assertFalse(expr.matches(datetime(2026, 1, 4, 9, 0)))  # Sunday

    def test_step_every_15_minutes(self):
        expr = CronExpression("*/15 * * * *")
        self.assertTrue(expr.matches(datetime(2026, 3, 3, 12, 45)))
        self.assertFalse(expr.matches(datetime(2026, 3, 3, 12, 46)))

    def test_dom_dow_or_semantics(self):
        # Both restricted: 13th of month OR Friday.
        expr = CronExpression("0 0 13 * 5")
        self.assertTrue(expr.matches(datetime(2026, 2, 13, 0, 0)))  # Friday 13th
        self.assertTrue(expr.matches(datetime(2026, 2, 20, 0, 0)))  # Friday
        self.assertTrue(expr.matches(datetime(2026, 3, 13, 0, 0)))  # 13th (Friday)
        self.assertFalse(expr.matches(datetime(2026, 3, 14, 0, 0)))  # Saturday 14th

    def test_sunday_zero_and_seven(self):
        sunday = datetime(2026, 1, 4, 4, 0)
        self.assertTrue(CronExpression("0 4 * * 0").matches(sunday))
        self.assertTrue(CronExpression("0 4 * * 7").matches(sunday))

    def test_invalid_expressions(self):
        for bad in ["", "0 4 * *", "0 4 * * * *", "61 * * * *", "* * * * 8",
                    "*/0 * * * *", "a b c d e", "5-1 * * * *", "1,,2 * * * *"]:
            with self.assertRaises(ValueError, msg=bad):
                CronExpression(bad)


class TestCronNextRun(unittest.TestCase):
    def test_next_same_day(self):
        expr = CronExpression("0 4 * * *")
        self.assertEqual(
            expr.next_run(datetime(2026, 1, 5, 3, 0)), datetime(2026, 1, 5, 4, 0)
        )

    def test_next_next_day(self):
        expr = CronExpression("0 4 * * *")
        self.assertEqual(
            expr.next_run(datetime(2026, 1, 5, 5, 0)), datetime(2026, 1, 6, 4, 0)
        )

    def test_next_weekly_monday(self):
        expr = CronExpression("0 4 * * 1")
        # 2026-01-05 is a Monday; after its 04:00 the next is the following Monday.
        self.assertEqual(
            expr.next_run(datetime(2026, 1, 5, 4, 0)), datetime(2026, 1, 12, 4, 0)
        )

    def test_next_leap_day(self):
        expr = CronExpression("0 0 29 2 *")
        self.assertEqual(
            expr.next_run(datetime(2025, 3, 1)), datetime(2028, 2, 29, 0, 0)
        )

    def test_next_preserves_tzinfo(self):
        from datetime import timezone

        expr = CronExpression("30 6 * * *")
        got = expr.next_run(datetime(2026, 1, 5, 0, 0, tzinfo=timezone.utc))
        self.assertEqual(got, datetime(2026, 1, 5, 6, 30, tzinfo=timezone.utc))


if __name__ == "__main__":
    unittest.main()
