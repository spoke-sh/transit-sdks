use crate::{Codec, abi, types::encode};
use serde_json::{Value, json};
use std::{path::Path, ptr, slice};
use transit_client::internal::{
    Artifact, MAX_BODY, Worker, credential_seed, native_error, number, settings, string, unhex,
};
use transit_client::{Counter, Error, ErrorKind, Result};

pub(crate) fn counter(value: &Value, zero: bool) -> Result<Counter> {
    Counter::new(number(value, "native-counter", zero)?)
}
pub(crate) fn wide(value: &Value) -> Result<u64> {
    let text = string(value, "native-u64")?;
    text.parse::<u64>()
        .ok()
        .filter(|v| v.to_string() == text)
        .ok_or_else(|| Error::new(ErrorKind::IncompatibleNative, "native-u64"))
}
pub(crate) fn signed(value: &Value) -> Result<i64> {
    let text = string(value, "native-i64")?;
    text.parse::<i64>()
        .ok()
        .filter(|v| v.to_string() == text)
        .ok_or_else(|| Error::new(ErrorKind::IncompatibleNative, "native-i64"))
}
pub(crate) fn field<'a>(value: &'a Value, tag: &str) -> Result<&'a Value> {
    value
        .get(tag)
        .ok_or_else(|| Error::new(ErrorKind::IncompatibleNative, "native-action-result"))
}
pub(crate) fn digest(value: &Value) -> Result<[u8; 32]> {
    let items = value
        .as_array()
        .filter(|items| items.len() == 32)
        .ok_or_else(|| Error::new(ErrorKind::IncompatibleNative, "native-digest"))?;
    let mut bytes = [0; 32];
    for (byte, value) in bytes.iter_mut().zip(items) {
        *byte = value
            .as_u64()
            .and_then(|v| u8::try_from(v).ok())
            .ok_or_else(|| Error::new(ErrorKind::IncompatibleNative, "native-digest"))?;
    }
    Ok(bytes)
}
struct Buffer<'a> {
    pointer: *mut abi::station_buffer,
    api: &'a abi::Api,
}
impl Drop for Buffer<'_> {
    fn drop(&mut self) {
        unsafe {
            (self.api.station_buffer_destroy)(self.pointer);
        }
    }
}
impl Buffer<'_> {
    fn bytes(&self) -> Result<Vec<u8>> {
        self.bounded_bytes(MAX_BODY)
    }
    fn bounded_bytes(&self, bound: usize) -> Result<Vec<u8>> {
        if self.pointer.is_null() {
            return Ok(Vec::new());
        }
        let size = unsafe { (self.api.station_buffer_size)(self.pointer) };
        if size > bound {
            return Err(Error::new(
                ErrorKind::IncompatibleNative,
                "native-buffer-bound",
            ));
        }
        if size == 0 {
            return Ok(Vec::new());
        }
        let data = unsafe { (self.api.station_buffer_data)(self.pointer) };
        if data.is_null() {
            return Err(Error::new(ErrorKind::IncompatibleNative, "native-buffer"));
        }
        Ok(unsafe { slice::from_raw_parts(data, size) }.to_vec())
    }
    fn result(&self, status: u32, phase: &'static str, mutation: bool) -> Result<Value> {
        self.bounded_result(status, phase, mutation, MAX_BODY)
    }
    fn bounded_result(
        &self,
        status: u32,
        phase: &'static str,
        mutation: bool,
        bound: usize,
    ) -> Result<Value> {
        let invalid = || {
            Error::new(
                if mutation {
                    ErrorKind::UnknownOutcome
                } else {
                    ErrorKind::ReadFailed
                },
                phase,
            )
        };
        let bytes = self.bounded_bytes(bound).map_err(|_| invalid())?;
        let value = if bytes.is_empty() {
            Value::Null
        } else {
            serde_json::from_slice(&bytes).map_err(|_| {
                if status == 0 {
                    return invalid();
                }
                let mut error = native_error(status, None, phase);
                error.diagnostic_invalid = true;
                error
            })?
        };
        if status != 0 {
            return Err(native_error(status, Some(&value), phase).with_diagnostic(
                &value,
                |bytes| unsafe {
                    (self.api.station_diagnostic_validate)(bytes.as_ptr(), bytes.len()) == 1
                },
            ));
        }
        Ok(value)
    }
}
struct Local {
    api: abi::Api,
    _artifact: Artifact,
}
impl Local {
    fn open(directory: Option<&Path>) -> Result<Self> {
        if transit_native_station::VERSION != "0.0.1" {
            return Err(Error::new(ErrorKind::IncompatibleNative, "native-version"));
        }
        let artifact = Artifact::open(
            transit_native_station::LIBRARY,
            "libtransit_station.so",
            directory,
        )?;
        let api = unsafe { abi::Api::load(artifact.load()?) }
            .map_err(|_| Error::new(ErrorKind::IncompatibleNative, "station-symbols"))?;
        if unsafe {
            (api.station_abi_definition_matches)(
                abi::ABI_DEFINITION.as_ptr(),
                abi::ABI_DEFINITION.len(),
            )
        } != 1
            || unsafe { (api.station_abi_version)() } != abi::ABI_VERSION
        {
            return Err(Error::new(ErrorKind::IncompatibleNative, "station-version"));
        }
        Ok(Self {
            api,
            _artifact: artifact,
        })
    }
}
pub fn encode_cast<T: 'static>(
    value: &T,
    codec: &dyn Codec<T>,
    native_directory: Option<&Path>,
) -> Result<Box<[u8]>> {
    let directory = native_directory.map(Path::to_owned);
    let mut worker = Worker::open(abi::MINIMUM_STACK_BYTES, move || {
        Local::open(directory.as_deref())
    })?;
    let bound = abi::FRAME_PAYLOAD_BYTES;
    let bytes = encode(codec, value, bound)?;
    let output = worker.call(move |local| {
        let mut buffer = Buffer {
            api: &local.api,
            pointer: ptr::null_mut(),
        };
        let status = unsafe {
            (local.api.station_frame_encode)(1, 0, bytes.as_ptr(), bytes.len(), &mut buffer.pointer)
        };
        if status != 0 {
            return Err(native_error(status, None, "encode-cast"));
        }
        let value: Value = serde_json::from_slice(&buffer.bytes()?)
            .map_err(|_| Error::new(ErrorKind::IncompatibleNative, "encode-cast"))?;
        Ok(unhex(
            string(&value, "encoded-frame")?,
            abi::FRAME_PAYLOAD_BYTES + 13,
        )?
        .into_boxed_slice())
    })?;
    worker.close()?;
    Ok(output)
}

pub(crate) fn http_codec(
    action: Value,
    native_directory: Option<&Path>,
    _release: bool,
) -> Result<Value> {
    let bytes = serde_json::to_vec(&action)
        .map_err(|_| Error::new(ErrorKind::InvalidArgument, "http-codec"))?;
    if bytes.len() > MAX_BODY {
        return Err(Error::new(ErrorKind::InvalidArgument, "http-codec-bound"));
    }
    let directory = native_directory.map(Path::to_owned);
    let mut worker = Worker::open(abi::MINIMUM_STACK_BYTES, move || {
        Local::open(directory.as_deref())
    })?;
    let result = worker.call(move |local| {
        let mut buffer = Buffer {
            api: &local.api,
            pointer: ptr::null_mut(),
        };
        let status = unsafe {
            (local.api.station_http_codec)(bytes.as_ptr(), bytes.len(), &mut buffer.pointer)
        };
        buffer.result(status, "http-codec", false)
    });
    worker.close()?;
    result
}

pub(crate) fn grpc_codec(
    action: Value,
    native_directory: Option<&Path>,
    _release: bool,
) -> Result<Value> {
    let bytes = serde_json::to_vec(&action)
        .map_err(|_| Error::new(ErrorKind::InvalidArgument, "grpc-codec"))?;
    if bytes.len() > MAX_BODY {
        return Err(Error::new(ErrorKind::InvalidArgument, "grpc-codec-bound"));
    }
    let directory = native_directory.map(Path::to_owned);
    let mut worker = Worker::open(abi::MINIMUM_STACK_BYTES, move || {
        Local::open(directory.as_deref())
    })?;
    let result = worker.call(move |local| {
        let mut buffer = Buffer {
            api: &local.api,
            pointer: ptr::null_mut(),
        };
        let status = unsafe {
            (local.api.station_grpc_codec)(bytes.as_ptr(), bytes.len(), &mut buffer.pointer)
        };
        buffer.result(status, "grpc-codec", false)
    });
    worker.close()?;
    result
}

fn document_codec_local(local: &Local, action: Value) -> Result<Value> {
    let bytes = serde_json::to_vec(&action)
        .map_err(|_| Error::new(ErrorKind::InvalidArgument, "document-codec"))?;
    if bytes.len() > 32768 {
        return Err(Error::new(
            ErrorKind::InvalidArgument,
            "document-codec-bound",
        ));
    }
    let mut buffer = Buffer {
        api: &local.api,
        pointer: ptr::null_mut(),
    };
    let status = unsafe {
        (local.api.station_document_codec)(bytes.as_ptr(), bytes.len(), &mut buffer.pointer)
    };
    buffer.result(status, "document-codec", false)
}
pub(crate) fn document_codec(action: Value, native_directory: Option<&Path>) -> Result<Value> {
    let directory = native_directory.map(Path::to_owned);
    let mut worker = Worker::open(abi::MINIMUM_STACK_BYTES, move || {
        Local::open(directory.as_deref())
    })?;
    let result = worker.call(move |local| document_codec_local(local, action));
    worker.close()?;
    result
}

pub(crate) fn unified_codec(action: Value, native_directory: Option<&Path>) -> Result<Value> {
    let directory = native_directory.map(Path::to_owned);
    let mut worker = Worker::open(abi::MINIMUM_STACK_BYTES, move || {
        Local::open(directory.as_deref())
    })?;
    let result = worker.call(move |local| {
        let bytes = serde_json::to_vec(&action)
            .map_err(|_| Error::new(ErrorKind::InvalidArgument, "query-codec"))?;
        if bytes.len() > MAX_BODY {
            return Err(Error::new(ErrorKind::InvalidArgument, "query-codec-bound"));
        }
        let mut buffer = Buffer {
            api: &local.api,
            pointer: ptr::null_mut(),
        };
        let status = unsafe {
            (local.api.station_unified_query_codec)(
                bytes.as_ptr(),
                bytes.len(),
                &mut buffer.pointer,
            )
        };
        buffer.result(status, "query-codec", false)
    });
    worker.close()?;
    result
}

pub(crate) struct QueryNative {
    local: Local,
    pointer: *mut abi::station_query_client,
}
impl QueryNative {
    pub fn open(
        config: &transit_client::ClientConfig,
        credential: &transit_client::Credential,
        connection: &crate::unified::Connection,
        tables: Option<&crate::unified::Tables>,
    ) -> Result<Self> {
        let (_, timeout, _) = settings(config);
        let document = json!({"connection":connection.wire(credential.principal()),"timeout_ms":timeout,"tables":tables.map(|v| v.wire(credential.principal(), connection)).transpose()?});
        let mut out = Self::configured(config, credential, document)?;
        let caps = out.call(json!({"capabilities":{}}))?;
        let caps = field(&caps, "capabilities")?;
        if caps["version"] != 1
            || ["kv", "table", "document"]
                .iter()
                .any(|name| caps[name] != true)
        {
            return Err(Error::new(
                ErrorKind::UnsupportedCapability,
                "query-capabilities",
            ));
        }
        Ok(out)
    }

    pub fn configured(
        config: &transit_client::ClientConfig,
        credential: &transit_client::Credential,
        document: Value,
    ) -> Result<Self> {
        let (url, _, directory) = settings(config);
        let local = Local::open(directory)?;
        let key = credential_seed(credential)?;
        let bytes = serde_json::to_vec(&document)
            .map_err(|_| Error::new(ErrorKind::InvalidArgument, "query-config"))?;
        let mut pointer = ptr::null_mut();
        let status = unsafe {
            (local.api.station_unified_query_create)(
                abi::ABI_VERSION,
                url.as_ptr(),
                url.len(),
                key.pointer(),
                bytes.as_ptr(),
                bytes.len(),
                &mut pointer,
            )
        };
        if status != 0 {
            return Err(native_error(status, None, "open-query"));
        }
        if pointer.is_null() {
            return Err(Error::new(ErrorKind::IncompatibleNative, "open-query"));
        }
        Ok(Self { local, pointer })
    }
    pub fn call(&mut self, action: Value) -> Result<Value> {
        let mutation = action.get("submit").is_some();
        self.call_bound(action, mutation)
    }
    pub fn call_bound(&mut self, action: Value, mutation: bool) -> Result<Value> {
        let bytes = serde_json::to_vec(&action)
            .map_err(|_| Error::new(ErrorKind::InvalidArgument, "query-action"))?;
        if bytes.len() > MAX_BODY {
            return Err(Error::new(ErrorKind::InvalidArgument, "query-action-bound"));
        }
        let mut buffer = Buffer {
            api: &self.local.api,
            pointer: ptr::null_mut(),
        };
        let status = unsafe {
            (self.local.api.station_unified_query_call)(
                self.pointer,
                bytes.as_ptr(),
                bytes.len(),
                &mut buffer.pointer,
            )
        };
        buffer.result(status, "query-action", mutation)
    }
}
impl Drop for QueryNative {
    fn drop(&mut self) {
        unsafe { (self.local.api.station_unified_query_destroy)(self.pointer) };
    }
}

#[derive(Clone, Copy)]
pub(crate) enum StationApi {
    Behavior,
    Capture,
    Replay,
}
pub(crate) struct CatalogNative {
    local: Local,
    pointer: *mut abi::station_catalog_client,
}
impl CatalogNative {
    pub fn open(
        config: &transit_client::ClientConfig,
        credential: &transit_client::Credential,
        connection: &crate::catalog::Connection,
        service_url: Option<&str>,
    ) -> Result<Self> {
        let (url, timeout, directory) = settings(config);
        let local = Local::open(directory)?;
        let key = credential_seed(credential)?;
        let bytes = serde_json::to_vec(
            &json!({"definition":abi::ABI_DEFINITION,"connection":connection.wire(credential.principal()),"timeout_ms":timeout,"service_url":service_url}),
        )
        .map_err(|_| Error::new(ErrorKind::InvalidArgument, "catalog-config"))?;
        let mut pointer = ptr::null_mut();
        let status = unsafe {
            (local.api.station_catalog_create)(
                abi::ABI_VERSION,
                url.as_ptr(),
                url.len(),
                key.pointer(),
                bytes.as_ptr(),
                bytes.len(),
                &mut pointer,
            )
        };
        if status != 0 {
            return Err(native_error(status, None, "open-catalog"));
        }
        if pointer.is_null() {
            return Err(Error::new(ErrorKind::IncompatibleNative, "open-catalog"));
        }
        let mut out = Self { local, pointer };
        let caps = out.call(json!({"catalog":{"capabilities":{}}}))?;
        let caps = field(field(&caps, "catalog")?, "capabilities")?;
        if !crate::catalog::Capabilities::parse(caps)?.supported() {
            return Err(Error::new(
                ErrorKind::UnsupportedCapability,
                "catalog-capabilities",
            ));
        }
        Ok(out)
    }
    pub fn call(&mut self, action: Value) -> Result<Value> {
        let mutation = action.get("stage").is_some()
            || action.get("admit").is_some()
            || action
                .get("operation")
                .is_some_and(|v| v["command"] != "inspect")
            || action
                .get("retention")
                .is_some_and(|v| v.get("acquire").is_some() || v.get("release").is_some());
        let bytes = serde_json::to_vec(&action)
            .map_err(|_| Error::new(ErrorKind::InvalidArgument, "catalog-action"))?;
        if bytes.len() > abi::CATALOG_ACTION_BYTES {
            return Err(Error::new(
                ErrorKind::InvalidArgument,
                "catalog-action-bound",
            ));
        }
        let mut buffer = Buffer {
            api: &self.local.api,
            pointer: ptr::null_mut(),
        };
        let status = unsafe {
            (self.local.api.station_catalog_call)(
                self.pointer,
                bytes.as_ptr(),
                bytes.len(),
                &mut buffer.pointer,
            )
        };
        let value =
            buffer.bounded_result(status, "catalog-action", mutation, abi::CATALOG_LINE_BYTES)?;
        self.diagnostics(&value).map_err(|_| {
            Error::new(
                if mutation {
                    ErrorKind::UnknownOutcome
                } else {
                    ErrorKind::IncompatibleNative
                },
                "catalog-diagnostic",
            )
        })?;
        Ok(value)
    }
    pub fn station_call(
        &mut self,
        action: Value,
        api: StationApi,
        mutation: bool,
    ) -> Result<Value> {
        let (phase, call) = match api {
            StationApi::Behavior => ("station-behavior", self.local.api.station_behavior_call),
            StationApi::Capture => ("exchange-capture", self.local.api.station_capture_call),
            StationApi::Replay => ("exchange-replay", self.local.api.station_replay_call),
        };
        let bytes = serde_json::to_vec(&action)
            .map_err(|_| Error::new(ErrorKind::InvalidArgument, phase))?;
        if bytes.len() > 512 * 1024 {
            return Err(Error::new(ErrorKind::InvalidArgument, phase));
        }
        let mut buffer = Buffer {
            api: &self.local.api,
            pointer: ptr::null_mut(),
        };
        let status = unsafe {
            call(
                self.pointer,
                bytes.as_ptr(),
                bytes.len(),
                &mut buffer.pointer,
            )
        };
        buffer.bounded_result(status, phase, mutation, abi::CATALOG_LINE_BYTES)
    }
    fn diagnostics(&self, value: &Value) -> Result<()> {
        if let Some(object) = value.as_object() {
            for (key, child) in object {
                if key == "diagnostic" {
                    let bytes = serde_json::to_vec(child).map_err(|_| {
                        Error::new(ErrorKind::IncompatibleNative, "catalog-diagnostic")
                    })?;
                    if !child.is_object()
                        || bytes.len() > 32768
                        || unsafe {
                            (self.local.api.station_diagnostic_validate)(
                                bytes.as_ptr(),
                                bytes.len(),
                            )
                        } != 1
                    {
                        return Err(Error::new(
                            ErrorKind::IncompatibleNative,
                            "catalog-diagnostic",
                        ));
                    }
                } else if child.is_object() {
                    self.diagnostics(child)?;
                }
            }
        }
        Ok(())
    }
}
impl Drop for CatalogNative {
    fn drop(&mut self) {
        unsafe { (self.local.api.station_catalog_destroy)(self.pointer) };
    }
}
