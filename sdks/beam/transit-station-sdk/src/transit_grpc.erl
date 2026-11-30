%% Public owned RPC values; shared Zig owns encoding, publication and replay.
-module(transit_grpc).
-include("transit_station_sdk.hrl").
-export([method/2, method/3, prepare/5, prepare/6, decode_reply/2, decode_reply/3]).
-export_type([metadata_value/0]).
-type metadata_value() :: {literal, binary()} | {secret, binary(), pos_integer()}.
method(Descriptor, Path) -> method(Descriptor, Path, undefined).
method(Descriptor, Path, Override) -> transit_sdk_value:protect(fun() ->
    #{<<"descriptor">> := #{<<"method">> := Method}} = local(#{<<"descriptor">> => #{
        <<"bytes">> => transit_sdk_value:hex(transit_sdk_value:bytes(Descriptor,65536)), <<"method">> => transit_sdk_value:text(Path,512)}},Override),
    #transit_grpc_method{path = maps:get(<<"path">>,Method), shape = known(maps:get(<<"shape">>,Method),[unary,server_streaming,client_streaming,bidi]),
        descriptor_digest = transit_sdk_value:unhex(maps:get(<<"descriptor_digest">>,Method),32)}
end).
prepare(Resource, Namespace, Request, Messages, Options) -> prepare(Resource, Namespace, Request, Messages, Options, undefined).
prepare(#transit_resource{realm = Realm, resource = Resource} = Ref, Namespace, #transit_grpc_request{method = #transit_grpc_method{path=Path,shape=Shape,descriptor_digest=Digest}, metadata = Metadata}, Messages, Options, Override) ->
    transit_sdk_value:protect(fun() ->
        transit_sdk_value:counter(Realm), transit_sdk_value:counter(Resource), positive(Namespace),
        true = is_list(Messages) andalso length(Messages) =< 64,
        Batch = [transit_sdk_value:hex(transit_sdk_value:bytes(Message,16384)) || Message <- Messages],
        true = is_list(Metadata) andalso length(Metadata) =< 64,
        true = byte_size(Digest) =:= 32,
        Fields = [#{<<"name">>=>transit_sdk_value:text(Name,8192),<<"value">>=>metadata(Value)} || {Name,Value} <- Metadata],
        true = length(Fields) =:= length(Metadata),
        Request = #{<<"method">>=>#{<<"path">>=>transit_sdk_value:text(Path,512),<<"shape">>=>transit_station_value:enum(Shape,[unary,server_streaming,client_streaming,bidi]),
            <<"descriptor_digest">>=>transit_sdk_value:hex(Digest)},<<"metadata">>=>Fields},
        Revision = positive(maps:get(endpoint_revision, Options)), Deadline = transit_sdk_value:counter(maps:get(reconcile_before_ms, Options)),
        Attempts = transit_sdk_value:integer(maps:get(max_attempts, Options, 1), 1, 4294967295),
        #{<<"prepared">> := Prepared} = local(#{<<"prepare">> => #{<<"resource">> => Resource, <<"namespace">> => integer_to_binary(Namespace),
            <<"request">> => Request, <<"messages">> => Batch, <<"endpoint_revision">> => integer_to_binary(Revision),
            <<"reconcile_before_ms">> => Deadline, <<"max_attempts">> => Attempts}}, Override),
        #transit_grpc_prepared{resource = Ref, namespace = Namespace, reference = transit_sdk_value:unhex(maps:get(<<"reference">>, Prepared), 145),
            metadata = transit_sdk_value:unhex(maps:get(<<"metadata">>, Prepared), 8192), batch = transit_sdk_value:unhex(maps:get(<<"batch">>,Prepared),65544)}
    end);
prepare(_, _, _, _, _, _) -> {error, transit_sdk_value:error(invalid_argument, grpc_request)}.
metadata({literal, Value}) -> #{<<"literal">>=>transit_sdk_value:hex(transit_sdk_value:bytes(Value,8192))};
metadata({secret, Binding, Version}) -> #{<<"secret">> => #{<<"binding">> => transit_sdk_value:text(Binding, 128), <<"version">> => integer_to_binary(positive(Version))}};
metadata(_) -> transit_sdk_value:fail(invalid_argument, grpc_metadata).
positive(Value) -> transit_sdk_value:integer(Value, 1, 18446744073709551615).
local(Action,Override) -> transit_station_bridge:codec(Override,grpc_codec,Action).
decode_reply(Realm, Bytes) -> decode_reply(Realm, Bytes, undefined).
decode_reply(Realm, Bytes, Override) -> transit_sdk_value:protect(fun() ->
    transit_sdk_value:counter(Realm),
    Owned = transit_sdk_value:bytes(Bytes, 232),
    Value = local(#{<<"outcome">> => transit_sdk_value:hex(Owned)}, Override),
    case Value of
        #{<<"rejected">> := Rejection} -> #transit_grpc_rejected{reason = known(maps:get(<<"reason">>, Rejection), [denied, invalid_request, busy]), diagnostic = maps:get(<<"diagnostic">>, Rejection)};
        #{<<"released">> := Released} -> #transit_grpc_released{
            resource = #transit_resource{realm = Realm, resource = transit_sdk_value:counter(maps:get(<<"resource">>, Released))},
            exchange = positive(transit_sdk_value:wide(maps:get(<<"exchange">>, Released)))};
        #{<<"outcome">> := Result} ->
            #transit_grpc_outcome{phase = known(maps:get(<<"phase">>, Result), [observed, closed_unknown, not_dispatched]),
                resource = #transit_resource{realm = Realm, resource = transit_sdk_value:counter(maps:get(<<"resource">>, Result))},
                exchange = positive(transit_sdk_value:wide(maps:get(<<"exchange">>, Result))), effect = transit_sdk_value:counter(maps:get(<<"effect">>, Result), 0),
                attempt = transit_sdk_value:counter(maps:get(<<"attempt">>, Result), 0),
                status = case maps:get(<<"status">>, Result) of null -> undefined; Code -> transit_sdk_value:integer(Code, 0, 16) end,
                reference = case maps:get(<<"reference">>, Result) of null -> undefined; Ref -> transit_sdk_value:unhex(Ref, 256) end, diagnostic = maps:get(<<"diagnostic">>, Result)}
    end end).
known(Value, Allowed) ->
    case [Atom || Atom <- Allowed, atom_to_binary(Atom, utf8) =:= Value] of [Result] -> Result; _ -> transit_sdk_value:fail(incompatible_native, grpc_enum) end.
