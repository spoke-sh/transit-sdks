defmodule Transit.Station.Sdk.Codec do
  @callback type_id() :: binary()
  @callback version() :: pos_integer()
  @callback max_encoded_bytes() :: pos_integer()
  @callback encode(term()) :: {:ok, binary()} | {:error, term()}
  @callback decode(binary()) :: {:ok, term()} | {:error, term()}
end
