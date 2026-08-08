class QzoneError(RuntimeError):
    """可直接展示给用户的抓取错误。"""


class LoginRequired(QzoneError):
    """QQ 登录状态不存在或已经过期。"""
