//! The system clipboard. The embedded browser asks for permission or refuses, so go around it.
use arboard::{Clipboard, ImageData};
use base64::{engine::general_purpose::STANDARD, Engine};
use serde_json::Value;
use std::sync::Mutex;
use std::time::Duration;

/// Kept open because some systems drop copied data with the program that offered it.
static BOARD: Mutex<Option<Clipboard>> = Mutex::new(None);

fn with<T>(mut job: impl FnMut(&mut Clipboard) -> Result<T, arboard::Error>) -> Result<T, String> {
    let mut board = BOARD.lock().map_err(|_| "The clipboard is unavailable.")?;
    for attempt in 0.. {
        if board.is_none() {
            *board = Clipboard::new().ok();
        }
        let result = match board.as_mut() {
            Some(open) => job(open),
            None => Err(arboard::Error::ClipboardNotSupported),
        };
        match result {
            Ok(value) => return Ok(value),
            // Another program is reading or writing it right now.
            Err(arboard::Error::ClipboardOccupied) if attempt < 20 => {
                std::thread::sleep(Duration::from_millis(50));
            }
            Err(arboard::Error::ClipboardOccupied) => {
                return Err("The clipboard is in use by another program. Try again.".into())
            }
            Err(e) => return Err(format!("The clipboard is unavailable. {e}")),
        }
    }
    unreachable!()
}

fn decode(encoded: &str) -> Result<ImageData<'static>, String> {
    let bytes = STANDARD.decode(encoded).map_err(|_| "This image is damaged.")?;
    let mut decoder = png::Decoder::new(std::io::Cursor::new(bytes));
    decoder.set_transformations(png::Transformations::normalize_to_color8() | png::Transformations::ALPHA);
    let mut reader = decoder.read_info().map_err(|e| e.to_string())?;
    let size = reader.output_buffer_size().ok_or("This image is too large to copy.")?;
    let mut pixels = vec![0; size];
    let info = reader.next_frame(&mut pixels).map_err(|e| e.to_string())?;
    pixels.truncate(info.buffer_size());
    if info.color_type != png::ColorType::Rgba {
        return Err("Only color images can be copied.".into());
    }
    Ok(ImageData {
        width: info.width as usize,
        height: info.height as usize,
        bytes: pixels.into(),
    })
}

pub fn write(input: &Value) -> Result<Value, String> {
    if let Some(encoded) = input["png"].as_str() {
        let image = decode(encoded)?;
        with(|board| board.set_image(image.clone()))?;
    } else {
        let text = input["text"].as_str().ok_or("Nothing to copy.")?;
        with(|board| board.set_text(text))?;
    }
    Ok(Value::Bool(true))
}

pub fn read() -> Result<Value, String> {
    with(|board| match board.get_text() {
        Err(arboard::Error::ContentNotAvailable) => Ok(String::new()),
        other => other,
    })
    .map(Value::String)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn screenshots_decode_to_pixels() {
        let mut data = Vec::new();
        let mut encoder = png::Encoder::new(&mut data, 2, 1);
        encoder.set_color(png::ColorType::Rgb);
        encoder
            .write_header()
            .unwrap()
            .write_image_data(&[255, 0, 0, 0, 255, 0])
            .unwrap();
        let image = decode(&STANDARD.encode(&data)).unwrap();
        assert_eq!((image.width, image.height), (2, 1));
        assert_eq!(&image.bytes[..], [255, 0, 0, 255, 0, 255, 0, 255]);
        assert!(decode("AAAA").is_err());
    }
}
