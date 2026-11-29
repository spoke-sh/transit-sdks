defmodule Transit.Station.Sdk.Document do
  alias Transit.Station.Sdk.Catalog
  alias Transit.Client

  def prepare(id, epoch, base, change, byte_limit \\ 65_536, override \\ nil) do
    case :transit_document.prepare(id, epoch, base, change, byte_limit, Catalog.native(override)) do
      {:ok, prepared} -> {:ok, prepared}
      error -> Client.convert(error)
    end
  end

  def document(head), do: :transit_document.document(head)
  def revision(head), do: :transit_document.revision(head)
  def deleted_revision(head), do: Catalog.convert(:transit_document.deleted_revision(head))
  def accepted(head), do: Catalog.convert(:transit_document.accepted(head))
end
