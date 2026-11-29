//! Typed Station composition over shared native protocol/framework semantics.
#[rustfmt::skip]
mod abi;
mod bridge;
pub mod catalog;
pub use catalog::{behavior, capture, replay, retained};
mod grpc;
mod http;
pub mod logical;
mod types;
pub mod unified;
pub use bridge::encode_cast;
pub use grpc::{
    GrpcMessage, GrpcMetadata, GrpcMetadataValue, GrpcMethod, GrpcOutcome, GrpcPart, GrpcPartKind,
    GrpcPhase, GrpcRejected, GrpcRejection, GrpcReleased, GrpcReplayPolicy, GrpcReply,
    GrpcReplyCodec, GrpcRequest, GrpcRequestOptions, GrpcShape, PreparedGrpcRequest,
    decode_grpc_reply, grpc_method, prepare_grpc,
};
pub use http::{
    HttpFollowupReason, HttpHeader, HttpMessage, HttpMethod, HttpOutcome, HttpPart, HttpPartKind,
    HttpPhase, HttpPiece, HttpRejected, HttpRejection, HttpReleased, HttpReplayPolicy, HttpReply,
    HttpReplyCodec, HttpRequest, HttpRequestOptions, PreparedHttpRequest, decode_http_reply,
    prepare_http,
};
pub use transit_client::{Correlation, Counter};
pub use types::*;
