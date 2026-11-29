defmodule Transit.SdkExamples.CounterMain do
  alias Transit.Client
  alias Transit.Station.Sdk.{Behavior, Catalog}
  alias Transit.SdkExamples.{Counter, Requester, TableService}

  def main(args \\ System.argv())
  def main([path, role]), do: run(path, role, 1)
  def main([path, role, "--commits", count]), do: run(path, role, String.to_integer(count))

  defp run(path, role, count) when count > 0 do
    cfg =
      File.open!(path, [:read, :binary], fn file ->
        bytes = IO.binread(file, 262_145)
        true = is_binary(bytes) and byte_size(bytes) <= 262_144
        :json.decode(bytes)
      end)

    {:ok, binding} = Behavior.restore(IO.iodata_to_binary(:json.encode(cfg["binding"])))
    {:ok, peer} = Behavior.restore(IO.iodata_to_binary(:json.encode(cfg["peer_binding"])))
    connection = Behavior.connection(binding)
    {:ok, config} = Client.config(cfg["url"], :native_v1)

    {:ok, identity} =
      Client.credential(
        connection.scope.resource.realm,
        Behavior.principal(binding),
        cfg["seed_file"]
      )

    {:ok, client} = Catalog.open(config, identity, connection)

    try do
      {:ok, session} = Behavior.bind(client, binding)
      {:ok, :ok} = Behavior.bootstrap(session)

      handler =
        case role do
          "service" -> &Counter.handle(&1, peer)
          "requester" -> &Requester.handle(&1, peer)
          "table" -> &TableService.handle(&1, binding)
        end

      advance(session, handler, count)
    after
      Catalog.close(client)
    end
  end

  defp advance(_, _, 0), do: :ok

  defp advance(session, handler, count) do
    case Behavior.step(session, :block_input, handler) do
      {:ok, :committed} ->
        {:ok, %{completed: done}} = Behavior.progress(session)
        IO.puts(:json.encode(%{completed: done}))
        advance(session, handler, count - 1)

      {:ok, :idle} ->
        Process.sleep(20)
        advance(session, handler, count)

      {:ok, :recovering} ->
        advance(session, handler, count)

      _ ->
        raise "Inspect the original signed binding to resolve this turn"
    end
  end
end
