import datetime
import json
import os
import unittest
from unittest.mock import MagicMock, patch

from botocore.exceptions import ClientError

from pysensaphone import sensaphone_auth
from pysensaphone.exceptions import SensaphoneAPIError, SensaphoneAuthError

LAMBDA = {'AWS_EXECUTION_ENV': 'AWS_Lambda_python3.11'}


def iso(hours=0, minutes=0):
    return (datetime.datetime.now(datetime.timezone.utc)
            + datetime.timedelta(hours=hours, minutes=minutes)).isoformat(timespec='seconds')


def cached(expiration):
    return {'session': 'cached', 'acctid': 1, 'session_expiration': expiration}


def ssm_client(parameter):
    """An SSM client whose get_parameter returns `parameter` (or ParameterNotFound)."""
    client = MagicMock()
    if parameter is None:
        client.get_parameter.side_effect = ClientError(
            {'Error': {'Code': 'ParameterNotFound'}}, 'GetParameter')
    else:
        client.get_parameter.return_value = {'Parameter': {'Value': json.dumps(parameter)}}
    return client


class TestSessionCache(unittest.TestCase):
    def _check(self, expiration):
        client = ssm_client(cached(expiration))
        with patch.dict(os.environ, LAMBDA), \
             patch.object(sensaphone_auth.boto3, 'client', return_value=client), \
             patch.object(sensaphone_auth, 'sensaphone_login') as login:
            login.return_value = {'session': 'fresh', 'acctid': 1,
                                  'session_expiration': iso(hours=5)}
            creds = sensaphone_auth.check_valid_session()
        return creds, login

    def test_future_expiry_reuses_the_cache(self):
        creds, login = self._check(iso(hours=3))

        self.assertEqual(creds['session'], 'cached')
        login.assert_not_called()

    def test_an_hour_or_less_left_logs_in_again(self):
        _creds, login = self._check(iso(minutes=30))
        login.assert_called_once()

    def test_expired_entry_logs_in_again(self):
        _creds, login = self._check(iso(hours=-2))
        login.assert_called_once()

    def test_legacy_naive_timestamp_is_still_read_as_local_time(self):
        """Entries written by the old code must not be misjudged by the new code."""
        legacy = (datetime.datetime.now()
                  + datetime.timedelta(hours=3)).strftime('%Y-%m-%d %H:%M:%S')

        creds, login = self._check(legacy)

        self.assertEqual(creds['session'], 'cached')
        login.assert_not_called()

    def test_malformed_entry_logs_in_again(self):
        _creds, login = self._check('not-a-timestamp')
        login.assert_called_once()

    def test_missing_cache_logs_in(self):
        client = ssm_client(None)
        with patch.dict(os.environ, LAMBDA), \
             patch.object(sensaphone_auth.boto3, 'client', return_value=client), \
             patch.object(sensaphone_auth, 'sensaphone_login') as login:
            sensaphone_auth.check_valid_session()

        login.assert_called_once()


class TestLogin(unittest.TestCase):
    RESPONSE = {'result': {'success': True},
                'response': {'session': 'new-session', 'acctid': 12345,
                             'session_expiration': 3600, 'login_timestamp': 1700000000}}

    def _login(self, request_error=None):
        with patch.dict(os.environ, LAMBDA), \
             patch.object(sensaphone_auth, 'decrypt_password', return_value='pw'), \
             patch.object(sensaphone_auth, 'sensaphone_request',
                          return_value=self.RESPONSE, side_effect=request_error), \
             patch.object(sensaphone_auth, 'store_session_ssm') as store:
            creds = sensaphone_auth.sensaphone_login()
        return creds, store

    def test_expiry_is_written_with_an_explicit_offset(self):
        """A naive timestamp is what let a non-UTC writer poison the shared cache."""
        creds, store = self._login()

        parsed = datetime.datetime.fromisoformat(creds['session_expiration'])
        self.assertIsNotNone(parsed.tzinfo)
        self.assertEqual(parsed.utcoffset(), datetime.timedelta(0))
        store.assert_called_once_with(creds)

    def test_api_failure_raises_instead_of_returning_false(self):
        with patch.dict(os.environ, LAMBDA), \
             patch.object(sensaphone_auth, 'decrypt_password', return_value='pw'), \
             patch.object(sensaphone_auth, 'sensaphone_request',
                          side_effect=SensaphoneAPIError('bad credentials', code=401)):
            with self.assertRaises(SensaphoneAPIError):
                sensaphone_auth.sensaphone_login()

    def test_missing_session_fields_raise_auth_error(self):
        with patch.dict(os.environ, LAMBDA), \
             patch.object(sensaphone_auth, 'decrypt_password', return_value='pw'), \
             patch.object(sensaphone_auth, 'sensaphone_request',
                          return_value={'result': {'success': True}, 'response': {}}):
            with self.assertRaises(SensaphoneAuthError):
                sensaphone_auth.sensaphone_login()

    def test_failed_cache_write_is_not_fatal(self):
        """A cache write that is denied only costs a login next time."""
        client = MagicMock()
        client.put_parameter.side_effect = ClientError(
            {'Error': {'Code': 'AccessDenied'}}, 'PutParameter')
        with patch.dict(os.environ, LAMBDA), \
             patch.object(sensaphone_auth, 'decrypt_password', return_value='pw'), \
             patch.object(sensaphone_auth, 'sensaphone_request', return_value=self.RESPONSE), \
             patch.object(sensaphone_auth.boto3, 'client', return_value=client):
            creds = sensaphone_auth.sensaphone_login()

        self.assertEqual(creds['session'], 'new-session')
        client.put_parameter.assert_called_once()


class TestWithSession(unittest.TestCase):
    """A rejected cached session must self-heal, once."""

    def _run(self, side_effect):
        call = MagicMock(side_effect=side_effect)
        sessions = iter(['stale', 'fresh'])
        with patch.object(sensaphone_auth, 'check_valid_session',
                          side_effect=lambda: {'session': next(sessions)}), \
             patch.object(sensaphone_auth, 'invalidate_session') as invalidate:
            try:
                result = sensaphone_auth.with_session(call, 7, flag=True)
                error = None
            except Exception as exc:  # noqa: BLE001 - asserted below
                result, error = None, exc
        return result, error, call, invalidate

    def test_healthy_session_is_used_once(self):
        result, error, call, invalidate = self._run([{'ok': True}])

        self.assertIsNone(error)
        self.assertEqual(result, {'ok': True})
        self.assertEqual(call.call_count, 1)
        invalidate.assert_not_called()

    def test_rejected_session_logs_in_again_and_retries(self):
        result, error, call, invalidate = self._run(
            [SensaphoneAuthError('expired'), {'ok': True}])

        self.assertIsNone(error)
        self.assertEqual(result, {'ok': True})
        self.assertEqual(call.call_count, 2)
        invalidate.assert_called_once()
        # the retry must use the new session, not the rejected one
        self.assertEqual(call.call_args_list[0].args[0], {'session': 'stale'})
        self.assertEqual(call.call_args_list[1].args[0], {'session': 'fresh'})

    def test_arguments_are_forwarded(self):
        _result, _error, call, _invalidate = self._run([{'ok': True}])

        self.assertEqual(call.call_args.args[1:], (7,))
        self.assertEqual(call.call_args.kwargs, {'flag': True})

    def test_second_rejection_propagates(self):
        _result, error, call, invalidate = self._run(
            [SensaphoneAuthError('expired'), SensaphoneAuthError('still expired')])

        self.assertIsInstance(error, SensaphoneAuthError)
        self.assertEqual(call.call_count, 2)
        invalidate.assert_called_once()

    def test_other_failures_are_not_retried(self):
        _result, error, call, invalidate = self._run([SensaphoneAPIError('boom')])

        self.assertIsInstance(error, SensaphoneAPIError)
        self.assertEqual(call.call_count, 1)
        invalidate.assert_not_called()


class TestInvalidateSession(unittest.TestCase):
    def test_overwrites_the_cache_with_an_expired_entry(self):
        """Uses PutParameter, which the functions already have; no Delete needed."""
        client = MagicMock()
        with patch.dict(os.environ, LAMBDA), \
             patch.object(sensaphone_auth.boto3, 'client', return_value=client):
            sensaphone_auth.invalidate_session()

        value = json.loads(client.put_parameter.call_args.kwargs['Value'])
        self.assertLess(datetime.datetime.fromisoformat(value['session_expiration']),
                        datetime.datetime.now(datetime.timezone.utc))


if __name__ == '__main__':
    unittest.main()
