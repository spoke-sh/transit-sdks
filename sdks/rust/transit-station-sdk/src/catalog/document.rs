//! Direct Document declarations and recoverable lifecycle operations.
use super::*;

tags!(both Representation { Tree => "tree", SqlRow => "sql_row" });
tags!(both Profile { Versioned => "versioned", CausalCrdt => "causal_crdt" });
tags!(both TextCollation { Utf8Binary => "utf8_binary", AsciiCi => "ascii_ci", EbcdicCp037 => "ebcdic_cp037" });
tags!(read Phase { Admitted=>"admitted", Initializing=>"initializing", Complete=>"complete", Rejected=>"rejected", Cancelled=>"cancelled" });
tags!(read Reason { None=>"none", NameConflict=>"name_conflict", ObjectConflict=>"object_conflict", StaleDefinition=>"stale_definition", Dependency=>"dependency" });

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Policy {
    pub partitions: u32,
    pub key_column: Option<u64>,
    pub profile: Profile,
    pub representation: Representation,
    pub frequent_path_threshold: u16,
    pub max_shredded_columns: u16,
    pub default_collation: TextCollation,
    pub max_age_ms: Option<u64>,
    pub merge_window_revisions: Option<u64>,
}
impl Policy {
    fn wire(&self) -> Result<Value> {
        if self.partitions == 0
            || !(1..=4096).contains(&self.frequent_path_threshold)
            || !(1..=256).contains(&self.max_shredded_columns)
        {
            return Err(invalid());
        }
        let opt = |v: Option<u64>| {
            v.map(positive)
                .transpose()
                .map(|v| v.map(|n| n.to_string()))
        };
        Ok(
            json!({"partitioning":{"count":self.partitions,"key_column":opt(self.key_column)?,"hash":"sha256_64"},
            "representation":self.representation.tag(),"profile":self.profile.tag(),"shredding":{"frequent_path_threshold":self.frequent_path_threshold,
            "max_shredded_columns":self.max_shredded_columns,"default_collation":self.default_collation.tag()},
            "retention":{"max_age_ms":opt(self.max_age_ms)?,"merge_window_revisions":opt(self.merge_window_revisions)?}}),
        )
    }
    fn parse(v: &Value) -> Result<Self> {
        let p = &v["partitioning"];
        let s = &v["shredding"];
        let r = &v["retention"];
        let value = Self {
            partitions: u32n(&p["count"], false)?,
            key_column: optional(&p["key_column"], |v| w(v, false))?,
            representation: Representation::parse(&v["representation"])?,
            profile: Profile::parse(&v["profile"])?,
            frequent_path_threshold: u32n(&s["frequent_path_threshold"], false)?
                .try_into()
                .map_err(|_| malformed())?,
            max_shredded_columns: u32n(&s["max_shredded_columns"], false)?
                .try_into()
                .map_err(|_| malformed())?,
            default_collation: TextCollation::parse(&s["default_collation"])?,
            max_age_ms: optional(&r["max_age_ms"], |v| w(v, false))?,
            merge_window_revisions: optional(&r["merge_window_revisions"], |v| w(v, false))?,
        };
        if value.wire()? != *v {
            return Err(malformed());
        }
        Ok(value)
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Limits {
    pub change_bytes: u32,
    pub operations_per_change: u16,
    pub path_depth: u16,
    pub read_steps: u32,
    pub read_bytes: u32,
    pub unresolved_conflicts: u16,
}
impl Limits {
    fn wire(self) -> Result<Value> {
        if self.change_bytes == 0
            || self.operations_per_change == 0
            || self.path_depth == 0
            || self.read_steps == 0
            || self.read_bytes == 0
            || self.unresolved_conflicts == 0
        {
            return Err(invalid());
        }
        Ok(
            json!({"change_bytes":self.change_bytes,"operations_per_change":self.operations_per_change,"path_depth":self.path_depth,
            "read_steps":self.read_steps,"read_bytes":self.read_bytes,"unresolved_conflicts":self.unresolved_conflicts}),
        )
    }
    fn parse(v: &Value) -> Result<Self> {
        let small = |k: &str| u16::try_from(u32n(&v[k], false)?).map_err(|_| malformed());
        Ok(Self {
            change_bytes: u32n(&v["change_bytes"], false)?,
            operations_per_change: small("operations_per_change")?,
            path_depth: small("path_depth")?,
            read_steps: u32n(&v["read_steps"], false)?,
            read_bytes: u32n(&v["read_bytes"], false)?,
            unresolved_conflicts: small("unresolved_conflicts")?,
        })
    }
}

#[derive(Clone, Debug, PartialEq)]
pub enum Change {
    Create {
        owner: u64,
        schema: Schema,
        policy: Policy,
        limits: Limits,
    },
    Alter {
        expected: Interpretation,
        policy: Policy,
        limits: Limits,
    },
    Rename {
        expected: Interpretation,
        name: String,
    },
    Drop(Interpretation),
}
impl Change {
    fn wire(&self) -> Result<Value> {
        fn basis(v: &Interpretation) -> Result<Value> {
            Ok(
                json!({"object":v.object.wire(),"revision":positive(v.revision)?.to_string(),"digest":transit_client::internal::hex(&v.digest,32)?}),
            )
        }
        Ok(match self {
            Self::Create {
                owner,
                schema,
                policy,
                limits,
            } => {
                json!({"create":{"owner":native(*owner,true)?,"schema":schema.wire()?,"configuration":policy.wire()?,"limits":limits.wire()?}})
            }
            Self::Alter {
                expected,
                policy,
                limits,
            } => {
                json!({"alter":{"expected":basis(expected)?,"configuration":policy.wire()?,"limits":limits.wire()?}})
            }
            Self::Rename {
                expected,
                name: next,
            } => json!({"rename":{"expected":basis(expected)?,"name":name(next)?}}),
            Self::Drop(v) => json!({"drop":basis(v)?}),
        })
    }
}
saved!(Original, validate_original);
fn validate_original(v: &Value) -> Result<()> {
    require_schema("CatalogAction", &json!({"documents":{"admit":v}}))?;
    definition(string(&v["definition"], "definition")?)?;
    let connection = Connection::parse(&v["connection"])?;
    check_binding(
        &v["binding"],
        &connection,
        n(&v["connection"]["principal"], true)?,
    )?;
    if !matches!(
        Kind::parse(&v["binding"]["action"])?,
        Kind::Create | Kind::Alter | Kind::Rename | Kind::Drop
    ) || !v["binding"]["expected_data"].is_null()
        || string(&v["original"]["base64"], "Document original")?.is_empty()
    {
        return Err(invalid());
    }
    Ok(())
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Declaration {
    pub namespace: u64,
    pub name: String,
    pub authorization: u64,
    pub interpretation: Interpretation,
    pub policy: Policy,
    pub limits: Limits,
    pub retired: bool,
    pub first_partition: u64,
}
impl Declaration {
    fn parse(v: &Value) -> Result<Self> {
        let stored = &v["stored"];
        let d = &stored["declaration"];
        let seed = &v["seed"]["declaration"];
        definition(string(&d["definition"], "definition")?)?;
        definition(string(&seed["definition"], "definition")?)?;
        let basis = Interpretation::parse(&d["interpretation"])?;
        let initial = Interpretation::parse(&seed["interpretation"])?;
        let policy = Policy::parse(&d["configuration"])?;
        let genesis = Policy::parse(&seed["configuration"])?;
        if initial.revision != 1
            || basis.object != initial.object
            || initial.digest != Content::parse(&v["seed"]["content"])?.sha256
            || basis.digest != Content::parse(&stored["content"])?.sha256
            || policy.representation != genesis.representation
            || v["seed"]["retired"] != false
            || (basis.revision == 1 && v["seed"] != *stored)
            || initial.object.scope != Scope::parse(&v["initialization"]["scope"])?
            || (
                policy.key_column,
                policy.partitions,
                policy.profile,
                policy.default_collation,
            ) != (
                genesis.key_column,
                genesis.partitions,
                genesis.profile,
                genesis.default_collation,
            )
        {
            return Err(malformed());
        }
        Ok(Self {
            namespace: n(&v["namespace"], false)?,
            name: name(string(&v["name"], "name")?)?.into(),
            authorization: n(&v["authorization"], false)?,
            interpretation: basis,
            policy,
            limits: Limits::parse(&d["limits"])?,
            retired: boolean(&stored["retired"], "retired")?,
            first_partition: w(&v["first_partition"], false)?,
        })
    }
}
#[derive(Clone, Debug, PartialEq)]
pub struct Metadata {
    pub declaration: Declaration,
    pub schema: Schema,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Preview {
    pub position: Position,
    pub current: Option<Declaration>,
    pub reason: Reason,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Operation {
    pub phase: Phase,
    pub reason: Reason,
    pub position: Position,
    pub partition_count: u32,
    pub initialized: u32,
    pub resulting: Option<Declaration>,
}
impl Operation {
    fn parse(v: &Value, original: &Original) -> Result<Self> {
        let result = Self {
            phase: Phase::parse(&v["phase"])?,
            reason: Reason::parse(&v["reason"])?,
            position: Position::parse(&v["position"])?,
            partition_count: u32n(&v["partition_count"], true)?,
            initialized: u32n(&v["initialized"], true)?,
            resulting: optional(&v["resulting"], Declaration::parse)?,
        };
        if v["binding"] != original.0["binding"]
            || result.initialized > result.partition_count
            || (result.phase == Phase::Complete
                && (result.resulting.is_none()
                    || (v["binding"]["action"] == "create"
                        && result.initialized != result.partition_count)))
            || (result.phase == Phase::Rejected) != (result.reason != Reason::None)
        {
            return Err(malformed());
        }
        if let Some(entry) = &result.resulting {
            if entry.interpretation.object.wire() != v["binding"]["target"]
                || entry.namespace != n(&v["namespace"], false)?
                || entry.name != v["name"]
            {
                return Err(malformed());
            }
        }
        Ok(result)
    }
}
tags!(write Command { Admit=>"admit", Execute=>"execute", Cancel=>"cancel" });
impl Client {
    pub fn prepare_document(
        &mut self,
        selected: &str,
        identity: Identity,
        change: &Change,
    ) -> Result<Original> {
        let action = change.wire()?;
        let (tag, body) = variant(&action)?;
        let connection = self.connection.wire(self.principal);
        self.read(json!({"documents":{"prepare":{"definition":abi::ABI_DEFINITION,"namespace":identity.namespace,"operation":identity.operation.to_string(),"name":name(selected)?,"action":action}}}),&["documents","prepared"],|v|{
            let value=Original::parse(v)?;
            let binding=&v["binding"];
            let expected=if tag=="drop"{body}else{&body["expected"]};
            let object=if tag=="create"{&body["schema"]["object"]}else{&expected["object"]["object"]};
            if v["connection"]!=connection || binding["identity"]["operation"]!=identity.operation.to_string() || binding["action"]!=tag || binding["expected_definition"]!=*expected || binding["target"]["object"]!=*object {return Err(malformed());}
            Ok(value)
        })
    }
    pub fn lookup_document(&mut self, selected: &str, namespace: u64) -> Result<Option<Metadata>> {
        let c = self.connection.clone();
        self.read(json!({"documents":{"lookup":{"name":name(selected)?,"namespace":native(namespace,false)?}}}),&["documents","lookup"],|v|optional(v,|v|{
            let declaration=Declaration::parse(&v["declaration"])?;
            let schema=Schema::parse(&v["schema"])?;
            c.owns(&declaration.interpretation.object)?;
            if declaration.name!=selected || declaration.namespace!=namespace || declaration.interpretation.object.object!=schema.object{return Err(malformed());}
            Ok(Metadata{declaration,schema})
        }))
    }
    fn check_document(&self, original: &Original) -> Result<()> {
        if original.0["connection"] != self.connection.wire(self.principal) {
            return Err(invalid());
        }
        Ok(())
    }
    pub fn preview_document(&mut self, original: &Original) -> Result<Preview> {
        self.check_document(original)?;
        self.read(
            json!({"documents":{"preview":original.wire()}}),
            &["documents", "preview"],
            |v| {
                if v["binding"] != original.0["binding"] {
                    return Err(malformed());
                }
                Ok(Preview {
                    position: Position::parse(&v["position"])?,
                    reason: Reason::parse(&v["reason"])?,
                    current: optional(&v["current"], Declaration::parse)?,
                })
            },
        )
    }
    pub fn inspect_document(&mut self, original: &Original) -> Result<Option<Operation>> {
        self.check_document(original)?;
        self.read(json!({"documents":{"operation":{"original":original.wire(),"command":"inspect","steps":1}}}),&["documents","operation"],|v|optional(v,|v|Operation::parse(v,original)))
    }
    pub fn document_operation(
        &mut self,
        original: &Original,
        command: Command,
        steps: u16,
    ) -> DispatchResult<Operation> {
        self.check_document(original)?;
        let action = match command {
            Command::Admit => json!({"admit":original.wire()}),
            _ => {
                if !(1..=256).contains(&steps) {
                    return Err(invalid().into());
                }
                json!({"operation":{"original":original.wire(),"command":command.tag(),"steps":steps}})
            }
        };
        self.dispatch(
            json!({"documents":action}),
            Recovery::Document(original.clone()),
            &["documents", "operation"],
            |v| Operation::parse(v, original),
        )
    }
}

/// A proposal identifies the Document and the exact merge/base revision. The
/// native Document codec validates and encodes the profile operations.
#[derive(Clone)]
pub struct MutationProposal {
    original: Value,
}
impl MutationProposal {
    pub fn restore(saved: &str) -> Result<Self> {
        text(saved, 512 * 1024)?;
        let original: Value = serde_json::from_str(saved).map_err(|_| invalid())?;
        definition(original["definition"].as_str().ok_or_else(invalid)?)?;
        require_schema("DocumentCodecAction", &json!({"prepare":original}))?;
        Ok(Self { original })
    }
    pub fn new(
        document: [u8; 16],
        merge_epoch: u64,
        base_revision: u64,
        change: Value,
        byte_limit: u32,
    ) -> Result<Self> {
        if document == [0; 16] || byte_limit == 0 || byte_limit > 65536 {
            return Err(invalid());
        }
        let original = json!({"definition":abi::ABI_DEFINITION,"document":transit_client::internal::hex(&document,16)?,
            "merge_epoch":positive(merge_epoch)?.to_string(),"base_revision":base_revision.to_string(),"change":change,"byte_limit":byte_limit});
        Self::restore(&original.to_string())
    }
    pub fn save(&self) -> String {
        self.original.to_string()
    }
    pub(super) fn value(&self) -> &Value {
        &self.original
    }
    pub fn prepare(&self, native_directory: Option<&std::path::Path>) -> Result<PreparedChange> {
        let output =
            crate::bridge::document_codec(json!({"prepare": self.original}), native_directory)?;
        require_schema("DocumentCodecResult", &output)?;
        let raw = result(&output, "prepared")?;
        let input = &self.original;
        let (kind, change) = variant(&input["change"])?;
        let (replica, operations) = if kind == "causal" {
            let seq = w(&change["sequence"], false)?;
            (
                json!({"id":change["replica"],"epoch":input["merge_epoch"],"sequence":seq.to_string(),"preceding_sequence":(seq-1).to_string()}),
                change["edits"].as_array().ok_or_else(invalid)?.len(),
            )
        } else {
            (Value::Null, 1)
        };
        let parent = if kind == "merge" {
            json!(
                w(&change["left"]["through_revision"], false)?
                    .min(w(&change["right"]["through_revision"], false)?)
                    .to_string()
            )
        } else {
            Value::Null
        };
        let lineage = json!({"profile":if kind=="causal" {"causal_crdt"} else {"versioned"},"merge_epoch":input["merge_epoch"],
            "base_revision":input["base_revision"],"parent_revision":parent,"replica":replica,"raw_span":null});
        let payload =
            super::behavior::bytes(&raw["payload"], n(&input["byte_limit"], false)? as usize)?;
        if raw["document"] != input["document"]
            || raw["lineage"] != lineage
            || raw["operations"].as_u64() != Some(operations as u64)
            || raw["definition"] != abi::ABI_DEFINITION
            || payload.is_empty()
        {
            return Err(malformed());
        }
        Ok(PreparedChange {
            wire: raw.clone(),
            payload,
        })
    }
}
pub struct PreparedChange {
    pub(super) wire: Value,
    pub payload: Vec<u8>,
}

#[derive(Clone, Debug)]
pub struct Head {
    pub document: [u8; 16],
    pub revision: u64,
    pub merge_epoch: u64,
    pub accepted: Position,
    pub unresolved_conflicts: Option<u16>,
    pub deleted_revision: Option<u64>,
    cut: Value,
    partition: Value,
}
impl Head {
    pub(super) fn decode(value: &Value, id: [u8; 16], partition: &Value) -> Result<Self> {
        let (kind, observed) = variant(value)?;
        let (cut, conflicts, deleted) = match kind {
            "live" => (
                &observed["cut"],
                Some(
                    u16::try_from(n(&observed["unresolved_conflicts"], true)?)
                        .map_err(|_| malformed())?,
                ),
                None,
            ),
            "deleted" => (
                &observed["previous"],
                None,
                Some(w(&observed["deleted_revision"], false)?),
            ),
            _ => return Err(malformed()),
        };
        let target = &cut["target"]["partition"];
        definition(target["definition"].as_str().ok_or_else(malformed)?)?;
        let current = Interpretation::parse(&partition["interpretation"])?;
        let basis = Interpretation::parse(&target["interpretation"])?;
        let accepted = Position::parse(&cut["accepted"])?;
        let revision = w(&cut["accepted_revision"], false)?;
        if target["partition"] != partition["partition"]
            || cut["target"]["document"] != transit_client::internal::hex(&id, 16)?
            || basis.object != current.object
            || basis.revision > current.revision
            || (basis.revision == current.revision && basis != current)
            || accepted.next_lsn == 0
            || w(&cut["retained_from"], false)? > revision
        {
            return Err(malformed());
        }
        if let Some(deleted) = deleted {
            let at = Position::parse(&observed["accepted"])?;
            if revision.checked_add(1) != Some(deleted)
                || at.partition != accepted.partition
                || at.next_lsn <= accepted.next_lsn
            {
                return Err(malformed());
            }
        }
        Content::parse(&cut["state"])?;
        Ok(Self {
            document: id,
            revision,
            merge_epoch: w(&cut["merge_epoch"], false)?,
            accepted,
            unresolved_conflicts: conflicts,
            deleted_revision: deleted,
            cut: cut.clone(),
            partition: partition.clone(),
        })
    }
    pub(super) fn live(&self, partition: &Value) -> Result<&Value> {
        if self.deleted_revision.is_some() || &self.partition != partition {
            return Err(invalid());
        }
        Ok(&self.cut)
    }
}
