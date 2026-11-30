defmodule Transit.Station.Sdk.Grpc.Method do
  @enforce_keys [:path, :shape, :descriptor_digest]
  defstruct [:path, :shape, :descriptor_digest]
end

defmodule Transit.Station.Sdk.Grpc.Request do
  @enforce_keys [:method]
  @derive {Inspect, only: [:method]}
  defstruct [:method, metadata: []]
end

defmodule Transit.Station.Sdk.Grpc.Prepared do
  @enforce_keys [:resource, :namespace, :reference, :metadata, :batch]
  @derive {Inspect, only: [:resource, :namespace]}
  defstruct [:resource, :namespace, :reference, :metadata, :batch]
end

defmodule Transit.Station.Sdk.Grpc.Outcome do
  @enforce_keys [:phase, :resource, :exchange, :effect, :attempt]
  defstruct [:phase, :resource, :exchange, :effect, :attempt, :status, :reference, :diagnostic]
end

defmodule Transit.Station.Sdk.Grpc.Rejected do
  @enforce_keys [:reason]
  defstruct [:reason, :diagnostic]
end

defmodule Transit.Station.Sdk.Grpc.Released do
  @enforce_keys [:resource, :exchange]
  defstruct [:resource, :exchange]
end

defmodule Transit.Station.Sdk.Grpc do
  alias Transit.Client
  alias Transit.Station.Sdk.Value
  alias __MODULE__.{Method, Request, Prepared, Outcome, Rejected, Released}

  def literal(value), do: {:literal, value}
  def secret(binding, version), do: {:secret, binding, version}

  def method(descriptor, path, native_host \\ nil) do
    with :ok <- Transit.Station.Sdk.compatible() do
      result(:transit_grpc.method(descriptor, path, Value.optional(native_host)))
    end
  end

  def prepare(
        resource,
        namespace,
        %Request{method: %Method{} = method} = request,
        messages,
        options
      ) do
    with :ok <- Transit.Station.Sdk.compatible() do
      result(
        :transit_grpc.prepare(
          Client.native(resource),
          namespace,
          {:transit_grpc_request,
           {:transit_grpc_method, method.path, method.shape, method.descriptor_digest},
           request.metadata},
          messages,
          Map.new(
            Keyword.take(options, [:endpoint_revision, :reconcile_before_ms, :max_attempts])
          ),
          Value.optional(Keyword.get(options, :native_host))
        )
      )
    end
  end

  def decode_reply(realm, bytes, native_host \\ nil) do
    with :ok <- Transit.Station.Sdk.compatible() do
      result(:transit_grpc.decode_reply(realm, bytes, Value.optional(native_host)))
    end
  end

  defp result({:ok, value}), do: {:ok, convert(value)}
  defp result(error), do: Client.convert(error)

  def convert({:transit_grpc_method, path, shape, digest}),
    do: %Method{path: path, shape: shape, descriptor_digest: digest}

  @doc false
  def convert({:transit_grpc_prepared, resource, namespace, reference, metadata, batch}),
    do: %Prepared{
      resource: Client.convert(resource),
      namespace: namespace,
      reference: reference,
      metadata: metadata,
      batch: batch
    }

  def convert(
        {:transit_grpc_outcome, phase, resource, exchange, effect, attempt, status, reference,
         diagnostic}
      ),
      do: %Outcome{
        phase: phase,
        resource: Client.convert(resource),
        exchange: exchange,
        effect: effect,
        attempt: attempt,
        status: Value.convert(status),
        reference: Value.convert(reference),
        diagnostic: diagnostic
      }

  def convert({:transit_grpc_rejected, reason, diagnostic}),
    do: %Rejected{reason: reason, diagnostic: diagnostic}

  def convert({:transit_grpc_released, resource, exchange}),
    do: %Released{resource: Client.convert(resource), exchange: exchange}
end
