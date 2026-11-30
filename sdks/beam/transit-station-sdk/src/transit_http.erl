%% Public owned HTTP values; shared Zig owns encoding, publication and replay.
-module(transit_http).
-include("transit_station_sdk.hrl").
-export([prepare/5, prepare/6, decode_reply/2, decode_reply/3]).
-export_type([piece/0]).
-type piece() :: {literal, binary()} | {variable, binary(), binary()} | {secret, binary(), pos_integer()}.
prepare(Resource, Namespace, Request, Body, Options) -> prepare(Resource, Namespace, Request, Body, Options, undefined).
prepare(#transit_resource{realm = Realm, resource = Resource} = Ref, Namespace, #transit_http_request{method = Method, target = Target, headers = Headers}, Body, Options, Override) ->
    transit_sdk_value:protect(fun() ->
        transit_sdk_value:counter(Realm), transit_sdk_value:counter(Resource), positive(Namespace),
        Bytes = transit_sdk_value:bytes(Body, 65536),
        true = lists:member(Method, [get, head, post, put, patch, delete, options]),
        true = is_list(Headers) andalso length(Headers) =< 64,
        Request = #{<<"method">> => string:uppercase(atom_to_binary(Method, utf8)), <<"target">> => pieces(Target),
            <<"headers">> => [#{<<"name">> => transit_sdk_value:text(Name, 8192), <<"value">> => pieces(Value)} || {Name, Value} <- Headers]},
        true = length(maps:get(<<"headers">>, Request)) =:= length(Headers),
        Revision = positive(maps:get(endpoint_revision, Options)), Deadline = transit_sdk_value:counter(maps:get(reconcile_before_ms, Options)),
        Attempts = transit_sdk_value:integer(maps:get(max_attempts, Options, 1), 1, 4294967295),
        #{<<"prepared">> := Prepared} = local(#{<<"prepare">> => #{<<"resource">> => Resource, <<"namespace">> => integer_to_binary(Namespace),
            <<"request">> => Request, <<"body">> => transit_sdk_value:hex(Bytes), <<"endpoint_revision">> => integer_to_binary(Revision),
            <<"reconcile_before_ms">> => Deadline, <<"max_attempts">> => Attempts}}, Override),
        #transit_http_prepared{resource = Ref, namespace = Namespace, reference = transit_sdk_value:unhex(maps:get(<<"reference">>, Prepared), 112),
            metadata = transit_sdk_value:unhex(maps:get(<<"metadata">>, Prepared), 8192), body = Bytes}
    end);
prepare(_, _, _, _, _, _) -> {error, transit_sdk_value:error(invalid_argument, http_request)}.
pieces(Values) when is_list(Values), length(Values) =< 128 -> [piece(Value) || Value <- Values];
pieces(_) -> transit_sdk_value:fail(invalid_argument, http_pieces).
piece({literal, Value}) -> #{<<"literal">> => transit_sdk_value:text(Value, 8192)};
piece({variable, Name, Value}) -> #{<<"variable">> => #{<<"name">> => transit_sdk_value:text(Name, 128), <<"value">> => transit_sdk_value:text(Value, 8192)}};
piece({secret, Binding, Version}) -> #{<<"secret">> => #{<<"binding">> => transit_sdk_value:text(Binding, 128), <<"version">> => integer_to_binary(positive(Version))}};
piece(_) -> transit_sdk_value:fail(invalid_argument, http_piece).
positive(Value) -> transit_sdk_value:integer(Value, 1, 18446744073709551615).
local(Action,Override) -> transit_station_bridge:codec(Override,http_codec,Action).
decode_reply(Realm, Bytes) -> decode_reply(Realm, Bytes, undefined).
decode_reply(Realm, Bytes, Override) -> transit_sdk_value:protect(fun() ->
    transit_sdk_value:counter(Realm),
    Owned = transit_sdk_value:bytes(Bytes, 232),
    Value = local(#{<<"outcome">> => transit_sdk_value:hex(Owned)}, Override),
    case Value of
        #{<<"rejected">> := Rejection} -> #transit_http_rejected{reason = known(maps:get(<<"reason">>, Rejection), [denied, invalid_request, busy]), diagnostic = maps:get(<<"diagnostic">>, Rejection)};
        #{<<"released">> := Released} -> #transit_http_released{
            resource = #transit_resource{realm = Realm, resource = transit_sdk_value:counter(maps:get(<<"resource">>, Released))},
            exchange = positive(transit_sdk_value:wide(maps:get(<<"exchange">>, Released)))};
        #{<<"outcome">> := Result} ->
            #transit_http_outcome{phase = known(maps:get(<<"phase">>, Result), [observed, closed_unknown, not_dispatched]),
                resource = #transit_resource{realm = Realm, resource = transit_sdk_value:counter(maps:get(<<"resource">>, Result))},
                exchange = positive(transit_sdk_value:wide(maps:get(<<"exchange">>, Result))), effect = transit_sdk_value:counter(maps:get(<<"effect">>, Result), 0),
                attempt = transit_sdk_value:counter(maps:get(<<"attempt">>, Result), 0),
                status = case maps:get(<<"status">>, Result) of null -> undefined; Code -> transit_sdk_value:integer(Code, 200, 599) end,
                reference = case maps:get(<<"reference">>, Result) of null -> undefined; Ref -> transit_sdk_value:unhex(Ref, 256) end, diagnostic = maps:get(<<"diagnostic">>, Result)}
    end end).
known(Value, Allowed) ->
    case [Atom || Atom <- Allowed, atom_to_binary(Atom, utf8) =:= Value] of [Result] -> Result; _ -> transit_sdk_value:fail(incompatible_native, http_enum) end.
