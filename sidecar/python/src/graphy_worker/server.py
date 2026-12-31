"""Persistent stdio JSON-RPC + Arrow IPC server with responsive control reader and cancellation."""

from __future__ import annotations

import os
import platform
import queue
import sys
import threading
import traceback
from typing import Any, BinaryIO

import numpy as np
import pyarrow as pa
import scipy
import statsmodels

from . import BUILD_ID, PROTOCOL_VERSION
from .errors import (
    ERR_INTERNAL,
    ERR_INVALID_PARAMS,
    ERR_INVALID_REQUEST,
    ERR_METHOD_NOT_FOUND,
    CancelledError,
    ProtocolViolationError,
    UnsupportedOperationError,
    WorkerRpcError,
)
from .protocol import (
    DEFAULT_MEMORY_BUDGET,
    FRAME_JSON,
    decode_arrow_stream,
    dumps_strict_json,
    loads_strict_json,
    read_attachment,
    read_frame,
    validate_attachment_table,
    write_attachment,
    write_frame,
)
from .stats import OPERATIONS, operation_versions
from .stats.validate import prepare
from .stats.common import AnalysisContext


def _package_versions() -> dict[str, str]:
    return {
        "numpy": getattr(np, "__version__", "unknown"),
        "scipy": getattr(scipy, "__version__", "unknown"),
        "pyarrow": getattr(pa, "__version__", "unknown"),
        "statsmodels": getattr(statsmodels, "__version__", "unknown"),
    }


def _configure_binary_stdio() -> tuple[BinaryIO, BinaryIO]:
    """Ensure private binary stdin/stdout on Windows & POSIX and redirect sys.stdout to stderr."""
    if sys.platform == "win32":
        import msvcrt

        msvcrt.setmode(0, os.O_BINARY)
        msvcrt.setmode(1, os.O_BINARY)

    # Duplicate raw protocol descriptors and redirect fd 1 / sys.stdout to stderr so stray
    # library prints can never corrupt framed binary stdout.
    wire_in_fd = os.dup(0)
    wire_out_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    wire_in = os.fdopen(wire_in_fd, "rb", buffering=0)
    wire_out = os.fdopen(wire_out_fd, "wb", buffering=0)
    return wire_in, wire_out


class WorkerServer:
    def __init__(
        self,
        wire_in: BinaryIO,
        wire_out: BinaryIO,
        *,
        memory_budget: int = DEFAULT_MEMORY_BUDGET,
    ) -> None:
        self._in = wire_in
        self._out = wire_out
        self._budget = memory_budget
        self._write_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._cancels: dict[str, threading.Event] = {}
        self._job_queue: queue.Queue[tuple[str, dict[str, Any], dict[str, tuple[dict[str, Any], pa.Table]]] | None] = (
            queue.Queue(maxsize=2)
        )
        self._shutting_down = threading.Event()
        self._worker_thread = threading.Thread(target=self._compute_loop, name="graphy-compute", daemon=True)
        self._worker_thread.start()

    def _send_json_and_attachments(
        self,
        message: dict[str, Any],
        attachments: list[tuple[dict[str, Any], bytes]] | None = None,
    ) -> None:
        payload = dumps_strict_json(message)
        with self._write_lock:
            write_frame(self._out, FRAME_JSON, payload)
            if attachments:
                for _, ipc_bytes in attachments:
                    write_attachment(self._out, ipc_bytes)
            self._out.flush()

    def _send_result(
        self,
        req_id: str,
        result: dict[str, Any],
        attachments: list[tuple[dict[str, Any], bytes]] | None = None,
    ) -> None:
        self._send_json_and_attachments(
            {"jsonrpc": "2.0", "id": req_id, "result": result},
            attachments=attachments,
        )

    def _send_error(self, req_id: str, code: int, message: str, data: dict[str, Any] | None = None) -> None:
        err: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            err["data"] = data
        self._send_json_and_attachments({"jsonrpc": "2.0", "id": req_id, "error": err})

    def _send_progress(self, job_id: str, fraction: float) -> None:
        clamped = max(0.0, min(1.0, float(fraction)))
        try:
            self._send_json_and_attachments(
                {
                    "jsonrpc": "2.0",
                    "method": "analysis.progress",
                    "params": {"jobId": job_id, "fraction": clamped},
                }
            )
        except Exception:
            pass

    def _compute_loop(self) -> None:
        while True:
            item = self._job_queue.get()
            if item is None:
                self._job_queue.task_done()
                return
            job_id, params, decoded_inputs = item
            try:
                with self._state_lock:
                    cancel_event = self._cancels.get(job_id)
                if cancel_event is None:
                    cancel_event = threading.Event()
                self._execute_analysis(job_id, params, decoded_inputs, cancel_event)
            except Exception as exc:
                sys.stderr.write(f"Unhandled worker compute exception: {type(exc).__name__}\n")
                sys.stderr.flush()
                try:
                    self._send_error(job_id, ERR_INTERNAL, "Internal statistical computation error.")
                except Exception:
                    pass
            finally:
                with self._state_lock:
                    self._cancels.pop(job_id, None)
                self._job_queue.task_done()

    def _execute_analysis(
        self,
        job_id: str,
        params: dict[str, Any],
        decoded_inputs: dict[str, tuple[dict[str, Any], pa.Table]],
        cancel_event: threading.Event,
    ) -> None:
        operation = params.get("operation")
        op_version = params.get("operationVersion")
        options = params.get("options")

        if not isinstance(operation, str) or not isinstance(op_version, int):
            self._send_error(job_id, ERR_INVALID_PARAMS, "Missing or invalid operation / operationVersion.")
            return

        if not isinstance(options, dict):
            self._send_error(job_id, ERR_INVALID_PARAMS, "This analysis has no settings. Open it and choose them.")
            return

        if operation not in OPERATIONS:
            self._send_error(
                job_id,
                UnsupportedOperationError(f"Unsupported operation '{operation}'.").code,
                f"Unsupported operation '{operation}'.",
                {"operation": operation},
            )
            return

        expected_version, fn = OPERATIONS[operation]
        if op_version != expected_version:
            self._send_error(
                job_id,
                UnsupportedOperationError("").code,
                f"Unsupported version {op_version} for '{operation}' (expected {expected_version}).",
                {"operation": operation, "version": op_version},
            )
            return

        ctx = AnalysisContext(
            job_id=job_id,
            cancel_event=cancel_event,
            report_progress=lambda frac: self._send_progress(job_id, frac),
        )
        try:
            ctx.check_cancelled()
            options, decoded_inputs = prepare(operation, options, decoded_inputs)
            tabs = fn(decoded_inputs, options, ctx)
            ctx.check_cancelled()
            result: dict[str, Any] = {
                "session": str(params.get("session", "")),
                "node": str(params.get("node", "")),
                "generation": str(params.get("generation", "")),
                "tabs": tabs,
                "warnings": ctx.warnings,
                "attachments": [desc for desc, _ in ctx.attachments],
            }
            if ctx.seed is not None:
                result["seed"] = int(ctx.seed)
            self._send_result(job_id, result, attachments=ctx.attachments)
        except CancelledError as exc:
            self._send_error(job_id, exc.code, exc.message, exc.data)
        except WorkerRpcError as exc:
            self._send_error(job_id, exc.code, exc.message, exc.data)
        except Exception as exc:
            sys.stderr.write(f"Operation {operation} failed: {type(exc).__name__}\n")
            traceback.print_exc(file=sys.stderr)
            sys.stderr.flush()
            self._send_error(job_id, ERR_INTERNAL, "This analysis could not finish with these values. Check for very large, very small or identical numbers.", {"reason": type(exc).__name__})

    def serve_forever(self) -> int:
        try:
            while not self._shutting_down.is_set():
                frame = read_frame(self._in)
                if frame is None:
                    break
                tag, payload = frame
                if tag != FRAME_JSON:
                    raise ProtocolViolationError("Expected JSON J frame at message boundary.")
                msg = loads_strict_json(payload)
                if msg.get("jsonrpc") != "2.0":
                    raise ProtocolViolationError("Missing jsonrpc: '2.0'.")
                method = msg.get("method")
                if not isinstance(method, str):
                    raise ProtocolViolationError("Missing string 'method'.")
                req_id = msg.get("id")
                params = msg.get("params")
                if params is None:
                    params = {}
                if not isinstance(params, dict):
                    if isinstance(req_id, str):
                        self._send_error(req_id, ERR_INVALID_PARAMS, "Params must be a JSON object.")
                        continue
                    raise ProtocolViolationError("Notification params must be a JSON object.")

                if method == "worker.hello":
                    if not isinstance(req_id, str) or not req_id:
                        raise ProtocolViolationError("worker.hello requires a string id.")
                    versions = params.get("protocolVersions", [])
                    if not isinstance(versions, list) or PROTOCOL_VERSION not in versions:
                        self._send_error(
                            req_id,
                            ERR_INVALID_PARAMS,
                            f"Worker only supports protocol version {PROTOCOL_VERSION}.",
                        )
                        continue
                    self._send_result(
                        req_id,
                        {
                            "protocolVersion": PROTOCOL_VERSION,
                            "buildId": BUILD_ID,
                            "pythonVersion": platform.python_version(),
                            "packages": _package_versions(),
                            "operations": operation_versions(),
                        },
                    )

                elif method == "analysis.cancel":
                    if req_id is not None:
                        raise ProtocolViolationError("analysis.cancel is a notification and must omit id.")
                    target_id = params.get("jobId")
                    if isinstance(target_id, str):
                        with self._state_lock:
                            ev = self._cancels.get(target_id)
                            if ev is not None:
                                ev.set()

                elif method == "worker.shutdown":
                    if not isinstance(req_id, str) or not req_id:
                        raise ProtocolViolationError("worker.shutdown requires a string id.")
                    with self._state_lock:
                        for ev in self._cancels.values():
                            ev.set()
                    self._shutting_down.set()
                    self._job_queue.put(None)
                    self._worker_thread.join(timeout=1.5)
                    self._send_result(req_id, {"ok": True})
                    return 0

                elif method == "analysis.run":
                    if not isinstance(req_id, str) or not req_id:
                        raise ProtocolViolationError("analysis.run requires a string id.")
                    att_descs = params.get("attachments", [])
                    if not isinstance(att_descs, list):
                        raise ProtocolViolationError("attachments must be a list.")

                    # Read every declared attachment immediately to maintain stream alignment.
                    remaining = [self._budget]
                    raw_attachments: dict[str, tuple[dict[str, Any], bytes]] = {}
                    for desc in att_descs:
                        if not isinstance(desc, dict) or not isinstance(desc.get("id"), str):
                            raise ProtocolViolationError("Invalid attachment descriptor.")
                        att_bytes = read_attachment(self._in, remaining)
                        raw_attachments[desc["id"]] = (desc, att_bytes)

                    # Decode and validate Arrow streams before queuing compute.
                    try:
                        decoded_by_id: dict[str, tuple[dict[str, Any], pa.Table]] = {}
                        for aid, (desc, att_bytes) in raw_attachments.items():
                            tbl = decode_arrow_stream(att_bytes, max_decoded_bytes=self._budget)
                            validate_attachment_table(desc, tbl)
                            decoded_by_id[aid] = (desc, tbl)

                        inputs_list = params.get("inputs", [])
                        if not isinstance(inputs_list, list):
                            raise WorkerRpcError(ERR_INVALID_PARAMS, "inputs must be a list.")
                        decoded_inputs: dict[str, tuple[dict[str, Any], pa.Table]] = {}
                        for inp in inputs_list:
                            slot = inp.get("slot")
                            aid = inp.get("attachment")
                            if not isinstance(slot, str) or not isinstance(aid, str) or aid not in decoded_by_id:
                                raise WorkerRpcError(
                                    ERR_INVALID_PARAMS,
                                    f"Input slot '{slot}' references missing attachment '{aid}'.",
                                )
                            decoded_inputs[slot] = decoded_by_id[aid]
                    except WorkerRpcError as exc:
                        self._send_error(req_id, exc.code, exc.message, exc.data)
                        continue

                    cancel_ev = threading.Event()
                    with self._state_lock:
                        self._cancels[req_id] = cancel_ev
                    self._job_queue.put((req_id, params, decoded_inputs))

                else:
                    if isinstance(req_id, str):
                        self._send_error(req_id, ERR_METHOD_NOT_FOUND, f"Unknown method '{method}'.")
                    else:
                        self._send_error("", ERR_INVALID_REQUEST, f"Unknown notification '{method}'.")

            return 0
        except ProtocolViolationError as exc:
            sys.stderr.write(f"Worker protocol violation: {exc}\n")
            sys.stderr.flush()
            return 2
        finally:
            self._shutting_down.set()
            with self._state_lock:
                for ev in self._cancels.values():
                    ev.set()
            try:
                self._job_queue.put_nowait(None)
            except queue.Full:
                pass


def main() -> int:
    wire_in, wire_out = _configure_binary_stdio()
    server = WorkerServer(wire_in, wire_out)
    return server.serve_forever()
