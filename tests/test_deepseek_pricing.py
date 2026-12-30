"""DeepSeek peak windows depend on verified public holidays, not workday swaps."""

import unittest
from datetime import date, datetime, timezone

from gateway.billing import price_usage
from gateway.providers.deepseek_pricing import price_windows


class DeepSeekPricingTests(unittest.TestCase):
    def test_new_year_holiday_and_adjacent_weekday(self):
        windows = price_windows(date(2026, 12, 31), date(2027, 1, 5),
                                {date(2027, 1, 1), date(2027, 1, 2), date(2027, 1, 3)},
                                date(2026, 12, 30), date(2027, 1, 8))
        def tier_at(when):
            return next(window.pricing_tier for window in windows
                        if window.starts_at <= when < window.ends_at)
        utc = timezone.utc
        self.assertEqual(tier_at(datetime(2026, 12, 31, 2, tzinfo=utc)), "peak")
        self.assertEqual(tier_at(datetime(2027, 1, 1, 2, tzinfo=utc)), "offpeak")
        self.assertEqual(tier_at(datetime(2027, 1, 4, 2, tzinfo=utc)), "peak")
        self.assertEqual(windows[0].starts_at, datetime(2026, 12, 31, tzinfo=utc))
        self.assertEqual(windows[-1].ends_at, datetime(2027, 1, 5, tzinfo=utc))
        self.assertTrue(all(left.ends_at == right.starts_at for left, right in
                            zip(windows, windows[1:])))

    def test_unverified_days_are_rejected(self):
        with self.assertRaises(ValueError):
            price_windows(date(2027, 1, 1), date(2027, 2, 1), set(),
                          date(2027, 1, 1), date(2027, 1, 8))

    def test_current_cny_public_rates_apply_to_exclusive_tokens(self):
        usage = {"input_uncached": 1000000, "input_cache_read": 1000000,
                 "input_cache_write": 0, "output": 1000000}
        self.assertEqual(price_usage(usage, {"input_uncached": "1",
                                             "input_cache_read": "0.02", "output": "4"}),
                         "5.020000000000")
        self.assertEqual(price_usage(usage, {"input_uncached": "2",
                                             "input_cache_read": "0.04", "output": "8"}),
                         "10.040000000000")


if __name__ == "__main__":
    unittest.main()
