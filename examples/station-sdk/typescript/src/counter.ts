import { HandlerError } from "@transit/client";
import { behavior, u64 } from "@transit/station";
import { counterCodec, requesterCodec, totalCodec, u64Codec } from "./codecs.ts";

const encoder = new TextEncoder();
const totalKey = encoder.encode("total");
const requestKey = encoder.encode("request");
const observedKey = encoder.encode("observed");

export class Counter {
  readonly #requester: behavior.Binding;
  constructor(requester: behavior.Binding) {
    this.#requester = requester;
  }
  async handle(turn: behavior.Callback): Promise<void> {
    const { kind, origin, body } = turn.input;
    const message = counterCodec.decode(body);
    const stored = await turn.get(totalKey);
    const total = stored === undefined ? 0n : u64Codec.decode(stored);
    if (kind === "cast" && message.kind === "add") {
      await turn.put(totalKey, u64Codec.encode(u64.checkedAdd(total, message.value)));
    } else if (
      kind === "call" &&
      message.kind === "read" &&
      origin?.kind === "actor" &&
      origin.pid === this.#requester.pid
    ) {
      await turn.reply(this.#requester.inbox, totalCodec.encode({ kind: "total", value: total }));
    } else throw new HandlerError("Unexpected counter message");
  }
}
export class Requester {
  readonly #counter: behavior.Binding;
  constructor(counter: behavior.Binding) {
    this.#counter = counter;
  }
  async handle(turn: behavior.Callback): Promise<void> {
    const { kind, origin, body, correlation } = turn.input;
    const message = requesterCodec.decode(body);
    if (kind === "cast" && message.kind === "start") {
      if ((await turn.get(requestKey)) !== undefined) throw new HandlerError("Already started");
      const id = await turn.call(
        this.#counter.inbox,
        this.#counter.pid,
        counterCodec.encode({ kind: "read" }),
      );
      await turn.put(requestKey, u64Codec.encode(id));
    } else if (
      kind === "reply" &&
      message.kind === "total" &&
      origin?.kind === "actor" &&
      origin.pid === this.#counter.pid
    ) {
      const saved = await turn.get(requestKey);
      if (saved === undefined || u64Codec.decode(saved) !== correlation)
        throw new HandlerError("Unexpected counter correlation");
      await turn.put(observedKey, u64Codec.encode(message.value));
    } else throw new HandlerError("Unexpected requester message");
  }
}
