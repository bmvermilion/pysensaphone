import datetime
import unittest

from pysensaphone.water_logic import (
    is_within_daily_window,
    is_within_window,
    parse_tank_level,
)


class TestIsWithinWindow(unittest.TestCase):
    """The 15-minute tick window: opens at the timer, never before it.

    The previous predicate was `15 > (target - now) >= -1`, which accepted a run
    up to 15 minutes *before* the timer and only 1 minute after it. With a
    15-minute cron that meant the earlier tick always matched, so a 21:00 timer
    switched the pump at 20:45, and a tick that started more than a minute late
    matched nothing at all.
    """

    @staticmethod
    def _at(hour, minute, second=0):
        return datetime.datetime(2024, 11, 15, hour, minute, second)

    def test_fires_exactly_at_the_timer(self):
        self.assertTrue(is_within_window('21:00', self._at(21, 0)))

    def test_fires_just_after_the_timer(self):
        self.assertTrue(is_within_window('21:00', self._at(21, 0, 30)))

    def test_fires_ten_minutes_late(self):
        """A delayed scheduled run must still act."""
        self.assertTrue(is_within_window('21:00', self._at(21, 10)))

    def test_window_end_is_inclusive(self):
        """The following tick repeats the command, which is a harmless no-op."""
        self.assertTrue(is_within_window('21:00', self._at(21, 15)))

    def test_does_not_fire_one_minute_late_past_the_window(self):
        self.assertFalse(is_within_window('21:00', self._at(21, 16)))

    def test_does_not_fire_before_the_timer(self):
        """Regression: 20:45 used to match a 21:00 timer."""
        self.assertFalse(is_within_window('21:00', self._at(20, 45)))
        self.assertFalse(is_within_window('21:00', self._at(20, 59, 59)))

    def test_does_not_fire_much_later(self):
        self.assertFalse(is_within_window('21:00', self._at(22, 0)))

    def test_timer_just_before_midnight_matches_after_midnight(self):
        """23:50 -> 00:00 must work: the target belongs to yesterday."""
        self.assertTrue(is_within_window('23:50', self._at(0, 0)))
        self.assertTrue(is_within_window('23:50', self._at(0, 4)))
        self.assertFalse(is_within_window('23:50', self._at(0, 30)))

    def test_window_width_is_respected(self):
        self.assertTrue(is_within_window('10:00', self._at(10, 5), window_minutes=5))
        self.assertFalse(is_within_window('10:00', self._at(10, 6), window_minutes=5))

    def test_empty_and_malformed(self):
        for bad in ('', None, 'nope', '21', '21:00:00', '25:00', '21:99'):
            with self.subTest(timer=bad):
                self.assertFalse(is_within_window(bad, self._at(12, 0)))


class TestIsWithinDailyWindow(unittest.TestCase):
    """Tests for the minute-aware daily window helper."""

    @staticmethod
    def _at(hour, minute):
        return datetime.datetime(2024, 11, 15, hour, minute)

    def test_inside_evening(self):
        self.assertTrue(is_within_daily_window("21:00", "10:00", self._at(22, 0)))

    def test_inside_after_midnight(self):
        self.assertTrue(is_within_daily_window("21:00", "10:00", self._at(2, 0)))

    def test_outside_midday(self):
        self.assertFalse(is_within_daily_window("21:00", "10:00", self._at(15, 0)))

    def test_minute_precision_before_on(self):
        self.assertFalse(is_within_daily_window("21:30", "10:30", self._at(21, 15)))

    def test_minute_precision_after_off(self):
        self.assertFalse(is_within_daily_window("21:30", "10:30", self._at(10, 45)))

    def test_bounds_are_inclusive(self):
        self.assertTrue(is_within_daily_window("21:30", "10:30", self._at(21, 30)))
        self.assertTrue(is_within_daily_window("21:30", "10:30", self._at(10, 30)))

    def test_non_wrapping_window(self):
        self.assertTrue(is_within_daily_window("08:00", "17:00", self._at(12, 0)))
        self.assertFalse(is_within_daily_window("08:00", "17:00", self._at(18, 0)))

    def test_missing_bounds(self):
        self.assertFalse(is_within_daily_window(None, "10:00", self._at(12, 0)))
        self.assertFalse(is_within_daily_window("21:00", None, self._at(12, 0)))

    def test_malformed_bounds(self):
        self.assertFalse(is_within_daily_window("nope", "10:00", self._at(12, 0)))
        self.assertFalse(is_within_daily_window("21:00", "10", self._at(12, 0)))

    def test_out_of_range_bounds(self):
        self.assertFalse(is_within_daily_window("25:00", "10:00", self._at(12, 0)))
        self.assertFalse(is_within_daily_window("21:00", "10:99", self._at(12, 0)))


class TestParseTankLevel(unittest.TestCase):
    """Tank levels arrive as strings with units, and sometimes as garbage."""

    @staticmethod
    def _p(value):
        return parse_tank_level(value)

    def test_strips_units(self):
        self.assertAlmostEqual(self._p('22.555 Ft'), 22.555)
        self.assertAlmostEqual(self._p('22.555 Feet'), 22.555)
        self.assertAlmostEqual(self._p('23.4Ft'), 23.4)

    def test_preserves_sign(self):
        """A dropped 4-20mA loop reads -10.360; that must not become +10.360."""
        self.assertAlmostEqual(self._p('-10.360 Ft'), -10.360)
        self.assertAlmostEqual(self._p('-0.5'), -0.5)

    def test_whole_numbers(self):
        self.assertAlmostEqual(self._p('24 Ft'), 24.0)

    def test_empty_and_garbage(self):
        self.assertEqual(self._p(''), 0.0)
        self.assertEqual(self._p(None), 0.0)
        self.assertEqual(self._p('unknown'), 0.0)


if __name__ == '__main__':
    unittest.main()
