import unittest

from pysensaphone.email_parser import SensaphoneEmailParser


def body(sentinel, *lines):
    return "\n".join(["From:", sentinel, "Melody Treatment Plant"] + list(lines))


class TestSentinelName(unittest.TestCase):
    def test_name_follows_from_line(self):
        self.assertEqual(SensaphoneEmailParser(body('TreatmentPlant')).get_sentinel_name(),
                         'TreatmentPlant')

    def test_missing_from_line(self):
        self.assertIsNone(SensaphoneEmailParser("Low level alarm 0.5 Gal.").get_sentinel_name())


class TestChlorineAlarm(unittest.TestCase):
    """The level must parse for every shape Sensaphone writes.

    The decimal-only regex that shipped returned None for an integer reading,
    which the handler treats as "no alarm" -- a real low-chlorine alarm became
    "No action required" and the well kept running.
    """

    def parse(self, level):
        return SensaphoneEmailParser(
            body('TreatmentPlant', f"Low level alarm {level} Gal. Chlorine Barrel Level")
        ).find_chlorine_alarm()

    def test_decimal(self):
        self.assertAlmostEqual(self.parse('0.5'), 0.5)

    def test_integer(self):
        self.assertAlmostEqual(self.parse('1'), 1.0)

    def test_leading_dot(self):
        self.assertAlmostEqual(self.parse('.5'), 0.5)

    def test_negative_integer(self):
        self.assertAlmostEqual(self.parse('-1'), -1.0)

    def test_negative_decimal(self):
        self.assertAlmostEqual(self.parse('-0.5'), -0.5)

    def test_unrelated_integer_earlier_on_the_line_is_ignored(self):
        """A decoy number must not be mistaken for the level."""
        line = "Zone 3 Low level alarm 0.5 Gal. Chlorine Barrel Level"
        self.assertAlmostEqual(
            SensaphoneEmailParser(body('TreatmentPlant', line)).find_chlorine_alarm(), 0.5)

    def test_no_units_falls_back_to_the_value_after_alarm(self):
        line = "Low level alarm 2 Chlorine Barrel Level"
        self.assertAlmostEqual(
            SensaphoneEmailParser(body('TreatmentPlant', line)).find_chlorine_alarm(), 2.0)

    def test_other_zones_do_not_match(self):
        line = "Low level alarm 0.5 Gal. 5k Buffer Tank Level"
        self.assertIsNone(
            SensaphoneEmailParser(body('TreatmentPlant', line)).find_chlorine_alarm())

    def test_high_level_alarm_is_not_a_low_alarm(self):
        line = "High level alarm 0.5 Gal. Chlorine Barrel Level"
        self.assertIsNone(
            SensaphoneEmailParser(body('TreatmentPlant', line)).find_chlorine_alarm())


class TestPowerStatus(unittest.TestCase):
    def test_off(self):
        self.assertEqual(SensaphoneEmailParser(
            body('TreatmentPlant', 'The power is OFF. Alarm occurred at 1:00:00 AM.')
        ).get_power_status(), 'OFF')

    def test_restored(self):
        self.assertEqual(SensaphoneEmailParser(
            body('Well#3', 'The power has returned to normal.')
        ).get_power_status(), 'NORMAL')

    def test_absent(self):
        self.assertIsNone(SensaphoneEmailParser(
            body('TreatmentPlant', 'Low level alarm 0.5 Gal. Chlorine Barrel Level')
        ).get_power_status())


if __name__ == '__main__':
    unittest.main()
