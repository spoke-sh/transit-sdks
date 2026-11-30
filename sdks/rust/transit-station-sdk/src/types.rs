use transit_client::internal::MAX_BODY;
use transit_client::{Counter, Error, ErrorKind, Result};

pub trait Codec<T>: Send + Sync + 'static {
    fn type_id(&self) -> &str;
    fn version(&self) -> u32;
    fn max_encoded_bytes(&self) -> usize;
    fn encode(&self, value: &T) -> Result<Vec<u8>>;
    fn decode(&self, bytes: &[u8]) -> Result<T>;
}
fn codec_bound<T: 'static>(codec: &dyn Codec<T>, bound: usize) -> Result<usize> {
    let size = codec.max_encoded_bytes();
    if codec.type_id().is_empty()
        || codec.type_id().len() > MAX_BODY
        || codec.version() == 0
        || size == 0
        || size > bound
    {
        return Err(Error::new(ErrorKind::Codec, "codec-contract"));
    }
    Ok(size)
}
pub(crate) fn encode<T: 'static>(codec: &dyn Codec<T>, value: &T, bound: usize) -> Result<Vec<u8>> {
    let size = codec_bound(codec, bound)?;
    let bytes = codec
        .encode(value)
        .map_err(|_| Error::new(ErrorKind::Codec, "encode"))?;
    if bytes.len() > size {
        return Err(Error::new(ErrorKind::Codec, "encode-bound"));
    }
    Ok(bytes)
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct ReadVersion {
    pub pid: Counter,
    pub input: Counter,
    pub index: u8,
}

#[derive(Clone, Copy, Debug, Default)]
pub enum Aggregate {
    #[default]
    Rows,
    Count,
    Sum,
    CountValues,
}
#[derive(Clone, Copy, Debug)]
pub enum Comparison {
    Eq,
    Ne,
    Lt,
    Le,
    Gt,
    Ge,
}
