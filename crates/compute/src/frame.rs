//! Graphy wire format v1 framing: 1-byte ASCII tag ('J', 'B', 'E') + 4-byte BE length + payload.
use std::io::{self, Read, Write};

pub const FRAME_JSON: u8 = b'J';
pub const FRAME_BINARY: u8 = b'B';
pub const FRAME_END: u8 = b'E';

pub const MAX_FRAME_LEN: usize = 8 * 1024 * 1024; // 8,388,608 bytes per docs/architecture/worker.md
pub const DEFAULT_CHUNK_LEN: usize = 256 * 1024; // 256 KiB binary attachment chunks
pub const DEFAULT_MEMORY_BUDGET: usize = 128 * 1024 * 1024; // 128 MiB max transfer per job

#[derive(Debug, PartialEq, Eq)]
pub enum Frame {
    Json(Vec<u8>),
    Binary(Vec<u8>),
    End,
}

#[derive(Debug)]
pub enum FrameError {
    Eof,
    Io(io::Error),
    InvalidTag(u8),
    InvalidLength { tag: u8, len: usize },
    Truncated,
    BudgetExceeded { limit: usize },
    UnexpectedFrame(&'static str),
}

impl std::fmt::Display for FrameError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Eof => write!(f, "Worker stream closed."),
            Self::Io(e) => write!(f, "Worker I/O error: {e}"),
            Self::InvalidTag(t) => write!(f, "Unknown frame tag byte 0x{t:02x}."),
            Self::InvalidLength { tag, len } => {
                write!(f, "Invalid frame length {len} for tag 0x{tag:02x}.")
            }
            Self::Truncated => write!(f, "Truncated frame on worker stream."),
            Self::BudgetExceeded { limit } => {
                write!(f, "Worker payload exceeded memory budget ({limit} bytes).")
            }
            Self::UnexpectedFrame(msg) => write!(f, "Protocol framing error: {msg}"),
        }
    }
}

impl std::error::Error for FrameError {}

impl From<io::Error> for FrameError {
    fn from(e: io::Error) -> Self {
        if e.kind() == io::ErrorKind::UnexpectedEof {
            Self::Truncated
        } else {
            Self::Io(e)
        }
    }
}

/// Reads an exact number of bytes, distinguishing a clean EOF at offset 0 from a mid-read truncation.
fn read_header<R: Read>(reader: &mut R) -> Result<[u8; 5], FrameError> {
    let mut header = [0u8; 5];
    let mut offset = 0usize;
    while offset < 5 {
        match reader.read(&mut header[offset..]) {
            Ok(0) => {
                return if offset == 0 {
                    Err(FrameError::Eof)
                } else {
                    Err(FrameError::Truncated)
                };
            }
            Ok(n) => offset += n,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(e) => return Err(FrameError::Io(e)),
        }
    }
    Ok(header)
}

pub fn read_frame<R: Read>(reader: &mut R) -> Result<Frame, FrameError> {
    let header = read_header(reader)?;
    let tag = header[0];
    let len = u32::from_be_bytes([header[1], header[2], header[3], header[4]]) as usize;
    match tag {
        FRAME_JSON => {
            if len == 0 || len > MAX_FRAME_LEN {
                return Err(FrameError::InvalidLength { tag, len });
            }
            let mut buf = vec![0u8; len];
            reader.read_exact(&mut buf)?;
            Ok(Frame::Json(buf))
        }
        FRAME_BINARY => {
            if len == 0 || len > MAX_FRAME_LEN {
                return Err(FrameError::InvalidLength { tag, len });
            }
            let mut buf = vec![0u8; len];
            reader.read_exact(&mut buf)?;
            Ok(Frame::Binary(buf))
        }
        FRAME_END => {
            if len != 0 {
                return Err(FrameError::InvalidLength { tag, len });
            }
            Ok(Frame::End)
        }
        other => Err(FrameError::InvalidTag(other)),
    }
}

pub fn write_frame<W: Write>(writer: &mut W, frame: &Frame) -> Result<(), FrameError> {
    match frame {
        Frame::Json(data) => {
            if data.is_empty() || data.len() > MAX_FRAME_LEN {
                return Err(FrameError::InvalidLength {
                    tag: FRAME_JSON,
                    len: data.len(),
                });
            }
            let mut header = [0u8; 5];
            header[0] = FRAME_JSON;
            header[1..5].copy_from_slice(&(data.len() as u32).to_be_bytes());
            writer.write_all(&header)?;
            writer.write_all(data)?;
        }
        Frame::Binary(data) => {
            if data.is_empty() || data.len() > MAX_FRAME_LEN {
                return Err(FrameError::InvalidLength {
                    tag: FRAME_BINARY,
                    len: data.len(),
                });
            }
            let mut header = [0u8; 5];
            header[0] = FRAME_BINARY;
            header[1..5].copy_from_slice(&(data.len() as u32).to_be_bytes());
            writer.write_all(&header)?;
            writer.write_all(data)?;
        }
        Frame::End => {
            let header = [FRAME_END, 0, 0, 0, 0];
            writer.write_all(&header)?;
        }
    }
    Ok(())
}

/// Writes one complete attachment as one or more `B` frames followed by one `E` frame.
pub fn write_attachment<W: Write>(
    writer: &mut W,
    bytes: &[u8],
    chunk_size: usize,
) -> Result<(), FrameError> {
    if bytes.is_empty() {
        return Err(FrameError::InvalidLength {
            tag: FRAME_BINARY,
            len: 0,
        });
    }
    let step = chunk_size.clamp(1, MAX_FRAME_LEN);
    for chunk in bytes.chunks(step) {
        write_frame(writer, &Frame::Binary(chunk.to_vec()))?;
    }
    write_frame(writer, &Frame::End)?;
    Ok(())
}

/// Reads one attachment sequence (1+ `B` frames terminated by `E`), enforcing `remaining_budget`.
pub fn read_attachment<R: Read>(
    reader: &mut R,
    remaining_budget: &mut usize,
) -> Result<Vec<u8>, FrameError> {
    let mut out = Vec::new();
    let mut saw_binary = false;
    loop {
        match read_frame(reader)? {
            Frame::Binary(chunk) => {
                if chunk.len() > *remaining_budget {
                    return Err(FrameError::BudgetExceeded {
                        limit: *remaining_budget,
                    });
                }
                *remaining_budget -= chunk.len();
                out.extend_from_slice(&chunk);
                saw_binary = true;
            }
            Frame::End => {
                if !saw_binary {
                    return Err(FrameError::UnexpectedFrame(
                        "Attachment ended without any binary B frames.",
                    ));
                }
                return Ok(out);
            }
            Frame::Json(_) => {
                return Err(FrameError::UnexpectedFrame(
                    "Unexpected J frame interleaved inside an attachment sequence.",
                ));
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    /// Reader that yields at most `step` bytes per call to test split headers and payloads.
    struct TrickleReader {
        data: Vec<u8>,
        pos: usize,
        step: usize,
    }
    impl Read for TrickleReader {
        fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
            let avail = self.data.len().saturating_sub(self.pos);
            let n = avail.min(buf.len()).min(self.step);
            buf[..n].copy_from_slice(&self.data[self.pos..self.pos + n]);
            self.pos += n;
            Ok(n)
        }
    }

    #[test]
    fn handles_split_headers_and_chunked_attachments() {
        let mut wire = Vec::new();
        write_frame(&mut wire, &Frame::Json(br#"{"jsonrpc":"2.0"}"#.to_vec())).unwrap();
        let payload: Vec<u8> = (0..1024).map(|i| (i % 251) as u8).collect();
        write_attachment(&mut wire, &payload, 300).unwrap();

        let mut trickle = TrickleReader {
            data: wire,
            pos: 0,
            step: 2,
        };
        assert_eq!(
            read_frame(&mut trickle).unwrap(),
            Frame::Json(br#"{"jsonrpc":"2.0"}"#.to_vec())
        );
        let mut budget = 4096;
        let got = read_attachment(&mut trickle, &mut budget).unwrap();
        assert_eq!(got, payload);
        assert_eq!(budget, 4096 - 1024);
        assert!(matches!(read_frame(&mut trickle), Err(FrameError::Eof)));
    }

    #[test]
    fn rejects_invalid_tags_lengths_and_interleaved_json() {
        let mut bad_tag = Cursor::new(vec![b'X', 0, 0, 0, 1, b'a']);
        assert!(matches!(
            read_frame(&mut bad_tag),
            Err(FrameError::InvalidTag(b'X'))
        ));

        let mut bad_end = Cursor::new(vec![b'E', 0, 0, 0, 1, 0]);
        assert!(matches!(
            read_frame(&mut bad_end),
            Err(FrameError::InvalidLength { tag: b'E', len: 1 })
        ));

        let mut zero_json = Cursor::new(vec![b'J', 0, 0, 0, 0]);
        assert!(matches!(
            read_frame(&mut zero_json),
            Err(FrameError::InvalidLength { tag: b'J', len: 0 })
        ));

        let mut interleaved = Vec::new();
        write_frame(&mut interleaved, &Frame::Binary(vec![1, 2, 3])).unwrap();
        write_frame(&mut interleaved, &Frame::Json(b"{}".to_vec())).unwrap();
        let mut cur = Cursor::new(interleaved);
        let mut budget = 1024;
        assert!(matches!(
            read_attachment(&mut cur, &mut budget),
            Err(FrameError::UnexpectedFrame(_))
        ));
    }
}
