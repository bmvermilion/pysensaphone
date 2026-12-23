import pathlib
import tomllib
import unittest

import pysensaphone
from pysensaphone import water_logic

PYPROJECT = pathlib.Path(__file__).resolve().parents[1] / "pyproject.toml"


class TestVersion(unittest.TestCase):
    def test_declared_version_matches_pyproject(self):
        """A drift here means the layer reports a version it is not."""
        declared = tomllib.loads(PYPROJECT.read_text())["project"]["version"]

        self.assertEqual(pysensaphone.__version__, declared)

    def test_handler_result_reports_the_library_version(self):
        """The only way to read the deployed layer's version back from CloudWatch."""
        result = water_logic.format_lambda_result(200, 's', 'm', None, [], None)

        self.assertEqual(result['body']['library_version'], pysensaphone.__version__)


if __name__ == '__main__':
    unittest.main()
