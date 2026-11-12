"""Run only the candidate's synthetic tests with network connections prohibited.

python3 -B ops/cd-services/offline-release/run_offline_checks.py --output OUTPUT_DIR
Does not invoke cloud commands, Docker, live database queries or product workflows.
"""
import argparse
import hashlib
import json
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--output', required=True)
    args = parser.parse_args(); output = Path(args.output); output.mkdir(exist_ok=True, parents=True)
    folder = Path(__file__).resolve().parent
    suite = unittest.defaultTestLoader.discover(str(folder), pattern='test_*.py')
    with (output / 'offline-full-tests.txt').open('w') as log:
        with (patch.object(socket.socket, 'connect', side_effect=AssertionError('Network forbidden in offline tests')),
              patch.object(socket.socket, 'connect_ex', side_effect=AssertionError('Network forbidden in offline tests'))):
            result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    record = {'mode': 'offline-only', 'testsRun': result.testsRun, 'failures': len(result.failures),
              'errors': len(result.errors), 'skipped': len(result.skipped), 'passed': result.wasSuccessful(),
              'networkConnectionsAllowed': False, 'productionTested': False,
              'logSha256': hashlib.sha256((output / 'offline-full-tests.txt').read_bytes()).hexdigest()}
    (output / 'offline-full-tests.json').write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps(record))
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__': sys.exit(main())
