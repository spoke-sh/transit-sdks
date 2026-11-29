//! Prepare the original HTTP or gRPC request and settle its caller in an actor transaction.
use super::replay::{Coverage, Protocol, Reference};
use super::*;
use base64::{Engine, engine::general_purpose::STANDARD};
use transit_client::internal::hex;

#[derive(Clone)]
pub struct Declaration {
    value: Value,
    protocol: Protocol,
    max_members: u32,
}
impl Declaration {
    pub fn restore(saved: &str) -> Result<Self> {
        text(saved, 16384)?;
        let value: Value = serde_json::from_str(saved).map_err(|_| invalid())?;
        require_schema("CaptureAction", &json!({"create":value}))?;
        definition(value["definition"].as_str().ok_or_else(invalid)?)?;
        for key in ["namespace", "id", "pid", "deadline_ms"] {
            w(&value[key], false)?;
        }
        w(&value["writer"], true)?;
        digest(&value["endpoint"])?;
        digest(&value["policy"])?;
        let limits = &value["limits"];
        w(&limits["capture_bytes"], false)?;
        n(&limits["segment_bytes"], false)?;
        let max_members = u32::try_from(n(&limits["segments"], false)?).map_err(|_| invalid())?;
        let protocol = match value["protocol"].as_u64() {
            Some(1) => Protocol::Http,
            Some(2) => Protocol::Grpc,
            _ => return Err(invalid()),
        };
        Ok(Self {
            value,
            protocol,
            max_members,
        })
    }
    pub(super) fn wire(&self) -> &Value {
        &self.value
    }
    pub fn save(&self) -> String {
        self.value.to_string()
    }
    pub fn protocol(&self) -> Protocol {
        self.protocol
    }
    pub fn max_members(&self) -> u32 {
        self.max_members
    }
    pub fn replay(&self, chain: &[u8; 32]) -> Result<Reference> {
        Reference::restore(&json!({"capture":self.value,"chain":hex(chain,32)?}).to_string())
    }
}

#[derive(Clone)]
pub struct Request {
    declaration: Declaration,
    request: Value,
    trust: Option<String>,
}
impl Request {
    pub fn new(
        declaration: Declaration,
        saved_route: &str,
        trust: Option<&[u8; 32]>,
        metadata: &[u8],
        data: &[u8],
    ) -> Result<Self> {
        text(saved_route, 65536)?;
        let route: Value = serde_json::from_str(saved_route).map_err(|_| invalid())?;
        if !route["endpoint"].is_object()
            || !route["endpoint"]["ca_file"].is_null()
            || metadata.is_empty()
            || metadata.len() > 8192
        {
            return Err(invalid());
        }
        let (tag, field, maximum) = match declaration.protocol {
            Protocol::Http => ("http", "body", 65536),
            Protocol::Grpc => ("grpc", "batch", 65544),
        };
        if data.len() > maximum {
            return Err(invalid());
        }
        let trust = trust.map(|digest| hex(digest, 32)).transpose()?;
        let request = json!({tag:{"route":route,"metadata":behavior::blob(metadata)?,field:{"base64":STANDARD.encode(data)}}});
        let value = Self {
            declaration,
            request,
            trust,
        };
        require_schema("CaptureAction", &value.action(0)?)?;
        Ok(value)
    }
    fn action(&self, ordinal: u32) -> Result<Value> {
        if ordinal >= self.declaration.max_members {
            return Err(invalid());
        }
        Ok(
            json!({"prepare":{"capture":self.declaration.wire(),"ordinal":ordinal,"trust_digest":self.trust,"request":self.request}}),
        )
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Reason {
    Retry,
    Redirect,
    Reconcile,
    Cancel,
}
impl Reason {
    fn name(self) -> &'static str {
        match self {
            Self::Retry => "retry",
            Self::Redirect => "redirect",
            Self::Reconcile => "reconcile",
            Self::Cancel => "cancel",
        }
    }
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Lineage {
    pub root: u64,
    pub parent: u64,
    pub child: u64,
    pub ordinal: u32,
    pub reason: Reason,
    pub policy: u64,
    pub policy_revision: u64,
    pub root_digest: [u8; 32],
    pub parent_digest: [u8; 32],
    pub child_digest: [u8; 32],
    pub request_digest: [u8; 32],
    pub root_input: String,
}
#[derive(Debug, PartialEq, Eq)]
pub struct Receipt {
    pub declaration: [u8; 32],
    pub ordinal: u32,
    pub last: bool,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Disposition {
    Observed,
    ClosedUnknown,
    NotDispatched,
    Cancelled,
    Abandoned,
}
pub struct Terminal {
    pub ordinal: u32,
    pub kind: u32,
    pub code: u32,
}
pub struct Failure {
    pub reason: String,
    pub prefix: Coverage,
}
pub struct Outcome {
    pub declaration: [u8; 32],
    pub effect: Option<u64>,
    pub attempt: Option<u64>,
    pub disposition: Disposition,
    pub coverage: Coverage,
    pub terminal: Option<Terminal>,
    pub failure: Option<Failure>,
}
impl Outcome {
    pub(super) fn read(response: &Value) -> Result<Self> {
        let item = result(response, "outcome")?;
        let coverage = Coverage::read(&item["coverage"])?;
        let read_u32 = |v: &Value| u32::try_from(n(v, true)?).map_err(|_| malformed());
        let terminal = optional(&item["terminal"], |v| {
            let ordinal = read_u32(&v["ordinal"])?;
            if ordinal.checked_add(1) != Some(coverage.members) {
                return Err(malformed());
            }
            Ok(Terminal {
                ordinal,
                kind: read_u32(&v["kind"])?,
                code: read_u32(&v["code"])?,
            })
        })?;
        let effect = optional(&item["effect"], |v| w(v, false))?;
        let attempt = optional(&item["attempt"], |v| w(v, false))?;
        let disposition = match item["disposition"].as_str() {
            Some("observed") if terminal.is_some() && effect.is_some() && attempt.is_some() => {
                Disposition::Observed
            }
            Some("closed_unknown") => Disposition::ClosedUnknown,
            Some("not_dispatched") => Disposition::NotDispatched,
            Some("cancelled") => Disposition::Cancelled,
            Some("abandoned") => Disposition::Abandoned,
            _ => return Err(malformed()),
        };
        let failure = optional(&item["failure"], |v| {
            Ok(Failure {
                reason: text(v["cause"]["reason"].as_str().ok_or_else(malformed)?, 128)?
                    .to_string(),
                prefix: Coverage::read(&v["prefix"])?,
            })
        })?;
        Ok(Self {
            declaration: digest(&item["capture"])?,
            effect,
            attempt,
            disposition,
            coverage,
            terminal,
            failure,
        })
    }
}

#[derive(Clone, PartialEq, Eq)]
pub struct PreparationFailure {
    pub declaration: [u8; 32],
    pub proposal: [u8; 32],
    pub input: String,
    pub diagnostic: Value,
}
impl PreparationFailure {
    pub(super) fn read(value: &Value, original: &Declaration) -> Result<Self> {
        let diagnostic = &value["diagnostic"];
        let saved = original.wire();
        if diagnostic["code"] != "exchange.preparation_failed"
            || diagnostic["stage"] != "prepare"
            || diagnostic["outcome"] != "not_applicable"
            || diagnostic["evidence"] != "domain_status"
            || diagnostic["identity"]["domain"] != "exchange"
            || diagnostic["identity"]["id"] != saved["id"]
            || value["input"] != saved["input"]
        {
            return Err(malformed());
        }
        Ok(Self {
            declaration: digest(&value["declaration"])?,
            proposal: digest(&value["proposal"])?,
            input: value["input"].to_string(),
            diagnostic: diagnostic.clone(),
        })
    }
}
pub enum CaptureError {
    PreparationRefused(PreparationFailure),
    Definite(Error),
    Uncertain { cause: Error, saved_action: String },
}
impl std::fmt::Debug for CaptureError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::PreparationRefused(_) => f.write_str("PreparationRefused"),
            Self::Definite(e) => f.debug_tuple("Definite").field(e).finish(),
            Self::Uncertain { cause, .. } => f.debug_tuple("Uncertain").field(cause).finish(),
        }
    }
}
impl std::fmt::Display for CaptureError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::PreparationRefused(_) => f.write_str("Exchange preparation was refused"),
            Self::Definite(e) => e.fmt(f),
            Self::Uncertain { cause, .. } => {
                write!(f, "Inspect the original Exchange action after {cause}")
            }
        }
    }
}
impl std::error::Error for CaptureError {}
impl From<Error> for CaptureError {
    fn from(e: Error) -> Self {
        Self::Definite(e)
    }
}
type Change<T> = std::result::Result<T, CaptureError>;
impl Client {
    fn capture_change<T>(
        &mut self,
        action: Value,
        decode: impl FnOnce(&Value) -> Result<T>,
    ) -> Change<T> {
        let saved_action = action.to_string();
        match self.station_call(action, StationApi::Capture, true) {
            Ok(value) => decode(&value).map_err(|cause| CaptureError::Uncertain {
                cause,
                saved_action,
            }),
            Err(cause) if cause.kind == ErrorKind::UnknownOutcome => Err(CaptureError::Uncertain {
                cause,
                saved_action,
            }),
            Err(cause) => Err(CaptureError::Definite(cause)),
        }
    }
    fn capture_control(&mut self, op: &str, original: &Declaration) -> Change<()> {
        self.capture_change(json!({op:original.wire()}), |value| {
            if value != &json!({"done":{}}) {
                return Err(malformed());
            }
            Ok(())
        })
    }
    pub fn create_capture(&mut self, original: &Declaration) -> Change<()> {
        self.capture_control("create", original)
    }
    pub fn configure_capture_attempts(&mut self, original: &Declaration, limit: u32) -> Change<()> {
        if limit == 0 {
            return Err(invalid().into());
        }
        self.capture_change(
            json!({"attempts":{"capture":original.wire(),"limit":limit}}),
            |value| {
                if value != &json!({"done":{}}) {
                    return Err(malformed());
                }
                Ok(())
            },
        )
    }
    pub fn followup_capture(
        &mut self,
        parent: &Request,
        reason: Reason,
        child: &Request,
    ) -> Change<Lineage> {
        let parent_route = match (&parent.declaration.protocol, &child.declaration.protocol) {
            (Protocol::Http, Protocol::Http) => parent.request["http"]["route"].clone(),
            (Protocol::Grpc, Protocol::Grpc) if reason == Reason::Retry => Value::Null,
            _ => return Err(invalid().into()),
        };
        let first = child.action(0)?;
        let action = json!({"followup":{"parent":parent.declaration.wire(),"reason":reason.name(),"parent_http_route":parent_route,"first":first["prepare"]}});
        self.capture_change(action, |value| {
            require_schema("CaptureResult", value)?;
            let link = result(value, "lineage")?;
            let decision = &link["decision"];
            let ordinal = u32::try_from(n(&link["ordinal"], false)?).map_err(|_| malformed())?;
            if ordinal < 2
                || link["parent"] != parent.declaration.value["id"]
                || link["child"] != child.declaration.value["id"]
                || decision["reason"] != reason.name()
            {
                return Err(malformed());
            }
            Ok(Lineage {
                root: w(&link["root"], false)?,
                parent: w(&link["parent"], false)?,
                child: w(&link["child"], false)?,
                ordinal,
                reason,
                policy: w(&decision["policy"], false)?,
                policy_revision: w(&decision["revision"], false)?,
                root_digest: digest(&link["root_digest"])?,
                parent_digest: digest(&link["parent_digest"])?,
                child_digest: digest(&link["child_digest"])?,
                request_digest: digest(&decision["context"])?,
                root_input: link["root_input"].to_string(),
            })
        })
    }
    pub fn abandon_capture(&mut self, original: &Declaration) -> Change<()> {
        self.capture_control("abandon", original)
    }
    pub fn retire_capture(&mut self, original: &Declaration) -> Change<()> {
        self.capture_control("retire", original)
    }
    pub fn preparation_failure(
        &mut self,
        original: &Declaration,
    ) -> Result<Option<PreparationFailure>> {
        let response = self.station_call(
            json!({"preparation_failure":original.wire()}),
            StationApi::Capture,
            false,
        )?;
        let value = result(&response, "preparation_failure")?;
        if value.is_null() {
            Ok(None)
        } else {
            Ok(Some(PreparationFailure::read(value, original)?))
        }
    }
    pub fn prepare_capture_member(&mut self, request: &Request, ordinal: u32) -> Change<Receipt> {
        self.capture_change(request.action(ordinal)?, |value| {
            if let Some(failure) = value.get("preparation_failure") {
                return Ok(Err(CaptureError::PreparationRefused(
                    PreparationFailure::read(failure, &request.declaration)?,
                )));
            }
            let receipt = result(value, "prepared")?;
            if n(&receipt["ordinal"], true)? != u64::from(ordinal) {
                return Err(malformed());
            }
            Ok(Ok(Receipt {
                declaration: digest(&receipt["declaration"])?,
                ordinal,
                last: receipt["last"].as_bool().ok_or_else(malformed)?,
            }))
        })?
    }
}
