class ReaderError(Exception):
    """Safe public messages; never include source URLs, headers or raw exceptions."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retry_after: int | None = None,
        resource_host: str | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retry_after = retry_after
        self.resource_host = resource_host

    def result(self) -> dict:
        result = {"ok": False, "error": self.code, "message": self.message}
        if self.retry_after is not None:
            result["retry_after_seconds"] = self.retry_after
        if self.resource_host is not None:
            result["unverified_host"] = self.resource_host
        return result


def blocked(message: str = "请求不属于允许的水源读取范围。") -> ReaderError:
    return ReaderError("blocked", message)
