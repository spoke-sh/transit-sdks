//! A behavior binding survives host replacement. A callback borrows the active
//! client exclusively for the lifetime of its private proposal.
use super::*;
use base64::{Engine, engine::general_purpose::STANDARD};
use std::panic::{AssertUnwindSafe, catch_unwind, resume_unwind};

#[derive(Clone, PartialEq)]
pub struct Binding {
    saved: Value,
    connection: Connection,
    pub pid: u64,
    pub principal: u64,
    pub generation: u64,
}
impl Binding {
    pub fn restore(saved: &str) -> Result<Self> {
        text(saved, 65536)?;
        let saved: Value = serde_json::from_str(saved).map_err(|_| invalid())?;
        require_schema("BehaviorAction", &json!({"bind":saved}))?;
        let actor = &saved["actor"];
        let activation = &saved["activation"];
        definition(actor["definition"].as_str().ok_or_else(invalid)?)?;
        let connection = Connection::parse(&actor["connection"])?;
        let pid = w(&actor["pid"], false)?;
        let principal = w(&activation["principal"], true)?;
        let generation = w(&activation["generation"], false)?;
        let matches_workload = match actor["workload_policy"].as_str() {
            Some("fixed") => activation["workload"] == actor["workload"],
            Some("provider_activation") => {
                actor["workload"].is_null() && !activation["workload"].is_null()
            }
            _ => false,
        };
        if w(&activation["realm"], false)? != connection.scope().resource().realm()
            || principal != n(&actor["connection"]["principal"], true)?
            || activation["pid"] != actor["pid"]
            || activation["code"] != actor["code"]
            || !matches_workload
            || !activation["input"].is_null()
        {
            return Err(invalid());
        }
        Ok(Self {
            saved,
            connection,
            pid,
            principal,
            generation,
        })
    }
    pub fn save(&self) -> String {
        self.saved.to_string()
    }
    pub fn connection(&self) -> &Connection {
        &self.connection
    }
    pub fn table_name(&self) -> &str {
        self.saved["actor"]["table_name"]
            .as_str()
            .expect("validated binding")
    }
    fn inbox(&self) -> &Value {
        &self.saved["actor"]["inbox"]
    }
}

pub(super) fn blob(bytes: &[u8]) -> Result<Value> {
    if bytes.len() > 65536 {
        return Err(invalid());
    }
    Ok(json!({"base64":STANDARD.encode(bytes)}))
}
pub(super) fn bytes(value: &Value, limit: usize) -> Result<Vec<u8>> {
    let encoded = result(value, "base64")?.as_str().ok_or_else(malformed)?;
    if encoded.len() > limit.div_ceil(3) * 4 {
        return Err(malformed());
    }
    let data = STANDARD.decode(encoded).map_err(|_| malformed())?;
    if data.len() > limit {
        return Err(malformed());
    }
    Ok(data)
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Step {
    Idle,
    Committed,
    Recovering,
    Blocked,
}
impl Step {
    fn read(value: &Value) -> Result<Self> {
        match result(value, "result")?.as_str() {
            Some("idle") => Ok(Self::Idle),
            Some("committed") => Ok(Self::Committed),
            Some("recovering") => Ok(Self::Recovering),
            Some("blocked") => Ok(Self::Blocked),
            _ => Err(malformed()),
        }
    }
}
#[derive(Clone, Copy)]
pub enum FailurePolicy {
    BlockInput,
    Stop,
}
pub struct Session<'client> {
    client: &'client mut Client,
    binding: Binding,
}
pub enum BehaviorError {
    Definite(Error),
    Uncertain {
        cause: Error,
        binding: Binding,
        claim_turn: Option<u64>,
    },
}
impl std::fmt::Debug for BehaviorError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Definite(e) => f.debug_tuple("Definite").field(e).finish(),
            Self::Uncertain {
                cause, claim_turn, ..
            } => f
                .debug_struct("Uncertain")
                .field("cause", cause)
                .field("claim_turn", claim_turn)
                .finish(),
        }
    }
}
impl std::fmt::Display for BehaviorError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Definite(e) => e.fmt(f),
            Self::Uncertain { cause, .. } => {
                write!(f, "Inspect the original Station binding after {cause}")
            }
        }
    }
}
impl std::error::Error for BehaviorError {}
impl From<Error> for BehaviorError {
    fn from(e: Error) -> Self {
        Self::Definite(e)
    }
}
type Outcome<T> = std::result::Result<T, BehaviorError>;

impl Client {
    pub fn bind_behavior(&mut self, binding: Binding) -> Result<Session<'_>> {
        if binding.connection != self.connection || binding.principal != self.principal {
            return Err(invalid());
        }
        let reply =
            self.station_call(json!({"bind":binding.saved}), StationApi::Behavior, false)?;
        result(&reply, "done")?;
        Ok(Session {
            client: self,
            binding,
        })
    }
}
#[derive(Clone, Debug)]
pub struct Progress {
    pub initialized: bool,
    pub next_turn: u64,
    pub completed: u64,
    pub blocked: bool,
    pub retired: bool,
    pub pending: Option<Value>,
}
impl Session<'_> {
    pub fn binding(&self) -> &Binding {
        &self.binding
    }
    fn invoke(&mut self, action: Value, claim_turn: Option<u64>) -> Outcome<Value> {
        self.client
            .station_call(action, StationApi::Behavior, true)
            .map_err(|cause| {
                if cause.kind == ErrorKind::UnknownOutcome {
                    BehaviorError::Uncertain {
                        cause,
                        binding: self.binding.clone(),
                        claim_turn,
                    }
                } else {
                    BehaviorError::Definite(cause)
                }
            })
    }
    pub fn bootstrap(&mut self) -> Outcome<()> {
        result(&self.invoke(json!({"bootstrap":{}}), None)?, "done")?;
        Ok(())
    }
    pub fn retry_blocked(&mut self) -> Outcome<()> {
        result(&self.invoke(json!({"retry_blocked":{}}), None)?, "done")?;
        Ok(())
    }
    pub fn progress(&mut self) -> Result<Progress> {
        let reply = self
            .client
            .station_call(json!({"inspect":{}}), StationApi::Behavior, false)?;
        let state = result(&reply, "state")?;
        Ok(Progress {
            initialized: boolean(&state["initialized"], "actor-head")?,
            next_turn: w(&state["next_turn"], false)?,
            completed: w(&state["completed"], true)?,
            blocked: boolean(&state["blocked"], "actor-head")?,
            retired: boolean(&state["retired"], "actor-head")?,
            pending: (!state["pending"].is_null()).then(|| state["pending"].clone()),
        })
    }
    pub fn release_input(&mut self, claim_turn: u64) -> Outcome<Position> {
        positive(claim_turn)?;
        let reply = self.invoke(
            json!({"release_input":claim_turn.to_string()}),
            Some(claim_turn),
        )?;
        let decode = || -> Result<Position> {
            let receipt = result(&reply, "released")?;
            let release = &receipt["release"];
            let prior = Position::parse(&release["claim"]["accepted"])?;
            let accepted = Position::parse(&receipt["accepted"])?;
            if &release["claim"]["claim"]["target"] != self.binding.inbox()
                || release["operation"]["scope"] != self.binding.connection.scope().wire()
                || n(&release["operation"]["principal"], true)? != self.binding.principal
                || accepted.partition != prior.partition
                || accepted.next_lsn <= prior.next_lsn
            {
                return Err(malformed());
            }
            Ok(accepted)
        };
        decode().map_err(|cause| BehaviorError::Uncertain {
            cause,
            binding: self.binding.clone(),
            claim_turn: Some(claim_turn),
        })
    }
    pub fn step(
        &mut self,
        policy: FailurePolicy,
        handler: impl FnOnce(&mut Turn<'_>) -> Result<()>,
    ) -> Outcome<Step> {
        let policy = match policy {
            FailurePolicy::Stop => "stop",
            FailurePolicy::BlockInput => "block_input",
        };
        let opened = self.invoke(json!({"open":policy}), None)?;
        if opened.get("result").is_some() {
            return Ok(Step::read(&opened)?);
        }
        let event = result(&opened, "ready")?;
        let scope = &event["scope"];
        let claim_turn = w(&event["claim_turn"], false)?;
        if &event["source"]["target"] != self.binding.inbox()
            || w(&scope["principal"], true)? != self.binding.principal
            || w(&scope["generation"], false)? != self.binding.generation
            || claim_turn > w(&scope["turn"], false)?
        {
            return Err(malformed().into());
        }
        let mut turn = Turn {
            client: self.client,
            scope,
            event,
            body: bytes(&event["input"], 65536)?,
            claim_turn,
            _thread: std::marker::PhantomData,
            document: &self.binding.saved["actor"]["document"],
        };
        match catch_unwind(AssertUnwindSafe(|| handler(&mut turn))) {
            Ok(Ok(())) => Ok(Step::read(
                &self.invoke(json!({"finish":scope}), Some(claim_turn))?,
            )?),
            Ok(Err(error)) => {
                self.invoke(json!({"fail":scope}), Some(claim_turn))?;
                Err(error.into())
            }
            Err(panic) => {
                let _ = self.invoke(json!({"fail":scope}), Some(claim_turn));
                resume_unwind(panic);
            }
        }
    }
}
pub struct Turn<'a> {
    _thread: std::marker::PhantomData<std::rc::Rc<()>>,
    client: &'a mut Client,
    scope: &'a Value,
    event: &'a Value,
    body: Vec<u8>,
    claim_turn: u64,
    document: &'a Value,
}
impl Turn<'_> {
    pub fn body(&self) -> &[u8] {
        &self.body
    }
    pub fn claim_turn(&self) -> u64 {
        self.claim_turn
    }
    pub fn kind(&self) -> &str {
        self.event["kind"]
            .as_str()
            .expect("validated Station event")
    }
    pub fn correlation(&self) -> Result<u64> {
        w(&self.event["correlation"], true)
    }
    pub fn origin_pid(&self) -> Result<Option<u64>> {
        self.event["origin"]
            .get("actor")
            .map(|a| w(&a["pid"], false))
            .transpose()
    }
    fn work(&mut self, work: Value) -> Result<Value> {
        self.client.station_call(
            json!({"apply":{"scope":self.scope,"work":work}}),
            StationApi::Behavior,
            false,
        )
    }
    fn done(&mut self, work: Value) -> Result<()> {
        result(&self.work(work)?, "done")?;
        Ok(())
    }
    pub fn get(&mut self, key: &[u8]) -> Result<Option<Vec<u8>>> {
        let response = self.work(json!({"get":blob(key)?}))?;
        optional(result(&response, "value")?, |v| bytes(v, 65536))
    }
    pub fn put(&mut self, key: &[u8], value: &[u8]) -> Result<()> {
        self.done(json!({"put":{"key":blob(key)?,"value":blob(value)?}}))
    }
    pub fn delete(&mut self, key: &[u8]) -> Result<()> {
        self.done(json!({"delete":blob(key)?}))
    }
    pub fn freeze_request(&mut self, declaration: &capture::Declaration) -> Result<()> {
        self.done(json!({"freeze_request": declaration.wire()}))
    }
    pub fn complete_preparation(
        &mut self,
        original: &capture::Declaration,
    ) -> Result<capture::PreparationFailure> {
        let reply = self.work(json!({"complete_preparation":original.wire()}))?;
        capture::PreparationFailure::read(result(&reply, "not_dispatched")?, original)
    }
    pub fn complete_caller(
        &mut self,
        declaration: &capture::Declaration,
    ) -> Result<capture::Outcome> {
        capture::Outcome::read(&self.work(json!({"complete_caller": declaration.wire()}))?)
    }
    pub fn journal(&mut self, value: &[u8]) -> Result<()> {
        self.done(json!({"journal":blob(value)?}))
    }
    pub fn emit(&mut self, value: &[u8]) -> Result<()> {
        self.done(json!({"emit":blob(value)?}))
    }
    pub fn table(&mut self, sql: &str, parameters: &[Option<(Descriptor, Atom)>]) -> Result<()> {
        text(sql, 65536)?;
        if parameters.len() > 128 {
            return Err(invalid());
        }
        let params = parameters
            .iter()
            .map(|p| {
                p.as_ref()
                    .map(|(t, a)| Ok(json!({"type":t.wire()?,"atom":a.wire()?})))
                    .transpose()
            })
            .collect::<Result<Vec<_>>>()?;
        self.done(json!({"table":{"sql":sql,"parameters":params}}))
    }
    pub fn read_table(
        &mut self,
        key: &[(crate::logical::Field, Cell)],
    ) -> Result<Option<Vec<(crate::logical::Field, Cell)>>> {
        if key.is_empty() || key.len() > 128 {
            return Err(invalid());
        }
        let args = key
            .iter()
            .map(|(f, c)| Ok(json!({"field":f.wire()?,"cell":c.wire()?})))
            .collect::<Result<Vec<_>>>()?;
        let response = self.work(json!({"read_table":args}))?;
        optional(result(&response, "row")?, |row| {
            row.as_array()
                .filter(|v| v.len() <= 128)
                .ok_or_else(malformed)?
                .iter()
                .map(|v| {
                    Ok((
                        crate::logical::Field::parse(&v["field"])?,
                        Cell::parse(&v["cell"])?,
                    ))
                })
                .collect()
        })
    }
    pub fn cast(&mut self, peer: &Binding, body: &[u8]) -> Result<()> {
        self.done(
            json!({"cast":{"inbox":peer.inbox(),"pid":peer.pid.to_string(),"payload":blob(body)?}}),
        )
    }
    pub fn call(
        &mut self,
        peer: &Binding,
        body: &[u8],
        deadline_ms: Option<u64>,
        observer: Option<u64>,
    ) -> Result<u64> {
        let response=self.work(json!({"call":{"message":{"inbox":peer.inbox(),"pid":peer.pid.to_string(),"payload":blob(body)?},
          "deadline_ms":deadline_ms.map(|n|n.to_string()),"observer":observer.map(|n|n.to_string())}}))?;
        w(result(&response, "correlation")?, false)
    }
    pub fn reply(&mut self, peer: &Binding, body: &[u8]) -> Result<()> {
        self.done(json!({"reply":{"inbox":peer.inbox(),"payload":blob(body)?}}))
    }
    pub fn cancel_wait(&mut self, correlation: u64) -> Result<()> {
        self.done(json!({"cancel_wait":positive(correlation)?.to_string()}))
    }
}

impl Turn<'_> {
    pub fn document_head(&mut self, id: [u8; 16]) -> Result<Option<document::Head>> {
        if id == [0; 16] || self.document.is_null() {
            return Err(invalid());
        }
        let response =
            self.work(json!({"document_head":transit_client::internal::hex(&id,16)?}))?;
        optional(result(&response, "document_head")?, |v| {
            document::Head::decode(v, id, self.document)
        })
    }
    pub fn change_document(&mut self, change: &document::MutationProposal) -> Result<()> {
        self.done(json!({"document_change":change.value()}))
    }
    pub fn write_document(&mut self, change: &document::PreparedChange) -> Result<()> {
        self.done(json!({"document_mutation":change.wire}))
    }
    pub fn delete_document(&mut self, head: &document::Head) -> Result<()> {
        self.done(json!({"document_delete":head.live(self.document)?}))
    }
}
