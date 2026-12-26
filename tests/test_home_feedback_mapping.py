"""Verify home feedback uses the configured read-only DI addresses."""
import unittest
from pathlib import Path

from desktop.configuration.profile import load_profile
from desktop.plc.digital_acquisition import DigitalReadPlan
from desktop.plc.sim_plc import demo_map

NAMES = ('LH SERVO HOME', 'LH PROGRAM HOME', 'RH SERVO HOME', 'RH PROGRAM HOME')


class HomeFeedbackMappingTests(unittest.TestCase):
    def test_user_configured_addresses(self):
        addresses = ('M220', 'D1702.3', 'X1A', 'D1702.5')
        rows = [dict(sheet='DI', name=name, address=addr, type='boolean', count=1, source='')
                for name, addr in zip(NAMES, addresses)]
        plan = DigitalReadPlan(rows)
        groups = plan.decode({('M', 220): True, ('D', 1702): 1 << 5, ('X', 26): False})
        self.assertEqual([(r['name'], r['address'], r['value']) for r in groups['DI']],
                         list(zip(NAMES, addresses, (True, False, False, True))))
        self.assertTrue(all(r['quality'] == 'good' for r in groups['DI']))
        self.assertTrue(all(r['value'] is None for r in plan.decode({}, False)['DI']))

    def test_virtual_profile_preserves_existing_indices(self):
        profile = load_profile(Path(__file__).resolve().parents[1], 'seal-press-demo')
        mapping = demo_map(profile)
        demo_di = {row['name']: row['index'] for row in mapping['rows'] if row['sheet'] == 'DI'}
        self.assertEqual(demo_di['LH SERVO HOME'], 0)
        self.assertEqual(demo_di['RH SERVO HOME'], 1)
        self.assertGreater(demo_di['LH PROGRAM HOME'], demo_di['LIGHT CURTAIN FB-2'])
        self.assertGreater(demo_di['RH PROGRAM HOME'], demo_di['LIGHT CURTAIN FB-2'])
        self.assertEqual(len({demo_di[name] for name in NAMES}), 4)


if __name__ == '__main__':
    unittest.main()
