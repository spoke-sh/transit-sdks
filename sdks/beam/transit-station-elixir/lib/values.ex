defmodule Transit.Station.Sdk.ReadVersion do
  @enforce_keys [:pid, :input, :index]
  defstruct [:pid, :input, :index]
  @type t :: %__MODULE__{}
end
