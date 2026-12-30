"""Application error types mapped to Graphy JSON-RPC error codes."""

from __future__ import annotations

from typing import Any

ERR_PARSE = -32700
ERR_INVALID_REQUEST = -32600
ERR_METHOD_NOT_FOUND = -32601
ERR_INVALID_PARAMS = -32602
ERR_INTERNAL = -32603

ERR_UNSUPPORTED_OPERATION = -32010
ERR_INVALID_INPUTS = -32011
ERR_NUMERICAL_FAILURE = -32012
ERR_CANCELLED = -32013
ERR_RESOURCE_LIMIT = -32014


class WorkerRpcError(Exception):
    def __init__(self, code: int, message: str, data: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data

    def to_rpc(self) -> dict[str, Any]:
        err: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.data is not None:
            err["data"] = self.data
        return err


class UnsupportedOperationError(WorkerRpcError):
    def __init__(self, message: str, data: dict[str, Any] | None = None) -> None:
        super().__init__(ERR_UNSUPPORTED_OPERATION, message, data)


class InvalidInputError(WorkerRpcError):
    def __init__(self, message: str, data: dict[str, Any] | None = None) -> None:
        super().__init__(ERR_INVALID_INPUTS, message, data)


class NumericalFailureError(WorkerRpcError):
    def __init__(self, message: str, data: dict[str, Any] | None = None) -> None:
        super().__init__(ERR_NUMERICAL_FAILURE, message, data)


class CancelledError(WorkerRpcError):
    def __init__(self, message: str = "Analysis was cancelled.") -> None:
        super().__init__(ERR_CANCELLED, message, {"reason": "cancelled"})


class ResourceLimitError(WorkerRpcError):
    def __init__(self, message: str, data: dict[str, Any] | None = None) -> None:
        super().__init__(ERR_RESOURCE_LIMIT, message, data)


class ProtocolViolationError(Exception):
    """Unrecoverable framing or stream alignment error."""
