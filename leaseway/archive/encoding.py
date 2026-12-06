import hashlib
import json

from leaseway.errors import Invalid


def canonical(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(',', ':')).encode('utf-8')


def digest(data):
    return hashlib.sha256(canonical(data)).hexdigest()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Invalid(f'JSON 对象含重复字段 {key}')
        result[key] = value
    return result


def invalid_constant(value):
    raise Invalid(f'不允许 JSON 常量 {value}')


def decode(raw):
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object,
                          parse_constant=invalid_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError) as exc:
        if isinstance(exc, Invalid):
            raise
        raise Invalid('请求必须是有效 UTF-8 JSON') from exc
