pub mod codecs;
pub mod table_work;

use codecs::*;
use transit_client::{Error, ErrorKind, Result};
use transit_station_sdk::{
    Codec,
    behavior::{Binding, Turn},
    logical::{Atom, Descriptor, ScalarType},
};

fn unexpected() -> Error {
    Error::new(ErrorKind::Handler, "unexpected-example-message")
}

pub fn counter(turn: &mut Turn<'_>, requester: &Binding) -> Result<()> {
    let previous = turn
        .get(b"total")?
        .map(|v| U64Codec.decode(&v))
        .transpose()?
        .unwrap_or(0);
    match (turn.kind(), CounterCodec.decode(turn.body())?) {
        ("cast", CounterMessage::Add(amount)) => {
            let total = previous.checked_add(amount).ok_or_else(unexpected)?;
            turn.put(b"total", &U64Codec.encode(&total)?)
        }
        ("call", CounterMessage::Read) if turn.origin_pid()? == Some(requester.pid) => {
            turn.reply(requester, &TotalCodec.encode(&Total(previous))?)
        }
        _ => Err(unexpected()),
    }
}

pub fn requester(turn: &mut Turn<'_>, counter: &Binding) -> Result<()> {
    match (turn.kind(), RequesterCodec.decode(turn.body())?) {
        ("cast", RequesterMessage::Start) => {
            if turn.get(b"request")?.is_some() {
                return Err(unexpected());
            }
            let body = CounterCodec.encode(&CounterMessage::Read)?;
            let correlation = turn.call(counter, &body, None, None)?;
            turn.put(b"request", &U64Codec.encode(&correlation)?)
        }
        ("reply", RequesterMessage::Total(total)) if turn.origin_pid()? == Some(counter.pid) => {
            let saved = turn.get(b"request")?.ok_or_else(unexpected)?;
            if U64Codec.decode(&saved)? != turn.correlation()? {
                return Err(unexpected());
            }
            turn.put(b"observed", &U64Codec.encode(&total)?)
        }
        _ => Err(unexpected()),
    }
}

pub fn table_service(turn: &mut Turn<'_>, binding: &Binding) -> Result<()> {
    if turn.kind() != "cast" {
        return Err(unexpected());
    }
    let table = format!("\"{}\"", binding.table_name().replace('"', "\"\""));
    let parameter = |v: i64| {
        (
            Descriptor::Scalar(ScalarType::Int64),
            Atom::Signed(v.into()),
        )
    };
    match QueryCodec.decode(turn.body())? {
        QueryMessage::Delete { key } => turn.table(
            &format!("DELETE FROM {table} WHERE id = $1"),
            &[Some(parameter(key))],
        ),
        QueryMessage::Insert { key, value } => turn.table(
            &format!("INSERT INTO {table} (id, value) VALUES ($1, $2)"),
            &[Some(parameter(key)), value.map(parameter)],
        ),
        QueryMessage::Update { key, value } => turn.table(
            &format!("UPDATE {table} SET value = $2 WHERE id = $1"),
            &[Some(parameter(key)), value.map(parameter)],
        ),
        _ => Err(unexpected()),
    }
}
