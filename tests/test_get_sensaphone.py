import json
import unittest
from unittest.mock import MagicMock, patch

from requests.exceptions import ReadTimeout

from pysensaphone import get_sensaphone
from pysensaphone.exceptions import SensaphoneAPIError, SensaphoneAuthError


def fake_response(payload, status=200):
    response = MagicMock()
    response.status_code = status
    response.json.return_value = payload
    response.text = json.dumps(payload)
    return response


OK = {'result': {'success': True}, 'response': {}}


class TestRequestContract(unittest.TestCase):
    """The helpers raise; they must not return False/None for callers to subscript."""

    URL = 'https://rest.sensaphone.net/api/v1/device'

    def test_success_returns_the_parsed_body(self):
        with patch.object(get_sensaphone.requests, 'post', return_value=fake_response(OK)):
            self.assertEqual(get_sensaphone.sensaphone_request(self.URL, {'a': 1}), OK)

    def test_a_timeout_is_always_set(self):
        """An unbounded read blocks until the caller's own timeout fires."""
        with patch.object(get_sensaphone.requests, 'post',
                          return_value=fake_response(OK)) as post:
            get_sensaphone.sensaphone_request(self.URL, {'a': 1})

        self.assertEqual(post.call_args.kwargs['timeout'],
                         (get_sensaphone.CONNECT_TIMEOUT, get_sensaphone.READ_TIMEOUT))

    def test_transport_failure_raises_api_error(self):
        with patch.object(get_sensaphone.requests, 'post', side_effect=ReadTimeout('slow')):
            with self.assertRaises(SensaphoneAPIError):
                get_sensaphone.sensaphone_request(self.URL, {'a': 1})

    def test_non_json_body_raises_api_error(self):
        response = MagicMock(status_code=502, text='<html>bad gateway</html>')
        response.json.side_effect = ValueError('Expecting value')
        with patch.object(get_sensaphone.requests, 'post', return_value=response):
            with self.assertRaises(SensaphoneAPIError):
                get_sensaphone.sensaphone_request(self.URL, {'a': 1})

    def test_missing_result_block_raises_api_error(self):
        with patch.object(get_sensaphone.requests, 'post',
                          return_value=fake_response({'response': {}})):
            with self.assertRaises(SensaphoneAPIError):
                get_sensaphone.sensaphone_request(self.URL, {'a': 1})

    def test_expired_session_raises_auth_error(self):
        with patch.object(get_sensaphone.requests, 'post',
                          return_value=fake_response({'result': {'success': False, 'code': 2}})):
            with self.assertRaises(SensaphoneAuthError):
                get_sensaphone.sensaphone_request(self.URL, {'a': 1})

    def test_other_failure_preserves_the_api_code(self):
        with patch.object(get_sensaphone.requests, 'post', return_value=fake_response(
                {'result': {'success': False, 'code': 500}})):
            with self.assertRaises(SensaphoneAPIError) as caught:
                get_sensaphone.sensaphone_request(self.URL, {'a': 1})

        self.assertEqual(caught.exception.code, 500)

    def test_password_is_redacted_before_logging(self):
        data = {'user_name': 'u', 'password': 'hunter2'}
        with patch.object(get_sensaphone.requests, 'post', return_value=fake_response(OK)):
            get_sensaphone.sensaphone_request(self.URL, data)

        self.assertEqual(data['password'], 'HIDDEN')


class TestSystemStatusShape(unittest.TestCase):
    """The handlers look devices up by name and actuate by id; the rest is optional."""

    def _status(self, payload):
        with patch.object(get_sensaphone, 'sensaphone_request', return_value=payload):
            return get_sensaphone.system_status({'acctid': 1, 'session': 's'})

    def test_missing_response_raises(self):
        with self.assertRaises(SensaphoneAPIError):
            self._status({'result': {'success': True}})

    def test_missing_name_raises(self):
        with self.assertRaises(SensaphoneAPIError):
            self._status({'response': {'device': [{'device_id': 1}]}})

    def test_missing_status_fields_are_none_not_key_errors(self):
        """None reads as "not online / no power", which the handlers refuse on."""
        devices = self._status({'response': {'device': [
            {'name': '88kTank', 'device_id': 1, 'zone': []}]}})

        self.assertIsNone(devices[0]['is_online'])
        self.assertIsNone(devices[0]['power_value'])

    def test_zone_fields_are_normalised_and_disabled_ones_dropped(self):
        devices = self._status({'response': {'device': [{
            'name': '88kTank', 'device_id': 1, 'is_online': True, 'power_value': 'On',
            'zone': [
                {'name': '88k Level', 'zone_id': 2, 'type': '4-20mA', 'units': 'Ft',
                 'value': '22.525 Ft', 'enable': True},
                {'name': '88k level 1', 'zone_id': 4, 'type': '4-20mA', 'units': 'Ft',
                 'value': '-10.300', 'enable': False},
            ]}]}})

        self.assertEqual([z['name'] for z in devices[0]['zone']], ['88k Level'])
        self.assertEqual(devices[0]['zone'][0]['sensor_type'], '4-20mA')
        self.assertEqual(devices[0]['zone'][0]['units'], 'Ft')


if __name__ == '__main__':
    unittest.main()
