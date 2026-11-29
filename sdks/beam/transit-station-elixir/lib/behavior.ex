defmodule Transit.Station.Sdk.Behavior do
  @moduledoc "A signed actor binding and callbacks over a Catalog client."
  alias Transit.Client
  alias Transit.Station.Sdk.Catalog

  def restore(bytes), do: result(:transit_behavior.restore(bytes))
  def save(binding), do: :transit_behavior.save(binding)
  def connection(binding), do: Catalog.convert(:transit_behavior.connection(binding))
  def principal(binding), do: :transit_behavior.principal(binding)
  def pid(binding), do: :transit_behavior.pid(binding)
  def table_name(binding), do: :transit_behavior.table_name(binding)
  def bind(client, binding), do: result(:transit_catalog.bind_behavior(client, binding))
  def bootstrap(session), do: result(:transit_behavior.bootstrap(session))
  def retry_blocked(session), do: result(:transit_behavior.retry_blocked(session))

  def progress(session) do
    with {:ok, progress} <- result(:transit_behavior.progress(session)) do
      {:ok,
       Map.update!(progress, :pending, fn
         :undefined -> nil
         op -> Map.update!(op, :scope, &Catalog.convert/1)
       end)}
    end
  end

  def release_input(session, claim) do
    with {:ok, pos} <- result(:transit_behavior.release_input(session, claim)),
         do: {:ok, Catalog.convert(pos)}
  end

  def step(session, failure \\ :block_input, handler) when is_function(handler, 1),
    do: result(:transit_behavior.step(session, failure, handler))

  def input(turn), do: :transit_behavior.input(turn)
  def get(turn, key), do: optional(:transit_behavior.get(turn, key))
  def put(turn, key, bytes), do: result(:transit_behavior.put(turn, key, bytes))
  def delete(turn, key), do: result(:transit_behavior.delete(turn, key))
  def journal(turn, bytes), do: result(:transit_behavior.journal(turn, bytes))
  def emit(turn, bytes), do: result(:transit_behavior.emit(turn, bytes))

  def read_table(turn, key) do
    with {:ok, row} <- optional(:transit_behavior.read_table(turn, Catalog.native(key))) do
      {:ok, if(row, do: Enum.map(row, fn {f, c} -> {Catalog.convert(f), Catalog.convert(c)} end))}
    end
  end

  def table(turn, sql, parameters \\ []),
    do: result(:transit_behavior.table(turn, sql, Catalog.native(parameters)))

  def document_head(turn, id), do: optional(:transit_behavior.document_head(turn, id))

  def change_document(turn, id, epoch, base, change, bound \\ 65_536),
    do: result(:transit_behavior.change_document(turn, id, epoch, base, change, bound))

  def write_document(turn, prepared), do: result(:transit_behavior.write_document(turn, prepared))
  def delete_document(turn, head), do: result(:transit_behavior.delete_document(turn, head))

  def freeze_request(turn, declaration),
    do: result(:transit_behavior.freeze_request(turn, declaration))

  def complete_preparation(turn, declaration),
    do: result(:transit_behavior.complete_preparation(turn, declaration))

  def complete_caller(turn, declaration),
    do: result(:transit_behavior.complete_caller(turn, declaration))

  def cast(turn, peer, bytes), do: result(:transit_behavior.cast(turn, peer, bytes))

  def call(turn, peer, bytes, deadline \\ nil, observer \\ nil),
    do:
      result(
        :transit_behavior.call(
          turn,
          peer,
          bytes,
          Catalog.native(deadline),
          Catalog.native(observer)
        )
      )

  def reply(turn, peer, bytes), do: result(:transit_behavior.reply(turn, peer, bytes))
  def waiting(turn, correlation), do: optional(:transit_behavior.waiting(turn, correlation))
  def cancel_wait(turn, correlation), do: result(:transit_behavior.cancel_wait(turn, correlation))

  defp optional({:ok, :undefined}), do: {:ok, nil}
  defp optional(other), do: result(other)

  defp result({:uncertain, binding, claim, error}),
    do: {:uncertain, binding, Catalog.convert(claim), Client.convert(error)}

  defp result({:ok, value}), do: {:ok, value}
  defp result(error), do: Client.convert(error)
end
