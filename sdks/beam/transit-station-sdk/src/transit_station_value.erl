-module(transit_station_value).
-include("transit_station_sdk.hrl").
-export([version/1, digest/1, enum/2]).
version(#{<<"pid">> := P, <<"input">> := I, <<"index">> := X}) -> #transit_read_version{pid = P, input = I, index = X}.
digest(Value) when is_list(Value), length(Value) =:= 32 -> list_to_binary([transit_sdk_value:integer(X, 0, 255) || X <- Value]);
digest(_) -> transit_sdk_value:fail(incompatible_native, digest).
enum(Value, Choices) -> case lists:member(Value, Choices) of true -> atom_to_binary(Value, utf8); false -> transit_sdk_value:fail(invalid_argument, enum) end.
