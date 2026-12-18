"""文件层错误的统一基类。

docx / 表格这些「解析器」只负责认出问题，状态码由 api 层按 code 决定；
基类只管把 code + message 两件事实带上去，各模块不再各写一份 __init__。
"""


class CodedError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message
