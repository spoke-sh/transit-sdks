defmodule RetainedAdapter do
  alias Transit.Client
  alias Transit.Station.Sdk.{Catalog, Retained}

  def open(config, credential, connection, url),
    do: Retained.open(Client.convert(config), Client.convert(credential), Catalog.convert(connection), url)

  defdelegate reference(saved, database, schema, object, kind), to: Retained
  defdelegate initial(), to: Retained
  defdelegate prepare_read(client, ref, cursor), to: Retained
  defdelegate prepare_read_pair(client, first, second, cursor), to: Retained
  defdelegate prepare_status(client, refs), to: Retained
  defdelegate prepare_revision(client, queue, source, sql, parameters, operations), to: Retained
  defdelegate publish_revision(client, saved), to: Retained
  defdelegate prepare_cancel(client, ref), to: Retained
  defdelegate send(client, saved), to: Retained
  defdelegate close(client), to: Retained
end
