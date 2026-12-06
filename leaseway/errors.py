class Invalid(ValueError):
    """录制或请求不满足可判定条件。"""


class Missing(LookupError):
    """录制、网段或交接件不存在。"""
