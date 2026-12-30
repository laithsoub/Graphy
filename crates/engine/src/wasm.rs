//! Single worker, single caller. JS copies request and reply bytes through an owned buffer.
use super::*;
use std::cell::RefCell;
thread_local! {
 static APP:RefCell<Session>=RefCell::new(Session::default());
 static BUFFER:RefCell<Vec<u8>>=const{RefCell::new(Vec::new())};
}
#[no_mangle]
pub extern "C" fn reserve(len: usize) -> *mut u8 {
    BUFFER.with(|b| {
        let mut b = b.borrow_mut();
        b.resize(len, 0);
        b.as_mut_ptr()
    })
}
#[no_mangle]
pub extern "C" fn run() -> usize {
    BUFFER.with(|b| {
        let mut bytes = b.borrow_mut();
        let res = serde_json::from_slice(&bytes)
            .map_err(|e| e.to_string())
            .and_then(|input| APP.with(|s| s.borrow_mut().dispatch(input)));
        *bytes = serde_json::to_vec(&res).unwrap();
        bytes.len()
    })
}
#[no_mangle]
pub extern "C" fn output() -> *const u8 {
    BUFFER.with(|b| b.borrow().as_ptr())
}
