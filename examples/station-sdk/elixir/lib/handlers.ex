defmodule Transit.SdkExamples.Counter do
  alias Transit.SdkExamples.{Add, CounterCodec, Read, ReplyCodec, Total, U64Codec}
  alias Transit.Station.Sdk.Behavior

  def handle(turn, requester) do
    %{kind: kind, body: body, origin: origin} = Behavior.input(turn)
    {:ok, message} = CounterCodec.decode(body)
    {:ok, previous} = Behavior.get(turn, "total")
    {:ok, total} = if previous, do: U64Codec.decode(previous), else: {:ok, 0}
    pid = Behavior.pid(requester)

    case {kind, message, origin} do
      {:cast, %Add{value: amount}, _} ->
        {:ok, next} = U64Codec.encode(total + amount)
        Behavior.put(turn, "total", next)

      {:call, %Read{}, {:actor, %{pid: ^pid}}} ->
        {:ok, reply} = ReplyCodec.encode(%Total{value: total})
        Behavior.reply(turn, requester, reply)
    end
  end
end

defmodule Transit.SdkExamples.Requester do
  alias Transit.SdkExamples.{CounterCodec, Read, RequesterCodec, Start, Total, U64Codec}
  alias Transit.Station.Sdk.Behavior

  def handle(turn, counter) do
    %{kind: kind, body: body, origin: origin, correlation: correlation} = Behavior.input(turn)
    {:ok, message} = RequesterCodec.decode(body)
    pid = Behavior.pid(counter)

    case {kind, message, origin} do
      {:cast, %Start{}, _} ->
        {:ok, nil} = Behavior.get(turn, "request")
        {:ok, read} = CounterCodec.encode(%Read{})
        {:ok, id} = Behavior.call(turn, counter, read)
        {:ok, saved} = U64Codec.encode(id)
        Behavior.put(turn, "request", saved)

      {:reply, %Total{value: total}, {:actor, %{pid: ^pid}}} ->
        {:ok, saved} = Behavior.get(turn, "request")
        {:ok, ^correlation} = U64Codec.decode(saved)
        {:ok, observed} = U64Codec.encode(total)
        Behavior.put(turn, "observed", observed)
    end
  end
end

defmodule Transit.SdkExamples.TableService do
  alias Transit.SdkExamples.{Delete, Insert, QueryServiceCodec, Update}
  alias Transit.Station.Sdk.Behavior

  def handle(turn, binding) do
    %{kind: :cast, body: body} = Behavior.input(turn)
    {:ok, change} = QueryServiceCodec.decode(body)
    name = "\"" <> String.replace(Behavior.table_name(binding), "\"", "\"\"") <> "\""

    {sql, params} =
      case change do
        %Insert{key: k, value: v} -> {"INSERT INTO #{name} (id, value) VALUES ($1, $2)", [k, v]}
        %Update{key: k, value: v} -> {"UPDATE #{name} SET value = $2 WHERE id = $1", [k, v]}
        %Delete{key: k} -> {"DELETE FROM #{name} WHERE id = $1", [k]}
      end

    Behavior.table(
      turn,
      sql,
      Enum.map(params, fn
        nil -> nil
        v -> {:int64, {:signed, v}}
      end)
    )
  end
end
