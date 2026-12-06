from ipaddress import IPv4Address

from leaseway.errors import Invalid


def object_of(value, label, required, optional=()):
    if not isinstance(value, dict):
        raise Invalid(f'{label}必须是对象')
    missing = set(required) - value.keys()
    extra = value.keys() - set(required) - set(optional)
    if missing:
        raise Invalid(f'{label}缺少字段：{", ".join(sorted(missing))}')
    if extra:
        raise Invalid(f'{label}含未知字段：{", ".join(sorted(extra))}')
    return value


def rows(value, label, limit):
    if not isinstance(value, list) or len(value) > limit:
        raise Invalid(f'{label}必须是数组且最多 {limit} 项')
    return value


def text(value, label):
    if (not isinstance(value, str) or not value.strip() or len(value) > 96
            or not value.isprintable()):
        raise Invalid(f'{label}必须是 1–96 字符的可打印字符串')
    return value.strip()


def integer(value, label, low=0, high=100_000):
    if type(value) is not int or not low <= value <= high:
        raise Invalid(f'{label}需为 {low}–{high} 的整数')
    return value


def flag(value, label):
    if type(value) is not bool:
        raise Invalid(f'{label}必须是布尔值')
    return value


def address(value, label):
    if not isinstance(value, str):
        raise Invalid(f'{label}必须是 IPv4 地址')
    try:
        return IPv4Address(value)
    except ValueError as exc:
        raise Invalid(f'{label}不是有效 IPv4 地址') from exc


def unique(values, key, label):
    result = {}
    for value in values:
        item_key = key(value)
        if item_key in result:
            raise Invalid(f'{label}重复：{item_key}')
        result[item_key] = value
    return result
