defmodule ElixirCaptureAdapter do
  alias Transit.Client
  alias Transit.Station.Sdk.{Capture, Grpc, Http}
  defdelegate restore(bytes), to: Capture
  defdelegate protocol(declaration), to: Capture
  defdelegate max_members(declaration), to: Capture
  defdelegate request(declaration, route, trust, prepared), to: Capture
  defdelegate create(client, declaration), to: Capture
  defdelegate configure_attempts(client, declaration, limit), to: Capture
  defdelegate followup(client, parent, reason, child), to: Capture

  def prepare_member(client, request, ordinal),
    do: result(Capture.prepare_member(client, request, ordinal))

  defdelegate reference(declaration, chain), to: Capture
  defdelegate save_reference(reference), to: Capture
  defdelegate restore_reference(saved), to: Capture
  def open(client, ref, policy), do: result(Capture.open(client, ref, policy))
  defdelegate coverage(reader), to: Capture
  def read(reader), do: result(Capture.read(reader))
  defdelegate close(reader), to: Capture

  def prepare(
        resource,
        namespace,
        {:transit_grpc_request, {:transit_grpc_method, path, shape, digest}, headers},
        messages,
        options
      ) do
    request = %Grpc.Request{
      method: %Grpc.Method{path: path, shape: shape, descriptor_digest: digest},
      metadata: headers
    }

    Grpc.prepare(Client.convert(resource), namespace, request, messages, Map.to_list(options))
  end

  def prepare(resource, namespace, {:transit_http_request, method, target, headers}, body, options) do
    request = %Http.Request{method: method, target: target, headers: headers}
    Http.prepare(Client.convert(resource), namespace, request, body, Map.to_list(options))
  end

  defp result({:error, %Client.Error{} = e}),
    do:
      {:error,
       {:transit_error, e.kind, e.phase, e.status || :undefined, e.code || :undefined,
        e.diagnostic || :undefined, e.diagnostic_invalid}}

  defp result(value), do: value
end
