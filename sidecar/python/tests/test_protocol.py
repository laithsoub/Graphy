"""Unit tests for wire format v1 framing, strict JSON, Arrow validation and memory budgets."""

from __future__ import annotations

import io

import pyarrow as pa
import pytest

from graphy_worker.errors import InvalidInputError, ProtocolViolationError, ResourceLimitError
from graphy_worker.protocol import (
    FRAME_END,
    FRAME_JSON,
    decode_arrow_stream,
    dumps_strict_json,
    encode_result_table_arrow,
    loads_strict_json,
    read_attachment,
    read_frame,
    validate_attachment_table,
    write_attachment,
    write_frame,
)


def test_strict_json_forbids_nan_infinity_and_batches():
    with pytest.raises(ValueError):
        dumps_strict_json({"x": float("nan")})
    with pytest.raises(ValueError):
        dumps_strict_json({"x": float("inf")})
    with pytest.raises(ProtocolViolationError):
        loads_strict_json(b'{"x": NaN}')
    with pytest.raises(ProtocolViolationError):
        loads_strict_json(b"[]")


def test_framing_and_attachment_budget():
    buf = io.BytesIO()
    write_frame(buf, FRAME_JSON, b'{"ok":true}')
    write_attachment(buf, b"0123456789abcdef" * 8, chunk_size=17)
    buf.seek(0)

    tag, payload = read_frame(buf)
    assert tag == FRAME_JSON
    assert payload == b'{"ok":true}'

    budget = [1024]
    data = read_attachment(buf, budget)
    assert data == b"0123456789abcdef" * 8
    assert budget[0] == 1024 - 128

    # Over-budget attachment must raise ResourceLimitError (-32014)
    buf2 = io.BytesIO()
    write_attachment(buf2, b"x" * 100, chunk_size=40)
    buf2.seek(0)
    with pytest.raises(ResourceLimitError):
        read_attachment(buf2, [50])

    # Non-zero E frame length must fail
    bad = io.BytesIO(FRAME_END + b"\x00\x00\x00\x01\x00")
    with pytest.raises(ProtocolViolationError):
        read_frame(bad)


def test_arrow_result_table_round_trip_and_trailing_bytes_rejected():
    desc, ipc_bytes = encode_result_table_arrow(
        "att1",
        "curve",
        "fitted_curve",
        "Fitted curve",
        [
            {"key": "x", "title": "X", "type": "float64"},
            {"key": "y", "title": "Y", "type": "float64"},
        ],
        [[1.0, 2.5], [2.0, None]],
    )
    tbl = decode_arrow_stream(ipc_bytes)
    assert tbl.num_rows == 2
    assert desc["role"] == "result_table.v1"

    with pytest.raises(ProtocolViolationError):
        decode_arrow_stream(ipc_bytes + b"\x01")


def test_validate_attachment_rejects_null_row_ids_and_null_masks():
    bad_tbl = pa.table(
        {
            "rowId": pa.array(["r1", None], type=pa.string()),
            "v0": pa.array([1.0, 2.0], type=pa.float64()),
            "excluded0": pa.array([False, False], type=pa.bool_()),
        }
    )
    desc = {"id": "a1", "role": "column.v1", "rows": 2, "columns": ["c0"]}
    with pytest.raises(InvalidInputError):
        validate_attachment_table(desc, bad_tbl)
