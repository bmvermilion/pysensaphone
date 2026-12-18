import unittest
from unittest.mock import patch

import pandas as pd

from pysensaphone import sensaphone_history
from pysensaphone.exceptions import SensaphoneAPIError


CREDS = {'acctid': 1234, 'session': 'test-session'}


DEVICES = [
    {
        'name': '88kTank', 'device_id': 47130,
        'zone': [
            {'name': '88k Level', 'zone_id': 2, 'value': '22.5 Ft'},
            {'name': 'A/C Pwr', 'zone_id': 7, 'value': '119.5'},
            {'name': 'Unwanted', 'zone_id': 99, 'value': 'x'},
        ],
    },
    {'name': 'Other', 'device_id': 1, 'zone': []},
]

LOG_POINTS = {'log_points': [
    {'zone_id': 2, 'log_point': 130490475},
    {'zone_id': 7, 'log_point': 130499270},
    {'zone_id': 99, 'log_point': 999},
]}

DATA_LOG = [
    {'epoch': 1797607800, 'variable': 130490475, 'value': '22.9', 'when': 'x'},
    {'epoch': 1797607800, 'variable': 130499270, 'value': '117.3', 'when': 'x'},
    {'epoch': 1797608700, 'variable': 130490475, 'value': '23.0', 'when': 'y'},
    {'epoch': 1797608700, 'variable': 130499270, 'value': '118.1', 'when': 'y'},
]


def _router(url, payload):
    """Stands in for sensaphone_request by dispatch on the URL."""
    if url.endswith('/data_log_points'):
        return {'response': {'history': {'data_log_points': LOG_POINTS}}}
    if url.endswith('/data_log'):
        return {'result': {'success': True},
                'response': {'history': {'data_log': DATA_LOG}}}
    raise AssertionError(f'unexpected url {url}')


class TestGetHistory(unittest.TestCase):

    def setUp(self):
        # get_ids uses system_status, the rest go through sensaphone_request.
        self._patches = [
            patch.object(sensaphone_history, 'system_status', return_value=DEVICES),
            patch.object(sensaphone_history, 'sensaphone_request', side_effect=_router),
        ]
        for p in self._patches:
            p.start()
            self.addCleanup(p.stop)

    def test_returns_merged_rows_for_requested_zones(self):
        df = sensaphone_history.get_history(CREDS, 2, '88kTank', ['88k Level', 'A/C Pwr'])

        self.assertEqual(len(df), 4)
        self.assertEqual(sorted(df.zone_name.unique()), ['88k Level', 'A/C Pwr'])
        # metadata is merged onto every reading
        self.assertTrue((df.device_id == 47130).all())
        self.assertTrue((df.device_name == '88kTank').all())

    def test_values_are_attributed_to_the_right_zone(self):
        df = sensaphone_history.get_history(CREDS, 2, '88kTank', ['88k Level', 'A/C Pwr'])
        level = df[df.zone_name == '88k Level'].sort_values('epoch').value.tolist()
        ac = df[df.zone_name == 'A/C Pwr'].sort_values('epoch').value.tolist()

        self.assertEqual(level, ['22.9', '23.0'])
        self.assertEqual(ac, ['117.3', '118.1'])

    def test_zone_not_requested_is_excluded(self):
        df = sensaphone_history.get_history(CREDS, 2, '88kTank', ['88k Level', 'A/C Pwr'])
        self.assertNotIn('Unwanted', df.zone_name.unique())

    def test_log_point_assignment_sticks(self):
        """Chained assignment used to leave log_point as NaN under copy-on-write."""
        ids = sensaphone_history.get_ids(CREDS, '88kTank', ['88k Level', 'A/C Pwr'])
        points, ids = sensaphone_history.get_device_log_points(CREDS, ids)

        self.assertFalse(ids.log_point.isna().any())
        self.assertEqual(points, [130490475, 130499270])

    def test_unknown_device_raises(self):
        with self.assertRaises(SensaphoneAPIError):
            sensaphone_history.get_history(CREDS, 2, 'NoSuchDevice', ['88k Level'])

    def test_unknown_zone_raises(self):
        with self.assertRaises(SensaphoneAPIError):
            sensaphone_history.get_history(CREDS, 2, '88kTank', ['NoSuchZone'])

    def test_empty_data_log_returns_typed_frame(self):
        with patch.object(sensaphone_history, 'sensaphone_request',
                          return_value={'result': {'success': True},
                                        'response': {'history': {'data_log': []}}}):
            df = sensaphone_history.get_data_log(CREDS, 0, 10, [1])

        self.assertTrue(df.empty)
        self.assertEqual(df.columns.tolist(), sensaphone_history.DATA_LOG_COLUMNS)

    def test_empty_history_is_empty_not_an_exception(self):
        with patch.object(sensaphone_history, 'get_data_log',
                          return_value=pd.DataFrame(columns=sensaphone_history.DATA_LOG_COLUMNS)):
            df = sensaphone_history.get_history(CREDS, 2, '88kTank', ['88k Level', 'A/C Pwr'])

        self.assertTrue(df.empty)
        self.assertIn('zone_name', df.columns)


if __name__ == '__main__':
    unittest.main()
