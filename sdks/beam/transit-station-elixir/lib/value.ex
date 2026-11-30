defmodule Transit.Station.Sdk.Value do
  @moduledoc false
  alias Transit.Client
  alias Transit.Station.Sdk, as: S

  def optional(nil), do: :undefined
  def optional(v), do: v
  def native(%S.ReadVersion{} = v), do: {:transit_read_version, v.pid, v.input, v.index}

  def convert({:transit_read_version, pid, input, index}),
    do: %S.ReadVersion{pid: pid, input: input, index: index}

  def convert(:undefined), do: nil
  def convert(v), do: Client.convert(v)
end
