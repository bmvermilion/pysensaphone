import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from pysensaphone import sensaphone_auth, water_logic
from pysensaphone.exceptions import SensaphoneAPIError
from pysensaphone.metrics import emit_metric


def capture(fn, *args, **kwargs):
    """Runs fn and returns the raw stdout it wrote."""
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        result = fn(*args, **kwargs)
    return result, buffer.getvalue()


class TestEmitMetric(unittest.TestCase):

    def test_writes_one_json_line(self):
        _, out = capture(emit_metric, 'RefusedActuation')

        lines = [line for line in out.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        payload = json.loads(lines[0])
        self.assertEqual(payload['RefusedActuation'], 1)

    def test_aws_block_matches_emf_schema(self):
        _, out = capture(emit_metric, 'BadEmail', value=2)
        payload = json.loads(out.splitlines()[0])

        spec = payload['_aws']['CloudWatchMetrics'][0]
        self.assertEqual(spec['Namespace'], 'MelodyWoods')
        self.assertEqual(spec['Metrics'], [{'Name': 'BadEmail', 'Unit': 'Count'}])
        self.assertEqual(spec['Dimensions'], [[]])  # no dimensions by default
        self.assertIsInstance(payload['_aws']['Timestamp'], int)
        self.assertEqual(payload['BadEmail'], 2)

    def test_dimensions_are_declared_and_present(self):
        _, out = capture(emit_metric, 'RefusedActuation', dimensions={'Device': '88kTank'})
        payload = json.loads(out.splitlines()[0])

        self.assertEqual(payload['_aws']['CloudWatchMetrics'][0]['Dimensions'], [['Device']])
        self.assertEqual(payload['Device'], '88kTank')
        self.assertEqual(payload['RefusedActuation'], 1)


class TestLibraryEmits(unittest.TestCase):

    def test_missing_ssm_parameter_emits(self):
        class Denied(Exception):
            pass

        class FakeSsm:
            def get_parameter(self, **kwargs):
                raise Denied('nope')

        with patch.object(water_logic.boto3, 'client', return_value=FakeSsm()):
            value, out = capture(water_logic.get_ssm_param, 'well3_on', default_value='21:00')

        self.assertEqual(value, '21:00')
        payload = json.loads(out.splitlines()[0])
        self.assertEqual(payload['MissingParameter'], 1)
        self.assertEqual(
            payload['_aws']['CloudWatchMetrics'][0]['Metrics'][0]['Name'], 'MissingParameter')

    def test_auth_failure_emits(self):
        """Login failures raise; the metric is what pages."""
        buffer = io.StringIO()
        with patch.object(sensaphone_auth, 'decrypt_password', return_value='x'), \
             patch.object(sensaphone_auth, 'sensaphone_request',
                          side_effect=SensaphoneAPIError('bad credentials', code=401)):
            with redirect_stdout(buffer):
                with self.assertRaises(SensaphoneAPIError):
                    sensaphone_auth.sensaphone_login()

        self.assertEqual(json.loads(buffer.getvalue().splitlines()[0])['AuthFailure'], 1)

    def test_successful_login_does_not_emit(self):
        with patch.object(sensaphone_auth, 'decrypt_password', return_value='x'), \
             patch.object(sensaphone_auth, 'store_session_ssm'), \
             patch.object(sensaphone_auth, 'sensaphone_request',
                          return_value={'result': {'success': True},
                                        'response': {'session': 's', 'acctid': 1,
                                                     'session_expiration': 0,
                                                     'login_timestamp': 0}}), \
             patch.dict('os.environ', {'AWS_EXECUTION_ENV': 'x'}):
            _, out = capture(sensaphone_auth.sensaphone_login)

        self.assertEqual(out, '')


if __name__ == '__main__':
    unittest.main()
