import unittest
from mochi_model import kitchen
class ElapsedDurationTests(unittest.TestCase):
    def test_directions_and_units(self):
        for prompt, expected in (
            ('Convert 2.25 days to hours','2.25 day = 54 h'),
            ('Convert 480 seconds to minutes','480 s = 8 min'),
            ('Convert 3 weeks to days','3 week = 21 day'),
            ('Convert 2 1/2 hours to seconds','2.5 h = 9000 s'),
            ('Convert 180 min to hr','180 min = 3 h'),
            ('Convert 0.125 week to hours','0.125 week = 21 h')):
            with self.subTest(prompt=prompt):
                out=kitchen.handle(prompt);self.assertIn(expected,out);self.assertIn("Fixed elapsed duration",out)
    def test_refuses_non_duration_and_calendar_units(self):
        for prompt in ('Convert 10 hours to g','Convert 1 kg to minutes','Convert 5 minutes of sugar to hours',
                       'Convert 1 month to days','Convert 1 year to weeks','Convert -1 h to s','Convert 3 days to c'):
            with self.subTest(prompt=prompt):
                self.assertNotIn('Fixed elapsed duration',kitchen.handle(prompt))
        self.assertIsNone(kitchen.handle('What dates are two days after Monday?'))
