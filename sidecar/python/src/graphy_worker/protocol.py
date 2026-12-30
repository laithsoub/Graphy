"""Wire format v1 framing (J/B/E) and Arrow IPC attachment validation."""

from __future__ import annotations

import json
import math
import struct
from typing import Any, BinaryIO

import pyarrow as pa
import pyarrow.ipc as ipc

from .errors import (
    InvalidInputError,
    ProtocolViolationError,
    ResourceLimitError,
)

FRAME_JSON = b"J"
FRAME_BINARY = b"B"
FRAME_END = b"E"
MAX_FRAME_LEN = 8 * 1024 * 1024  # 8,388,608 bytes
DEFAULT_CHUNK_LEN = 256 * 1024
DEFAULT_MEMORY_BUDGET = 128 * 1024 * 1024


def _reject_constant(token: str) -> Any:
    raise ProtocolViolationError(f"Non-finite JSON constant '{token}' is forbidden.")


def dumps_strict_json(obj: Any) -> bytes:
    """Serialize JSON strictly rejecting NaN/Infinity."""
    return json.dumps(obj, allow_nan=False, separators=(",", ":")).encode("utf-8")


def loads_strict_json(data: bytes) -> dict[str, Any]:
    try:
        parsed = json.loads(data.decode("utf-8"), parse_constant=_reject_constant)
    except ProtocolViolationError:
        raise
    except Exception as exc:
        raise ProtocolViolationError(f"Malformed JSON payload: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ProtocolViolationError("JSON-RPC messages must be JSON objects (no batches).")
    return parsed


def sanitize_float(value: float | int | None) -> float | None:
    if value is None:
        return None
    f = float(value)
    if not math.isfinite(f):
        return None
    return 0.0 if f == 0.0 else f


def _read_exact(stream: BinaryIO, n: int, allow_clean_eof: bool = False) -> bytes | None:
    buf = bytearray()
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            if allow_clean_eof and len(buf) == 0:
                return None
            raise ProtocolViolationError("Truncated frame on stdin.")
        buf.extend(chunk)
    return bytes(buf)


def read_frame(stream: BinaryIO) -> tuple[bytes, bytes] | None:
    header = _read_exact(stream, 5, allow_clean_eof=True)
    if header is None:
        return None
    tag = header[0:1]
    (length,) = struct.unpack(">I", header[1:5])
    if tag in (FRAME_JSON, FRAME_BINARY):
        if length == 0 or length > MAX_FRAME_LEN:
            raise ProtocolViolationError(f"Invalid length {length} for frame {tag!r}.")
        payload = _read_exact(stream, length)
        assert payload is not None
        return tag, payload
    if tag == FRAME_END:
        if length != 0:
            raise ProtocolViolationError(f"End frame E must have length 0, got {length}.")
        return tag, b""
    raise ProtocolViolationError(f"Unknown frame tag {tag!r}.")


def write_frame(stream: BinaryIO, tag: bytes, payload: bytes = b"") -> None:
    if tag in (FRAME_JSON, FRAME_BINARY):
        if not (1 <= len(payload) <= MAX_FRAME_LEN):
            raise ProtocolViolationError(f"Outbound frame {tag!r} length {len(payload)} out of range.")
    elif tag == FRAME_END:
        if len(payload) != 0:
            raise ProtocolViolationError("End frame must be empty.")
    else:
        raise ProtocolViolationError(f"Invalid outbound frame tag {tag!r}.")
    header = tag + struct.pack(">I", len(payload))
    stream.write(header)
    if payload:
        stream.write(payload)


def write_attachment(stream: BinaryIO, data: bytes, chunk_size: int = DEFAULT_CHUNK_LEN) -> None:
    if not data:
        raise ProtocolViolationError("Cannot write empty binary attachment.")
    step = max(1, min(chunk_size, MAX_FRAME_LEN))
    for offset in range(0, len(data), step):
        write_frame(stream, FRAME_BINARY, data[offset : offset + step])
    write_frame(stream, FRAME_END)


def read_attachment(stream: BinaryIO, remaining_budget: list[int]) -> bytes:
    chunks: list[bytes] = []
    saw_binary = False
    while True:
        frame = read_frame(stream)
        if frame is None:
            raise ProtocolViolationError("EOF inside attachment sequence.")
        tag, payload = frame
        if tag == FRAME_BINARY:
            if len(payload) > remaining_budget[0]:
                raise ResourceLimitError(
                    "Incoming attachment exceeded worker memory budget.",
                    {"reason": "memoryBudget"},
                )
            remaining_budget[0] -= len(payload)
            chunks.append(payload)
            saw_binary = True
        elif tag == FRAME_END:
            if not saw_binary:
                raise ProtocolViolationError("Attachment ended with E before any B frame.")
            return b"".join(chunks)
        else:
            raise ProtocolViolationError("Unexpected J frame inside attachment sequence.")


def decode_arrow_stream(ipc_bytes: bytes, max_decoded_bytes: int = DEFAULT_MEMORY_BUDGET) -> pa.Table:
    buf = pa.py_buffer(ipc_bytes)
    reader = pa.BufferReader(buf)
    try:
        stream = ipc.open_stream(reader)
        batches: list[pa.RecordBatch] = []
        decoded_bytes = 0
        for batch in stream:
            decoded_bytes += batch.nbytes
            if decoded_bytes > max_decoded_bytes:
                raise ResourceLimitError(
                    "Decoded Arrow table exceeded memory budget.",
                    {"reason": "memoryBudget"},
                )
            batches.append(batch)
        table = pa.Table.from_batches(batches, schema=stream.schema)
    except ResourceLimitError:
        raise
    except Exception as exc:
        raise ProtocolViolationError(f"Invalid Arrow IPC stream: {exc}") from exc

    if reader.tell() != len(ipc_bytes):
        raise ProtocolViolationError("Trailing bytes after Arrow IPC end-of-stream marker.")
    return table


def validate_attachment_table(descriptor: dict[str, Any], table: pa.Table) -> None:
    """Validate schema, roles, row counts, non-null rowIds and non-null exclusion masks."""
    role = descriptor.get("role")
    expected_rows = descriptor.get("rows")
    if not isinstance(expected_rows, int) or expected_rows < 0:
        raise InvalidInputError("Attachment descriptor has invalid row count.")
    if table.num_rows != expected_rows:
        raise InvalidInputError(
            f"Attachment '{descriptor.get('id')}' declared {expected_rows} rows, got {table.num_rows}."
        )
    if "rowId" not in table.column_names:
        raise InvalidInputError("Attachment missing required 'rowId' column.")
    row_id_field = table.schema.field("rowId")
    if not (pa.types.is_string(row_id_field.type) or pa.types.is_large_string(row_id_field.type)):
        raise InvalidInputError("'rowId' column must be UTF-8 strings.")
    if table.column("rowId").null_count != 0:
        raise InvalidInputError("'rowId' column must not contain nulls.")

    if role == "variables.v1":
        variables = descriptor.get("variables")
        if not isinstance(variables, list) or not 1 <= len(variables) <= 2048:
            raise InvalidInputError("Expected 1–2048 variables.")
        names = ["rowId"]
        ids = set()
        for i, v in enumerate(variables):
            if (not isinstance(v, dict) or not isinstance(v.get("id"),str)
                    or not v["id"] or v["id"] in ids
                    or not isinstance(v.get("title"),str) or not v["title"].strip()
                    or v.get("role") not in ("continuous","categorical","label")):
                raise InvalidInputError("Invalid variable definition or duplicate ID.")
            ids.add(v["id"])
            names.extend([f"v{i}",f"excluded{i}"])
        if table.column_names != names:
            raise InvalidInputError("Variable field order does not match the descriptor.")
        for i, v in enumerate(variables):
            kind = pa.float64() if v["role"] == "continuous" else pa.string()
            mask = table[f"excluded{i}"]
            if table[f"v{i}"].type != kind or mask.type != pa.bool_() or mask.null_count:
                raise InvalidInputError(f"Incorrect type or exclusion mask for variable {i+1}.")

    elif role == "column.v1":
        cols = descriptor.get("columns")
        if not isinstance(cols, list) or len(cols) == 0:
            raise InvalidInputError("column.v1 attachment requires non-empty 'columns'.")
        expected_names = ["rowId"]
        for i in range(len(cols)):
            expected_names.extend([f"v{i}", f"excluded{i}"])
        if table.column_names != expected_names:
            raise InvalidInputError("column.v1 Arrow field names do not match descriptor.")
        for i in range(len(cols)):
            if not pa.types.is_float64(table.schema.field(f"v{i}").type):
                raise InvalidInputError(f"Field v{i} must be Float64.")
            ex_col = table.column(f"excluded{i}")
            if not pa.types.is_boolean(table.schema.field(f"excluded{i}").type) or ex_col.null_count != 0:
                raise InvalidInputError(f"Field excluded{i} must be non-null Boolean.")

    elif role in ("xy.v1", "survival.v1"):
        x_desc = descriptor.get("x")
        series = descriptor.get("series")
        if not isinstance(x_desc, dict) or not isinstance(series, list) or len(series) == 0:
            raise InvalidInputError("xy.v1 attachment requires 'x' and non-empty 'series'.")
        if role == "survival.v1" and (x_desc.get("scale") != "elapsed" or any(s.get("replicates") != 1 for s in series)):
            raise InvalidInputError("Survival requires elapsed time and one status per group.")
        expected_names = ["rowId", "x", "xExcluded"]
        for i, s in enumerate(series):
            reps = s.get("replicates", 1)
            for j in range(reps):
                expected_names.extend([f"y{i}_r{j}", f"y{i}_r{j}_excluded"])
        if table.column_names != expected_names:
            raise InvalidInputError("xy.v1 Arrow field names do not match descriptor.")
        x_type = table.schema.field("x").type
        if role == "survival.v1" and not pa.types.is_float64(x_type):
            raise InvalidInputError("Survival time must be numeric.")
        if not (pa.types.is_float64(x_type) or pa.types.is_date32(x_type)):
            raise InvalidInputError("xy.v1 'x' column must be Float64 or Date32.")
        if not pa.types.is_boolean(table.schema.field("xExcluded").type) or table.column("xExcluded").null_count != 0:
            raise InvalidInputError("xy.v1 'xExcluded' must be non-null Boolean.")
        for i, s in enumerate(series):
            for j in range(s.get("replicates", 1)):
                if not pa.types.is_float64(table.schema.field(f"y{i}_r{j}").type):
                    raise InvalidInputError(f"Field y{i}_r{j} must be Float64.")
                ex_name = f"y{i}_r{j}_excluded"
                if not pa.types.is_boolean(table.schema.field(ex_name).type) or table.column(ex_name).null_count != 0:
                    raise InvalidInputError(f"Field {ex_name} must be non-null Boolean.")

    elif role in ("grouped.v1", "contingency.v1", "partsOfWhole.v1"):
        rf = descriptor.get("rowFactor")
        groups = descriptor.get("groups")
        if not isinstance(rf, dict) or not isinstance(groups, list) or len(groups) == 0:
            raise InvalidInputError("grouped.v1 attachment requires 'rowFactor' and non-empty 'groups'.")
        if role != "grouped.v1" and any(g.get("replicates") != 1 for g in groups):
            raise InvalidInputError("Expected one value per group.")
        if role == "partsOfWhole.v1" and len(groups) != 1:
            raise InvalidInputError("Parts of whole requires one column.")
        expected_names = ["rowId", "rowLabel"]
        for i, g in enumerate(groups):
            reps = g.get("replicates", 1)
            for j in range(reps):
                expected_names.extend([f"g{i}_r{j}", f"g{i}_r{j}_excluded"])
        if table.column_names != expected_names:
            raise InvalidInputError("grouped.v1 Arrow field names do not match descriptor.")
        rl_type = table.schema.field("rowLabel").type
        if not (pa.types.is_string(rl_type) or pa.types.is_large_string(rl_type)):
            raise InvalidInputError("grouped.v1 'rowLabel' must be UTF-8 strings.")
        for i, g in enumerate(groups):
            for j in range(g.get("replicates", 1)):
                if not pa.types.is_float64(table.schema.field(f"g{i}_r{j}").type):
                    raise InvalidInputError(f"Field g{i}_r{j} must be Float64.")
                ex_name = f"g{i}_r{j}_excluded"
                if not pa.types.is_boolean(table.schema.field(ex_name).type) or table.column(ex_name).null_count != 0:
                    raise InvalidInputError(f"Field {ex_name} must be non-null Boolean.")

    elif role == "nested.v1":
        groups = descriptor.get("groups")
        if not isinstance(groups, list) or len(groups) == 0:
            raise InvalidInputError("nested.v1 attachment requires non-empty 'groups'.")
        expected_names = ["rowId"]
        for i, g in enumerate(groups):
            reps = g.get("replicates", 1)
            for j in range(reps):
                expected_names.extend([f"g{i}_s{j}", f"g{i}_s{j}_excluded"])
        if table.column_names != expected_names:
            raise InvalidInputError("nested.v1 Arrow field names do not match descriptor.")
        for i, g in enumerate(groups):
            for j in range(g.get("replicates", 1)):
                if not pa.types.is_float64(table.schema.field(f"g{i}_s{j}").type):
                    raise InvalidInputError(f"Field g{i}_s{j} must be Float64.")
                ex_name = f"g{i}_s{j}_excluded"
                if not pa.types.is_boolean(table.schema.field(ex_name).type) or table.column(ex_name).null_count != 0:
                    raise InvalidInputError(f"Field {ex_name} must be non-null Boolean.")
    else:
        raise InvalidInputError(f"Unsupported attachment role '{role}'.")


def encode_result_table_arrow(
    attachment_id: str,
    tab_id: str,
    table_id: str,
    table_title: str,
    columns: list[dict[str, str]],
    rows: list[list[Any]],
) -> tuple[dict[str, Any], bytes]:
    """Encode a structured result table as a `result_table.v1` Arrow IPC stream."""
    fields: list[pa.Field] = []
    arrays: list[pa.Array] = []
    titles: list[str] = []

    for c_idx, col in enumerate(columns):
        key = col["key"]
        titles.append(col["title"])
        kind = col["type"]
        col_vals = [row[c_idx] for row in rows]
        if kind == "string":
            fields.append(pa.field(key, pa.string(), nullable=True))
            arrays.append(pa.array([None if v is None else str(v) for v in col_vals], type=pa.string()))
        elif kind == "float64":
            fields.append(pa.field(key, pa.float64(), nullable=True))
            arrays.append(pa.array([sanitize_float(v) for v in col_vals], type=pa.float64()))
        elif kind == "int64":
            fields.append(pa.field(key, pa.int64(), nullable=True))
            arrays.append(pa.array([None if v is None else int(v) for v in col_vals], type=pa.int64()))
        elif kind == "boolean":
            fields.append(pa.field(key, pa.bool_(), nullable=True))
            arrays.append(pa.array([None if v is None else bool(v) for v in col_vals], type=pa.bool_()))
        else:
            raise ValueError(f"Unsupported column type {kind}")

    schema = pa.schema(fields)
    batch = pa.RecordBatch.from_arrays(arrays, schema=schema)
    sink = pa.BufferOutputStream()
    with ipc.new_stream(sink, schema) as writer:
        writer.write_batch(batch)
    ipc_bytes = sink.getvalue().to_pybytes()
    descriptor = {
        "id": attachment_id,
        "role": "result_table.v1",
        "rows": len(rows),
        "titles": titles,
        "tableId": table_id,
        "tableTitle": table_title,
        "tabId": tab_id,
    }
    return descriptor, ipc_bytes
