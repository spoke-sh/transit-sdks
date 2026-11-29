defmodule ElixirBehaviorAdapter do
  alias Transit.Client
  alias Transit.Station.Sdk.{Behavior, Catalog, Document}

  def open(config, credential, connection),
    do:
      Catalog.open(
        Client.convert(config),
        Client.convert(credential),
        Catalog.convert(connection)
      )

  defdelegate close(client), to: Catalog
  defdelegate restore(saved), to: Behavior
  defdelegate save(binding), to: Behavior
  def connection(binding), do: Catalog.native(Behavior.connection(binding))
  defdelegate principal(binding), to: Behavior
  defdelegate table_name(binding), to: Behavior
  defdelegate bind(client, binding), to: Behavior
  defdelegate progress(session), to: Behavior
  def step(session, failure, handler), do: result(Behavior.step(session, failure, handler))
  defdelegate input(turn), to: Behavior
  defdelegate release_input(session, claim), to: Behavior
  def put(turn, key, value), do: result(Behavior.put(turn, key, value))
  def get(turn, key), do: result(Behavior.get(turn, key))
  def read_table(turn, key), do: result(Behavior.read_table(turn, Catalog.convert(key)))
  defdelegate table(turn, sql, parameters), to: Behavior
  defdelegate freeze_request(turn, declaration), to: Behavior
  defdelegate complete_caller(turn, declaration), to: Behavior
  defdelegate complete_preparation(turn, declaration), to: Behavior
  defdelegate emit(turn, value), to: Behavior
  defdelegate journal(turn, value), to: Behavior
  def document_head(turn, id), do: result(Behavior.document_head(turn, id))
  defdelegate change_document(turn, id, epoch, base, change, bound), to: Behavior
  defdelegate write_document(turn, prepared), to: Behavior
  defdelegate delete_document(turn, head), to: Behavior
  defdelegate prepare(id, epoch, base, change, bound), to: Document
  defdelegate document(head), to: Document
  defdelegate revision(head), to: Document
  def deleted_revision(head), do: Document.deleted_revision(head) || :undefined

  defp result({:ok, nil}), do: {:ok, :undefined}
  defp result({:ok, rows}) when is_list(rows), do: {:ok, Catalog.native(rows)}

  defp result({:uncertain, original, claim, error}),
    do: {:uncertain, original, claim, native_error(error)}

  defp result({:error, error}), do: {:error, native_error(error)}
  defp result(value), do: value

  defp native_error(%Client.Error{} = e),
    do:
      {:transit_error, e.kind, e.phase, e.status || :undefined, e.code || :undefined,
       e.diagnostic || :undefined, e.diagnostic_invalid}
end
