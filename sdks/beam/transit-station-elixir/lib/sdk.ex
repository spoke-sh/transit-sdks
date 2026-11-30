defmodule Transit.Station.Sdk do
  @doc false
  def compatible do
    :application.load(:transit_station_sdk)

    case :application.get_key(:transit_station_sdk, :vsn) do
      {:ok, ~c"0.0.1"} ->
        :ok

      _ ->
        {:error, %Transit.Client.Error{kind: :incompatible_native, phase: :station_sdk_version}}
    end
  end
end
