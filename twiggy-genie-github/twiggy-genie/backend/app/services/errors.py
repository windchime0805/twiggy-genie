class CommerceError(Exception):
    """A rule said no. REST turns this into JSON; MCP will use the same message."""

    def __init__(self, code: str, message: str, status: int = 409, **details):
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details
