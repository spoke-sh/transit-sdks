import { CodecError } from "@transit/client";
import { integer, owned, text } from "@transit/client/internal";

export interface Codec<T> {
  readonly typeId: string;
  readonly version: number;
  readonly maxEncodedBytes: number;
  encode(value: T): Uint8Array;
  decode(bytes: Uint8Array): T;
}
export function encode<T>(codec: Codec<T>, value: T, bound: number): Uint8Array {
  try {
    integer(codec.version, "codec version");
    integer(codec.maxEncodedBytes, "codec bound", 1, bound);
    if (!text(codec.typeId)) throw new TypeError();
    return owned(codec.encode(value), codec.maxEncodedBytes);
  } catch {
    throw new CodecError("Application encoding failed");
  }
}
export function decode<T>(codec: Codec<T>, bytes: Uint8Array, bound: number): T {
  try {
    integer(codec.version, "codec version");
    integer(codec.maxEncodedBytes, "codec bound", 1, bound);
    if (!text(codec.typeId)) throw new TypeError();
    return codec.decode(owned(bytes, codec.maxEncodedBytes));
  } catch {
    throw new CodecError("Application decoding failed");
  }
}
export function wide(value: unknown, signed = false): bigint {
  const low = signed ? -(1n << 63n) : 0n,
    high = signed ? (1n << 63n) - 1n : (1n << 64n) - 1n;
  if (typeof value !== "bigint" || value < low || value > high)
    throw new TypeError("Expected a full-width bigint in range");
  return value;
}
export function nativeWide(value: string, signed = false): bigint {
  if (typeof value !== "string" || value.length > 20 || !/^(0|-?[1-9][0-9]*)$/.test(value))
    throw new TypeError("Invalid native full-width integer");
  return wide(BigInt(value), signed);
}
export const u64 = Object.freeze({
  checkedAdd(left: bigint, right: bigint): bigint {
    return wide(wide(left) + wide(right));
  },
});
export class ReadVersion {
  readonly pid: number;
  readonly input: number;
  readonly index: number;
  constructor(pid: number, input: number, index: number) {
    this.pid = integer(pid, "pid");
    this.input = integer(input, "input");
    this.index = integer(index, "version index", 0, 255);
    Object.freeze(this);
  }
}
