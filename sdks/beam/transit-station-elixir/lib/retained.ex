defmodule Transit.Station.Sdk.Retained do
  @moduledoc "Signed reads and recoverable cancellation for a retained query result."
  alias Transit.Client
  alias Transit.Station.Sdk.Catalog

  def open(config, credential, connection, result_url) do
    with :ok <- Transit.Station.Sdk.compatible() do
      result(
        :transit_retained.open(
          Client.native(config),
          Client.native(credential),
          Catalog.native(connection),
          result_url
        )
      )
    end
  end

  def reference(saved, database, schema, object, kind),
    do: result(:transit_retained.reference(saved, database, schema, object, kind))

  def initial, do: :transit_retained.initial()

  def prepare_read(client, reference, cursor),
    do: result(:transit_retained.prepare_read(client, reference, cursor))

  def prepare_read_pair(client, first, second, cursor),
    do: result(:transit_retained.prepare_read_pair(client, first, second, cursor))

  def prepare_status(client, references),
    do: result(:transit_retained.prepare_status(client, references))

  def prepare_revision(client, queue, source, sql, parameters, operations),
    do:
      result(
        :transit_retained.prepare_revision(client, queue, source, sql, parameters, operations)
      )

  def publish_revision(client, saved),
    do: result(:transit_retained.publish_revision(client, saved))

  def prepare_cancel(client, reference),
    do: result(:transit_retained.prepare_cancel(client, reference))

  def send(client, signed), do: result(:transit_retained.send(client, signed))
  def close(client), do: result(:transit_retained.close(client))
  defp result({:ok, value}), do: {:ok, value}
  defp result(other), do: Client.convert(other)
end
