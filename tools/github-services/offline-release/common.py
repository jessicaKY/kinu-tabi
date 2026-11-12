"""Pure validation helpers. No credentials, network, subprocesses or deployment."""
import hashlib
import json
import re


class Stop(ValueError):
    pass


def need(ok, message):
    if not ok:
        raise Stop(message)


def digest(value):
    return hashlib.sha256((json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False) + '\n').encode()).hexdigest()


def sha(value, size=64):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{%d}' % size, value) is not None


def fresh(value, now, age=300):
    need(type(value) is int and type(now) is int and 0 <= now - value <= age,
         '觀測時間未知、過期或來自未來')


def evidence(value):
    need(sha(value), '缺少證據內容指紋')


def exact(value, keys):
    need(isinstance(value, dict) and set(value) == set(keys.split()), '欄位缺少或超出範圍')
