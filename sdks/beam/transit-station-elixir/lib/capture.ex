defmodule Transit.Station.Sdk.Capture do
  @moduledoc "Recorded requests and authorized reads of a sealed Exchange transcript."
  alias Transit.Client
  alias Transit.Station.Sdk.{Grpc, Http}

  def restore(saved), do: result(:transit_capture.restore(saved))
  defdelegate save(declaration), to: :transit_capture
  defdelegate protocol(declaration), to: :transit_capture
  defdelegate max_members(declaration), to: :transit_capture

  def request(declaration, route, trust, %Grpc.Prepared{} = p) do
    prepared =
      {:transit_grpc_prepared, Client.native(p.resource), p.namespace, p.reference, p.metadata,
       p.batch}

    result(:transit_capture.request(declaration, route, trust || :undefined, prepared))
  end

  def request(declaration, route, trust, %Http.Prepared{} = p) do
    prepared =
      {:transit_http_prepared, Client.native(p.resource), p.namespace, p.reference, p.metadata,
       p.body}

    result(:transit_capture.request(declaration, route, trust || :undefined, prepared))
  end

  def preparation_failure(client, declaration),
    do: result(:transit_capture.preparation_failure(client, declaration))

  def create(client, declaration), do: result(:transit_capture.create(client, declaration))

  def configure_attempts(client, original, limit),
    do: result(:transit_capture.configure_attempts(client, original, limit))

  def followup(client, parent, reason, child),
    do: result(:transit_capture.followup(client, parent, reason, child))

  def abandon(client, declaration), do: result(:transit_capture.abandon(client, declaration))
  def retire(client, declaration), do: result(:transit_capture.retire(client, declaration))

  def prepare_member(client, request, ordinal),
    do: result(:transit_capture.prepare_member(client, request, ordinal))

  def reference(declaration, chain), do: result(:transit_capture.reference(declaration, chain))
  defdelegate save_reference(reference), to: :transit_capture
  def restore_reference(saved), do: result(:transit_capture.restore_reference(saved))

  def open(client, reference, policy \\ :captured),
    do: result(:transit_capture.open(client, reference, policy))

  defdelegate coverage(reader), to: :transit_capture
  def read(reader), do: result(:transit_capture.read(reader))
  def close(reader), do: result(:transit_capture.close(reader))
  defp result({:preparation_refused, failure}), do: {:preparation_refused, failure}
  defp result({:ok, value}), do: {:ok, value}
  defp result({:uncertain, original, error}), do: {:uncertain, original, Client.convert(error)}
  defp result(error), do: Client.convert(error)
end
