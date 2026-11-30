import { IncompatibleNative, UnsupportedCapability } from "@transit/client";
import { Port, record } from "@transit/client/internal";
import { validation } from "./validation.ts";
import contract from "./contract.json" with { type: "json" };
import type {
  DocumentCodecAction,
  DocumentCodecResult,
  HttpCodecAction,
  HttpCodecResult,
  GrpcCodecAction,
  GrpcCodecResult,
  UnifiedQueryCodecAction,
  UnifiedQueryCodecResult,
  UnifiedQueryAction,
  UnifiedQueryResult,
  UnifiedQueryConfig,
  BehaviorAction,
  BehaviorResult,
  CatalogAction,
  CatalogResult,
  CatalogConfig,
  CaptureAction,
  CaptureResult,
  ReplayAction,
  ReplayResult,
  LogicalCodecAction,
  LogicalCodecResult,
} from "./wire.ts";

async function openPort(config: object, override?: string): Promise<Port> {
  let executable = override;
  if (!executable) {
    try {
      const native = await import("@transit/native-station");
      if (native.version !== "0.0.1") throw new Error();
      executable = native.hostPath;
    } catch {
      throw new IncompatibleNative(
        "Install the matching @transit/native-station artifact or supply nativeHost",
      );
    }
  }
  const requestValidator = validation.HostRequest;
  if (!requestValidator) throw new IncompatibleNative("Missing generated Station schema");
  const port = await Port.open(
    executable,
    config,
    requestValidator,
    "catalog_client" in config ? contract.limits.catalog_line_bytes : undefined,
  );
  try {
    const hello = record(
      await port.request(
        { hello: { definition: contract.definition } },
        { phase: "hello", validator: validation.HostIdentity },
      ),
    );
    if (
      hello.definition !== contract.definition ||
      hello.host_version !== 1 ||
      hello.station_version !== 1 ||
      hello.transit_version !== 1
    ) {
      throw new IncompatibleNative("Native Station protocol version mismatch");
    }
    return port;
  } catch (error) {
    await port.close();
    throw error;
  }
}
export class Bridge {
  readonly port: Port;
  private constructor(port: Port) {
    this.port = port;
  }
  static async local(nativeHost?: string): Promise<Bridge> {
    return new Bridge(await openPort({ local_codec: true }, nativeHost));
  }
  async documentCodec(action: DocumentCodecAction): Promise<DocumentCodecResult> {
    return (await this.port.request(
      { document_codec: action },
      { phase: "document-codec", validator: validation.DocumentCodecResult },
    )) as DocumentCodecResult;
  }
  async unifiedCodec(action: UnifiedQueryCodecAction): Promise<UnifiedQueryCodecResult> {
    return (await this.port.request(
      { unified_query_codec: action },
      { phase: "unified-query-codec", validator: validation.UnifiedQueryCodecResult },
    )) as UnifiedQueryCodecResult;
  }
  async logicalCodec(action: LogicalCodecAction): Promise<LogicalCodecResult> {
    return (await this.port.request(
      { logical_codec: action },
      { phase: "logical-codec", validator: validation.LogicalCodecResult },
    )) as LogicalCodecResult;
  }
  async httpCodec(action: HttpCodecAction): Promise<HttpCodecResult> {
    return (await this.port.request(
      { http_codec: action },
      { phase: "http-codec", validator: validation.HttpCodecResult },
    )) as HttpCodecResult;
  }
  async grpcCodec(action: GrpcCodecAction): Promise<GrpcCodecResult> {
    return (await this.port.request(
      { grpc_codec: action },
      { phase: "grpc-codec", validator: validation.GrpcCodecResult },
    )) as GrpcCodecResult;
  }
  close(): Promise<void> {
    return this.port.close();
  }
}

/** A query caller owns no behavior activation. Generated schemas validate both directions. */
export class QueryBridge {
  readonly port: Port;
  private constructor(port: Port) {
    this.port = port;
  }
  static async open(
    url: string,
    seedFile: string,
    config: UnifiedQueryConfig,
    nativeHost?: string,
  ): Promise<QueryBridge> {
    const port = await openPort({ url, seed_file: seedFile, query_client: config }, nativeHost);
    try {
      const bridge = new QueryBridge(port);
      if (config.connection) {
        const value = await bridge.call({ capabilities: {} });
        if (
          !("capabilities" in value) ||
          value.capabilities.version !== 1 ||
          !value.capabilities.kv ||
          !value.capabilities.table ||
          !value.capabilities.document
        )
          throw new UnsupportedCapability("Native query caller lacks v1 capabilities");
      } else if (config.relational) {
        const value = await bridge.call({ relational: { capabilities: {} } });
        if (
          !("relational" in value) ||
          !("capabilities" in value.relational) ||
          !value.relational.capabilities.interactive ||
          value.relational.capabilities.page_rows !== 1 ||
          value.relational.capabilities.consistency !== "independent_table_snapshots"
        )
          throw new UnsupportedCapability(
            "Native caller lacks interactive relational capabilities",
          );
      }
      return bridge;
    } catch (error) {
      await port.close();
      throw error;
    }
  }
  async call(
    action: UnifiedQueryAction,
    mutation = "submit" in action,
  ): Promise<UnifiedQueryResult> {
    return (await this.port.request(
      { unified_query: action },
      {
        phase: "unified-query",
        mutation,
        validator: validation.UnifiedQueryResult,
      },
    )) as UnifiedQueryResult;
  }
  close(): Promise<void> {
    return this.port.close();
  }
}

/** Explicit catalog caller; shared schemas validate its port boundary. */
export class CatalogBridge {
  readonly #port: Port;
  private constructor(port: Port) {
    this.#port = port;
  }
  static async open(
    url: string,
    seedFile: string,
    config: CatalogConfig,
    nativeHost?: string,
  ): Promise<CatalogBridge> {
    const port = await openPort({ url, seed_file: seedFile, catalog_client: config }, nativeHost);
    try {
      const bridge = new CatalogBridge(port);
      const result = await bridge.call({ catalog: { capabilities: {} } });
      if (!("catalog" in result) || !("capabilities" in result.catalog))
        throw new IncompatibleNative("Expected catalog capabilities");
      const caps = result.catalog.capabilities;
      if (
        caps.version !== 1 ||
        caps.definition !== contract.definition ||
        caps.max_columns !== 128 ||
        caps.max_rows !== 1024 ||
        caps.max_intent_bytes !== contract.limits.catalog_intent_bytes ||
        caps.max_action_bytes !== contract.limits.catalog_action_bytes ||
        caps.metadata_page_entries !== 8 ||
        caps.resident_intents !== 1
      )
        throw new UnsupportedCapability("Native catalog client lacks the direct lifecycle profile");
      return bridge;
    } catch (error) {
      await port.close();
      throw error;
    }
  }
  async call(action: CatalogAction): Promise<CatalogResult> {
    return (await this.#port.request(
      { catalog: action },
      {
        phase: "catalog",
        mutation: catalogMutation(action),
        validator: validation.CatalogResult,
      },
    )) as CatalogResult;
  }
  async behavior(action: BehaviorAction): Promise<BehaviorResult> {
    return (await this.#port.request(
      { behavior: action },
      {
        phase: "behavior",
        mutation:
          "open" in action ||
          "finish" in action ||
          "fail" in action ||
          "bootstrap" in action ||
          "retry_blocked" in action ||
          "release_input" in action,
        validator: validation.BehaviorResult,
      },
    )) as BehaviorResult;
  }
  async capture(action: CaptureAction): Promise<CaptureResult> {
    return (await this.#port.request(
      { capture: action },
      {
        phase: "capture",
        mutation: !("preparation_failure" in action),
        validator: validation.CaptureResult,
      },
    )) as CaptureResult;
  }
  async replay(action: ReplayAction): Promise<ReplayResult> {
    return (await this.#port.request(
      { replay: action },
      { phase: "replay", validator: validation.ReplayResult },
    )) as ReplayResult;
  }
  close(): Promise<void> {
    return this.#port.close();
  }
}

// A lost host response cannot reveal whether its direct mutation was attempted.
// A returned native diagnostic can establish that a particular attempt never
// dispatched; Port preserves that status instead of replacing it with this flag.
function catalogMutation(action: CatalogAction): boolean {
  if ("stage" in action || "admit" in action) return true;
  if ("operation" in action) return action.operation.command !== "inspect";
  if ("retention" in action) return "acquire" in action.retention || "release" in action.retention;
  if ("history" in action)
    return (
      "select" in action.history ||
      "acquire" in action.history ||
      "advance" in action.history ||
      "abandon" in action.history ||
      "release" in action.history
    );
  if ("dependencies" in action)
    return (
      "operation" in action.dependencies && action.dependencies.operation.command !== "inspect"
    );
  if ("documents" in action) {
    const document = action.documents;
    if ("admit" in document) return true;
    if ("operation" in document) return document.operation.command !== "inspect";
    if ("data" in document) return "apply" in document.data;
    if ("source" in document) {
      // Reading source bytes also charges the original owner's durable budget.
      const source = document.source;
      return !("inspect" in source || "list" in source || "attached" in source);
    }
  }
  if ("administration" in action)
    return (
      "namespace_operation" in action.administration &&
      action.administration.namespace_operation.command !== "inspect"
    );
  return false;
}
