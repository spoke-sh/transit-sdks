"""Application codecs for bounded Station frames."""
from typing import Protocol, TypeVar
from transit_client.errors import CodecError
from transit_client.types import integer, owned_bytes

T = TypeVar('T')


class Codec(Protocol[T]):
    @property
    def type_id(self) -> str: ...
    @property
    def version(self) -> int: ...
    @property
    def max_encoded_bytes(self) -> int: ...
    def encode(self, value: T) -> bytes: ...
    def decode(self, data: bytes) -> T: ...


def encoded(codec: Codec[T], value: T, limit: int) -> bytes:
    try:
        integer(codec.version, 'codec version')
        integer(codec.max_encoded_bytes, 'codec byte bound', maximum=limit)
        if not isinstance(codec.type_id, str) or not codec.type_id:
            raise ValueError('Missing codec type ID')
        return owned_bytes(codec.encode(value), codec.max_encoded_bytes)
    except Exception as error:
        raise CodecError('Application encoding failed', code=type(error).__name__) from None


def decoded(codec: Codec[T], data: bytes, limit: int) -> T:
    try:
        integer(codec.version, 'codec version')
        integer(codec.max_encoded_bytes, 'codec byte bound', maximum=limit)
        if not isinstance(codec.type_id, str) or not codec.type_id:
            raise ValueError('Missing codec type ID')
        return codec.decode(owned_bytes(data, codec.max_encoded_bytes))
    except Exception as error:
        raise CodecError('Application decoding failed', code=type(error).__name__) from None
