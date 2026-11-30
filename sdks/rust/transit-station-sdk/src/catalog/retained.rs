//! Independent signed requester for retained query pages and cancellation.
use super::{
    Connection, Content, Interpretation, Position, Scope, definition, digest, invalid, malformed,
    n, object, parse_saved, positive, result, text, variant, w,
};
use crate::{abi, bridge::QueryNative, logical::Atom};
use base64::{Engine, engine::general_purpose::STANDARD};
use serde_json::{Value, json};
use transit_client::internal::{Worker, hex, settings};
use transit_client::{ClientConfig, Credential, Result};

#[derive(Clone, Copy, Debug)]
pub enum SourceKind {
    Table,
    Kv,
    Document,
}
impl SourceKind {
    pub fn tag(self) -> &'static str {
        match self {
            Self::Table => "table",
            Self::Kv => "kv",
            Self::Document => "document",
        }
    }
}

pub struct Reference {
    slot: Value,
    authority: [u64; 3],
    kind: SourceKind,
}
impl Reference {
    pub fn saved_slot(&self) -> String {
        self.slot.to_string()
    }
    pub fn kind(&self) -> SourceKind {
        self.kind
    }
    pub fn authority(&self) -> [u64; 3] {
        self.authority
    }
    fn source(&self) -> Value {
        let [database, schema, table] = self.authority.map(|v| v.to_string());
        json!({"authority":{"database":database,"schema":schema,"table":table},"kind":self.kind.tag()})
    }
    pub fn new(
        saved_slot: &str,
        database: u64,
        schema: u64,
        object_id: u64,
        kind: SourceKind,
    ) -> Result<Self> {
        let slot = parse_saved(saved_slot)?;
        object(
            &slot,
            &["definition", "store", "upload", "job", "source", "request"],
        )?;
        definition(slot["definition"].as_str().ok_or_else(invalid)?)?;
        let store = Interpretation::parse(&slot["store"])?;
        if !slot["upload"].is_null() {
            let upload = Interpretation::parse(&slot["upload"])?;
            if upload.object.scope != store.object.scope
                || upload.object.branch != store.object.branch
                || upload.object == store.object
            {
                return Err(invalid());
            }
        }
        let job = &slot["job"];
        object(job, &["scope", "principal", "operation"])?;
        if Scope::parse(&job["scope"])? != store.object.scope {
            return Err(invalid());
        }
        n(&job["principal"], true)?;
        w(&job["operation"], false)?;
        super::u32n(&slot["source"], true)?;
        Content::parse(&slot["request"])?;
        let authority = [positive(database)?, positive(schema)?, positive(object_id)?];
        if database == schema || schema == object_id || database == object_id {
            return Err(invalid());
        }
        Ok(Self {
            slot,
            authority,
            kind,
        })
    }
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Cursor {
    pub index: u64,
    pub rows: u64,
    pub previous: [u8; 32],
    pub done: bool,
    pub source: Option<Source>,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Source {
    pub basis: [u8; 32],
    pub schema: [u8; 32],
}
impl Cursor {
    fn wire(&self) -> Result<Value> {
        if (self.index == 0 && self != &Self::default())
            || (self.index != 0 && self.source.is_none())
        {
            return Err(invalid());
        }
        let source = match &self.source {
            Some(s) => Some(json!({"basis":hex(&s.basis,32)?, "schema":hex(&s.schema,32)?})),
            None => None,
        };
        Ok(
            json!({"index":self.index.to_string(), "rows":self.rows.to_string(), "previous":hex(&self.previous,32)?,
            "done":self.done, "source":source}),
        )
    }
    fn parse(v: &Value) -> Result<Self> {
        object(v, &["index", "rows", "previous", "done", "source"])?;
        object(&v["source"], &["basis", "schema"])?;
        let out = Self {
            index: w(&v["index"], false)?,
            rows: w(&v["rows"], true)?,
            previous: digest(&v["previous"])?,
            done: v["done"].as_bool().ok_or_else(malformed)?,
            source: Some(Source {
                basis: digest(&v["source"]["basis"])?,
                schema: digest(&v["source"]["schema"])?,
            }),
        };
        Ok(out)
    }
}

#[derive(Clone)]
pub struct Prepared {
    data: String,
    cancelling: bool,
}
impl Prepared {
    pub fn restore(data: &str) -> Result<Self> {
        text(data, 16 * 1024)?;
        let signed: Value = serde_json::from_str(data).map_err(|_| invalid())?;
        let cancelling = match variant(&signed["action"])?.0 {
            "cancel" => true,
            "read" | "status" => false,
            _ => return Err(invalid()),
        };
        Ok(Self {
            data: data.to_owned(),
            cancelling,
        })
    }
    pub fn save(&self) -> &str {
        &self.data
    }
}

pub struct SelectOperations {
    pub job: u64,
    pub pin: u64,
    pub release: Option<u64>,
    pub append: u64,
}
impl SelectOperations {
    fn wire(&self) -> Result<Value> {
        let mut ids = vec![self.job, self.pin, self.append];
        ids.extend(self.release);
        ids.sort_unstable();
        if ids[0] == 0 || ids.windows(2).any(|pair| pair[0] == pair[1]) {
            return Err(invalid());
        }
        Ok(
            json!({"job":self.job.to_string(),"pin":self.pin.to_string(),
                  "release":self.release.map(|id| id.to_string()),"append":self.append.to_string()}),
        )
    }
}
pub struct SelectPublication {
    saved: String,
    reference: Reference,
}
impl SelectPublication {
    pub fn restore(saved: &str, reference: Reference) -> Result<Self> {
        Ok(Self {
            saved: text(saved, 65536)?.to_owned(),
            reference,
        })
    }
    pub fn save(&self) -> &str {
        &self.saved
    }
    pub fn reference(&self) -> &Reference {
        &self.reference
    }
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Enqueued {
    pub operation: u64,
    pub first: u64,
    pub next: u64,
    pub accepted: Position,
}

pub struct Page {
    pub commitments: Option<[[u8; 32]; 2]>,
    pub arrow: Vec<u8>,
    pub rows: u8,
    pub total: Option<u64>,
    pub cursor: Cursor,
}
pub enum Reply {
    Page(Page),
    Running,
    Complete,
    Cancelled,
    Rejected,
}
pub struct Client {
    worker: Worker<QueryNative>,
}
impl Client {
    pub fn open(
        config: ClientConfig,
        credential: Credential,
        connection: Connection,
        result_url: &str,
    ) -> Result<Self> {
        if credential.realm() != connection.scope().resource().realm() {
            return Err(invalid());
        }
        let (_, timeout, _) = settings(&config);
        let document = json!({"timeout_ms":timeout, "retained":{"connection":connection.wire(credential.principal()), "url":text(result_url,2048)?}});
        Ok(Self {
            worker: Worker::open(abi::MINIMUM_STACK_BYTES, move || {
                QueryNative::configured(&config, &credential, document)
            })?,
        })
    }
    fn call(&mut self, action: Value, mutation: bool) -> Result<Value> {
        self.worker.call(move |native| {
            let out = native.call_bound(json!({"retained":action}), mutation)?;
            Ok(result(&out, "retained")?.clone())
        })
    }
    fn prepare(&mut self, action: Value) -> Result<Prepared> {
        let reply = self.call(action, false)?;
        Prepared::restore(result(&reply, "prepared")?.as_str().ok_or_else(malformed)?)
    }
    pub fn prepare_select(
        &mut self,
        queue: &str,
        source: &str,
        sql: &str,
        parameters: &[Option<Atom>],
        operations: SelectOperations,
    ) -> Result<SelectPublication> {
        let values: Vec<_> = parameters
            .iter()
            .map(|p| p.as_ref().map(Atom::wire).transpose())
            .collect::<Result<_>>()?;
        let action = json!({"queue":parse_saved(text(queue,65536)?)?,"source":parse_saved(text(source,65536)?)?,
                        "sql":text(sql,65536)?,"parameters":values,"operations":operations.wire()?});
        let reply = self.call(json!({"prepare_select":action}), false)?;
        let selection = result(&reply, "selection")?;
        object(selection, &["saved", "slot", "authority", "kind"])?;
        let auth = &selection["authority"];
        object(auth, &["database", "schema", "table"])?;
        let reference = Reference::new(
            &selection["slot"].to_string(),
            w(&auth["database"], false)?,
            w(&auth["schema"], false)?,
            w(&auth["table"], false)?,
            match selection["kind"].as_str() {
                Some("table") => SourceKind::Table,
                Some("kv") => SourceKind::Kv,
                Some("document") => SourceKind::Document,
                _ => return Err(malformed()),
            },
        )?;
        SelectPublication::restore(
            selection["saved"].as_str().ok_or_else(malformed)?,
            reference,
        )
    }
    /// On an uncertain outcome the caller retains the exact signed publication.
    pub fn publish_select(&mut self, work: &SelectPublication) -> Result<Enqueued> {
        let reply = self.call(json!({"publish_select":work.save()}), true)?;
        let decode = || {
            let receipt = result(&reply, "enqueued")?;
            object(
                receipt,
                &["append", "first", "next", "accepted", "observed_ms"],
            )?;
            let append = &receipt["append"];
            object(
                append,
                &[
                    "target",
                    "operation",
                    "kind",
                    "producer",
                    "rows",
                    "payload",
                    "capture",
                ],
            )?;
            let first = w(&receipt["first"], true)?;
            let next = w(&receipt["next"], false)?;
            let accepted = Position::parse(&receipt["accepted"])?;
            if append["kind"] != "queue"
                || append["rows"] != "1"
                || !append["producer"].is_null()
                || !append["capture"].is_null()
                || first.checked_add(1) != Some(next)
                || accepted.next_lsn == 0
            {
                return Err(malformed());
            }
            Ok(Enqueued {
                operation: w(&append["operation"]["operation"], false)?,
                first,
                next,
                accepted,
            })
        };
        decode().map_err(|_| {
            transit_client::Error::new(transit_client::ErrorKind::UnknownOutcome, "publish-select")
        })
    }
    pub fn prepare_read(&mut self, reference: &Reference, cursor: &Cursor) -> Result<Prepared> {
        let mut read = reference.source();
        read["slot"] = reference.slot.clone();
        read["cursor"] = cursor.wire()?;
        self.prepare(json!({"read":read}))
    }
    pub fn prepare_read_pair(
        &mut self,
        first: &Reference,
        second: &Reference,
        cursor: &Cursor,
    ) -> Result<Prepared> {
        if first.slot != second.slot {
            return Err(invalid());
        }
        self.prepare(json!({"read_pair":{"slot":first.slot,"cursor":cursor.wire()?,"sources":[first.source(),second.source()]}}))
    }
    pub fn prepare_status(
        &mut self,
        first: &Reference,
        second: Option<&Reference>,
    ) -> Result<Prepared> {
        let mut sources = vec![first.source()];
        if let Some(other) = second {
            if first.slot != other.slot {
                return Err(invalid());
            }
            sources.push(other.source());
        }
        self.prepare(json!({"status":{"slot":first.slot,"sources":sources}}))
    }
    pub fn prepare_cancel(&mut self, reference: &Reference) -> Result<Prepared> {
        self.prepare(json!({"cancel":{"slot":reference.slot, "database":reference.authority[0].to_string()}}))
    }
    /// The caller retains the original signed work if the service reply is lost.
    pub fn send(&mut self, work: &Prepared) -> Result<Reply> {
        let reply = self.call(json!({"send":work.save()}), work.cancelling)?;
        if reply.get("phase").is_some() {
            return match result(&reply, "phase")?.as_str() {
                Some("running") if !work.cancelling => Ok(Reply::Running),
                Some("rejected") => Ok(Reply::Rejected),
                Some("complete") => Ok(Reply::Complete),
                Some("cancelled") => Ok(Reply::Cancelled),
                _ => Err(malformed()),
            };
        }
        let page = result(&reply, "page")?;
        object(
            page,
            &[
                "cursor",
                "basis",
                "schema",
                "rows",
                "total",
                "arrow",
                "commitments",
            ],
        )?;
        let cursor = Cursor::parse(&page["cursor"])?;
        let total = super::optional(&page["total"], |v| w(v, true))?;
        let source = Source {
            basis: digest(&page["basis"])?,
            schema: digest(&page["schema"])?,
        };
        if cursor.source.as_ref() != Some(&source)
            || total.is_some() != cursor.done
            || total.is_some_and(|n| n != cursor.rows)
        {
            return Err(malformed());
        }
        let data = result(&page["arrow"], "base64")?
            .as_str()
            .filter(|s| s.len() <= 87384)
            .ok_or_else(malformed)?;
        let arrow = STANDARD.decode(data).map_err(|_| malformed())?;
        if arrow.len() > 65536 {
            return Err(malformed());
        }
        let commitments = super::optional(&page["commitments"], |v| {
            let pair = v
                .as_array()
                .filter(|a| a.len() == 2)
                .ok_or_else(malformed)?;
            Ok([digest(&pair[0])?, digest(&pair[1])?])
        })?;
        Ok(Reply::Page(Page {
            commitments,
            cursor,
            total,
            arrow,
            rows: n(&page["rows"], true)?
                .try_into()
                .map_err(|_| malformed())?,
        }))
    }
}
