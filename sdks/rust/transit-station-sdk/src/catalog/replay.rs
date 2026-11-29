//! Authorized finite Exchange replay over the catalog client's own connection.
use super::*;
#[derive(Clone)]
pub struct Reference {
    capture: Value,
    chain: String,
}
impl Reference {
    pub fn restore(saved: &str) -> Result<Self> {
        text(saved, 16384)?;
        let value: Value = serde_json::from_str(saved).map_err(|_| invalid())?;
        object(&value, &["capture", "chain"])?;
        definition(
            value["capture"]["definition"]
                .as_str()
                .ok_or_else(invalid)?,
        )?;
        let chain = value["chain"].as_str().ok_or_else(invalid)?;
        if chain.len() != 64
            || !chain
                .bytes()
                .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
        {
            return Err(invalid());
        }
        let reference = Self {
            capture: value["capture"].clone(),
            chain: chain.into(),
        };
        require_schema("ReplayAction", &reference.open(Policy::Captured))?;
        Ok(reference)
    }
    pub fn save(&self) -> String {
        json!({"capture":self.capture,"chain":self.chain}).to_string()
    }
    fn open(&self, policy: Policy) -> Value {
        let policy = match policy {
            Policy::Captured => "captured",
            Policy::RequireUnredacted => "require_unredacted",
        };
        json!({"open":{"capture":self.capture,"chain":self.chain,"policy":policy}})
    }
}
#[derive(Clone, Copy)]
pub enum Policy {
    Captured,
    RequireUnredacted,
}
#[derive(Clone, PartialEq, Debug)]
pub struct Coverage {
    pub members: u32,
    pub bytes: u64,
    pub chain: String,
}
impl Coverage {
    pub(super) fn read(value: &Value) -> Result<Self> {
        digest(&value["chain"])?;
        Ok(Self {
            members: u32::try_from(n(&value["members"], true)?).map_err(|_| malformed())?,
            bytes: w(&value["bytes"], true)?,
            chain: value["chain"].as_str().ok_or_else(malformed)?.to_owned(),
        })
    }
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Protocol {
    Http,
    Grpc,
}
impl Protocol {
    fn read(value: &str) -> Result<Self> {
        match value {
            "http" => Ok(Self::Http),
            "grpc" => Ok(Self::Grpc),
            _ => Err(malformed()),
        }
    }
}
#[derive(Clone, Debug)]
pub struct Completion {
    pub protocol: Protocol,
    pub status: u16,
    pub coverage: Coverage,
}
pub enum Item {
    Member {
        ordinal: u32,
        protocol: Protocol,
        kind: String,
        data: Vec<u8>,
    },
    Complete(Completion),
}
pub struct Reader<'a> {
    client: &'a mut Client,
    scope: Option<String>,
    coverage: Coverage,
    ordinal: u32,
    bytes: u64,
    protocol: Option<Protocol>,
    complete: Option<Completion>,
    failed: bool,
}
impl Client {
    pub fn open_replay(&mut self, reference: &Reference, policy: Policy) -> Result<Reader<'_>> {
        let opened = self.station_call(reference.open(policy), StationApi::Replay, false)?;
        let opened = result(&opened, "opened")?;
        let scope = w(&opened["scope"], false)?.to_string();
        let coverage = Coverage::read(&opened["coverage"]).and_then(|c| {
            if c.chain == reference.chain {
                Ok(c)
            } else {
                Err(malformed())
            }
        });
        let coverage = match coverage {
            Ok(c) => c,
            Err(error) => {
                self.station_call(json!({"close":scope}), StationApi::Replay, false)?;
                return Err(error);
            }
        };
        Ok(Reader {
            client: self,
            scope: Some(scope),
            coverage,
            ordinal: 0,
            bytes: 0,
            protocol: None,
            complete: None,
            failed: false,
        })
    }
}
impl Reader<'_> {
    pub fn coverage(&self) -> &Coverage {
        &self.coverage
    }
    pub fn completion(&self) -> Option<&Completion> {
        self.complete.as_ref()
    }
    pub fn read(&mut self) -> Result<Item> {
        if self.complete.is_some() || self.failed {
            return Err(Error::new(ErrorKind::Closed, "exchange-replay"));
        }
        let result = self.next_item();
        self.failed = result.is_err();
        result
    }
    fn next_item(&mut self) -> Result<Item> {
        let scope = self
            .scope
            .as_ref()
            .ok_or_else(|| Error::new(ErrorKind::Closed, "exchange-replay"))?;
        let value = self
            .client
            .station_call(json!({"next":scope}), StationApi::Replay, false)?;
        let (kind, item) = variant(&value)?;
        match kind {
            "member" => {
                let (protocol, kind) = variant(&item["kind"])?;
                let protocol = Protocol::read(protocol)?;
                let data = behavior::bytes(&item["bytes"], 16384)?;
                let ordinal = u32::try_from(n(&item["ordinal"], true)?).map_err(|_| malformed())?;
                let total = self
                    .bytes
                    .checked_add(data.len() as u64)
                    .ok_or_else(malformed)?;
                if self.protocol.is_some_and(|p| p != protocol)
                    || ordinal != self.ordinal
                    || ordinal >= self.coverage.members
                    || total > self.coverage.bytes
                {
                    return Err(malformed());
                }
                let kind = kind.as_str().ok_or_else(malformed)?.to_owned();
                self.protocol = Some(protocol);
                self.bytes = total;
                self.ordinal += 1;
                Ok(Item::Member {
                    ordinal,
                    protocol,
                    kind,
                    data,
                })
            }
            "complete" => {
                let (protocol, terminal) = variant(&item["terminal"])?;
                let protocol = Protocol::read(protocol)?;
                let status =
                    u16::try_from(n(&terminal["status"], true)?).map_err(|_| malformed())?;
                if self.protocol.is_some_and(|p| p != protocol)
                    || Coverage::read(&item["coverage"])? != self.coverage
                    || self.ordinal != self.coverage.members
                    || self.bytes != self.coverage.bytes
                    || match protocol {
                        Protocol::Http => !(200..=599).contains(&status),
                        Protocol::Grpc => status > 16,
                    }
                {
                    return Err(malformed());
                }
                let complete = Completion {
                    protocol,
                    status,
                    coverage: self.coverage.clone(),
                };
                self.complete = Some(complete.clone());
                Ok(Item::Complete(complete))
            }
            _ => Err(malformed()),
        }
    }
    pub fn close(&mut self) -> Result<()> {
        if let Some(scope) = &self.scope {
            result(
                &self
                    .client
                    .station_call(json!({"close":scope}), StationApi::Replay, false)?,
                "closed",
            )?;
            self.scope = None;
        }
        Ok(())
    }
}
impl Drop for Reader<'_> {
    fn drop(&mut self) {
        let _ = self.close();
    }
}
