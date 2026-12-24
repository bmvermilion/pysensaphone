# pysensaphone

A Python library for interacting with the Sensaphone Sentinel REST API, specifically designed to automate and protect the Melody Woods Water Company's distribution system.

## Overview
This library provides a high-level interface for controlling Sentinel devices via their REST API. It abstracts away the raw HTTP requests and session management, providing specialized logic for water system operations such as pump control, tank level monitoring, and automated safety shutoffs.

## Key Features
- **Session Management**: Automated login with a KMS-encrypted credential file and token caching in AWS SSM Parameter Store to prevent API throttling. Session expiry is timezone-aware, and `with_session()` re-logins once if the server rejects the cached session.
- **Shared Helpers**: Pacific-time handling, device/zone lookup, SSM parameter access, tank-level parsing, and timer/daily-window checks used by the Lambda handlers.
- **Safety Interlocks**: Built-in `DRY_RUN` support to simulate operations without triggering physical relays.
- **Email Alert Parser**: Extraction of device names, power status, and chlorine alarms from Sensaphone notification emails.

## Core Modules
- `sensaphone_auth`: Authentication using AWS KMS and SSM caching.
- `get_sensaphone`: Retrieves system status, device info, and sensor data.
- `set_sensaphone`: Modifies device outputs (e.g., toggling pump relays).
- `water_logic`: Shared timezone, lookup, parsing, and scheduling helpers
  (`is_within_window` opens at the timer and closes 15 minutes later;
  `is_within_daily_window` is the minute-aware, midnight-wrapping variant).
- `email_parser`: Parses alert emails (power/chlorine).
- `exceptions`: Base exception types for the library.

## Errors

Every API helper raises; none of them return `False`/`None` for a caller to subscript.

- `SensaphoneAuthError`: the session is no longer accepted by the server (API code 2).
  Log in again; `sensaphone_auth.invalidate_session()` expires the SSM cache so the
  next run does so, and it uses `ssm:PutParameter` (already granted) rather than
  `DeleteParameter`.
- `SensaphoneAPIError`: transport failure, a non-JSON or shape-less response, or any
  other API failure code (kept on `.code` and `.response`).
- `SensaphoneAuthError` is also raised when a login response is missing its session
  fields, and an `AuthFailure` EMF metric is emitted on any login failure.

`sensaphone_auth.with_session(call, *args)` runs `call(creds, *args)` and, if the server
rejects the cached session, invalidates the cache and retries **once** with a fresh login.
Only `SensaphoneAuthError` is retried; a transport or API error is not a session problem
and is raised immediately. The cache holds one session shared by every function, so a
revocation or a conflicting login would otherwise page on every run until the cached
expiry passed, never recovering on its own.

Requests are bounded: `get_sensaphone.CONNECT_TIMEOUT` (5 s) and `READ_TIMEOUT`
(30 s). Without them a hung read consumed the caller's whole Lambda timeout and the
caller could not tell whether its write had landed. The read bound was raised from
20 s after the 2026-12-24 incident: successful device reads were taking 19-23 s,
so 20 s was clipping requests that would have completed.

## Environment
- `SENSAPHONE_USERNAME`: Sensaphone login name. Defaults to the Melody Woods WorkMail address.
- `SENSAPHONE_CACHE_PARAMETER`: SSM parameter used for the session cache (default `/sensaphone/session`).
- `SENSAPHONE_CREDS_FILE`: where a non-Lambda run caches the session (default `creds.json` in the
  working directory). It holds a live session token, so keep it out of any checkout -- `creds.json`
  is gitignored in both this repo and `melodywoods_water`.
- `DRY_RUN`: Set to `true` to log intended output changes instead of writing them.
- `AWS_EXECUTION_ENV`: When set (Lambda), sessions are cached in SSM; otherwise the library uses the
  local credentials file. A cache entry is reused only while it has more than an hour left, and
  expiries are written with an explicit UTC offset. Entries written by older versions (a naive
  local timestamp) are still read as local time, so an existing cache is not misjudged.

The credential file `pysensaphone/encrypted_controls.pem` is KMS ciphertext and requires
`kms:Decrypt` on the configured key in the deployment's region (the client uses the
ambient region, not a hardcoded one).

## Version
`pysensaphone.__version__` is the version of the library that is running. It is reported
two ways so it can be read back from CloudWatch without deploying a debug build: every
handler result body carries `library_version` (logged at INFO by
`water_logic.format_lambda_result`), and the login log line reads
`Auth Success (pysensaphone 0.8.1)`. `tests/test_version.py` fails if `__init__.py` and
`pyproject.toml` drift, and `make verify-deploy`'s `BUILD_STAMP` proves the commit while
`library_version` proves the vendored layer inside it.

## Deployment
This library is intended to be deployed as an **AWS Lambda Layer**. The layer is
vendored into the `melodywoods_water` repo; update it there by running `make sync-layer`,
`make build` and `make deploy` from that repo's root.

## License

GPL-2.0. See [LICENSE](LICENSE).
