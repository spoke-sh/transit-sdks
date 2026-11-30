defmodule Transit.Station.Sdk.Http.Request do
  @enforce_keys [:method, :target]
  @derive {Inspect, only: [:method]}
  defstruct [:method, :target, headers: []]
end

defmodule Transit.Station.Sdk.Http.Prepared do
  @enforce_keys [:resource, :namespace, :reference, :metadata, :body]
  @derive {Inspect, only: [:resource, :namespace]}
  defstruct [:resource, :namespace, :reference, :metadata, :body]
end

defmodule Transit.Station.Sdk.Http.Outcome do
  @enforce_keys [:phase, :resource, :exchange, :effect, :attempt]
  defstruct [:phase, :resource, :exchange, :effect, :attempt, :status, :reference, :diagnostic]
end

defmodule Transit.Station.Sdk.Http.Rejected do
  @enforce_keys [:reason]
  defstruct [:reason, :diagnostic]
end

defmodule Transit.Station.Sdk.Http.Released do
  @enforce_keys [:resource, :exchange]
  defstruct [:resource, :exchange]
end

defmodule Transit.Station.Sdk.Http do
  alias Transit.Client
  alias Transit.Station.Sdk.Value
  alias __MODULE__.{Request, Prepared, Outcome, Rejected, Released}

  def literal(value), do: {:literal, value}
  def variable(name, value), do: {:variable, name, value}
  def secret(binding, version), do: {:secret, binding, version}

  def prepare(resource, namespace, %Request{} = request, body, options) do
    with :ok <- Transit.Station.Sdk.compatible() do
      result(
        :transit_http.prepare(
          Client.native(resource),
          namespace,
          {:transit_http_request, request.method, request.target, request.headers},
          body,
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
      result(:transit_http.decode_reply(realm, bytes, Value.optional(native_host)))
    end
  end

  defp result({:ok, value}), do: {:ok, convert(value)}
  defp result(error), do: Client.convert(error)

  @doc false
  def convert({:transit_http_prepared, resource, namespace, reference, metadata, body}),
    do: %Prepared{
      resource: Client.convert(resource),
      namespace: namespace,
      reference: reference,
      metadata: metadata,
      body: body
    }

  def convert(
        {:transit_http_outcome, phase, resource, exchange, effect, attempt, status, reference,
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

  def convert({:transit_http_rejected, reason, diagnostic}),
    do: %Rejected{reason: reason, diagnostic: diagnostic}

  def convert({:transit_http_released, resource, exchange}),
    do: %Released{resource: Client.convert(resource), exchange: exchange}
end
