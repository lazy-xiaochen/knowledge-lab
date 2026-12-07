class Problem(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message


def missing() -> Problem:
    return Problem(404, "not_found", "资源不存在")


def conflict(message: str, code: str = "conflict") -> Problem:
    return Problem(409, code, message)
