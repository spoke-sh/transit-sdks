%% Internal host boundary; the shared Zig implementation owns durable transitions.
-module(transit_station_bridge).
-include("transit_station_sdk.hrl").
-export([local/1, close/1, catalog/4, catalog_call/3, query/4, retained/4, unified_query/3,
         behavior/3, capture/2, replay/2, frame/3, http_codec/2, grpc_codec/2, document_codec/2, unified_codec/2]).
-export([codec/3, open/2, execute/2, evidence/1]).
-record(bridge, {port}).
local(Override) -> create(#{<<"local_codec">> => true}, Override).
query(#transit_config{url=Url,profile=native_v1,timeout_ms=Timeout,native_host=Override},
      #transit_credential{seed_file=Seed}, Connection,Tables) ->
    {ok,_}=transit_client:config(Url,native_v1,#{timeout_ms=>Timeout,native_host=>Override}),
    create(#{<<"url">>=>Url,<<"seed_file">>=>transit_sdk_value:text(Seed,4096),<<"timeout_ms">>=>Timeout,
        <<"query_client">>=>#{<<"connection">>=>Connection,<<"tables">>=>Tables,<<"timeout_ms">>=>Timeout}},Override).
retained(#transit_config{url=Url,profile=native_v1,timeout_ms=Timeout,native_host=Override},
         #transit_credential{seed_file=Seed},Connection,ResultUrl) ->
    {ok,_}=transit_client:config(Url,native_v1,#{timeout_ms=>Timeout,native_host=>Override}),
    {ok,_}=transit_client:config(ResultUrl,native_v1,#{}),
    create(#{<<"url">>=>Url,<<"seed_file">>=>transit_sdk_value:text(Seed,4096),
        <<"query_client">>=>#{<<"timeout_ms">>=>Timeout,
            <<"retained">>=>#{<<"url">>=>ResultUrl,<<"connection">>=>Connection}}},Override).
catalog(#transit_config{url=Url,profile=native_v1,timeout_ms=Timeout,native_host=Override},
        #transit_credential{seed_file=Seed},Connection,TableServiceUrl) ->
    {ok,_}=transit_client:config(Url,native_v1,#{timeout_ms=>Timeout,native_host=>Override}),
    Service=case TableServiceUrl of undefined->null; _->{ok,_}=transit_client:config(TableServiceUrl,native_v1,#{}),transit_sdk_value:text(TableServiceUrl,2048) end,
    create(#{<<"url">>=>Url,<<"seed_file">>=>transit_sdk_value:text(Seed,4096),<<"timeout_ms">>=>Timeout,
        <<"catalog_client">>=>#{<<"definition">>=>maps:get(<<"definition">>,transit_sdk_value:contract(transit_station_sdk)),<<"connection">>=>Connection,<<"timeout_ms">>=>Timeout,<<"service_url">>=>Service}},Override).
create(Config, Override) ->
    case application:load(transit_client) of ok -> ok; {error, {already_loaded, transit_client}} -> ok; _ -> transit_sdk_value:fail(incompatible_native, client_package) end,
    case application:get_key(transit_client, vsn) of {ok, "0.0.1"} -> ok; _ -> transit_sdk_value:fail(incompatible_native, client_package_version) end,
    RawContract = transit_sdk_value:contract(transit_client), StationContract = transit_sdk_value:contract(transit_station_sdk),
    Contract = StationContract#{<<"limits">> => maps:merge(maps:get(<<"limits">>, RawContract),maps:get(<<"limits">>, StationContract)),
        <<"schemas">> := maps:merge(maps:get(<<"schemas">>, RawContract), maps:get(<<"schemas">>, StationContract))},
    Port = transit_sdk_port:open(transit_native_station, Override, Config, Contract),
    try
        Definition = maps:get(<<"definition">>, StationContract),
        Hello = transit_sdk_port:request(Port, #{<<"hello">> => #{<<"definition">> => Definition}}, hello, false, undefined),
        Expected = #{<<"host_version">> => 1, <<"station_version">> => 1, <<"transit_version">> => 1, <<"definition">> => Definition},
        true = Hello =:= Expected,
        #bridge{port = Port}
    catch
        throw:{transit_sdk, Error} -> catch transit_sdk_port:close(Port), throw({transit_sdk, Error});
        _:_ -> catch transit_sdk_port:close(Port), transit_sdk_value:fail(incompatible_native, native_version)
    end.
http_codec(#bridge{port=Port}, Action) ->
    transit_sdk_port:request(Port, #{<<"http_codec">> => Action}, http_codec, false, <<"HttpCodecResult">>).
grpc_codec(#bridge{port=Port}, Action) ->
    transit_sdk_port:request(Port, #{<<"grpc_codec">> => Action}, grpc_codec, false, <<"GrpcCodecResult">>).
document_codec(#bridge{port=Port}, Action) ->
    transit_sdk_port:request(Port, #{<<"document_codec">> => Action}, document_codec, false, <<"DocumentCodecResult">>).
unified_codec(#bridge{port=Port}, Action) ->
    transit_sdk_port:request(Port, #{<<"unified_query_codec">> => Action}, unified_codec, false, <<"UnifiedQueryCodecResult">>).
behavior(#bridge{port=Port}, Action, Mutation) ->
    transit_sdk_port:request(Port, #{<<"behavior">> => Action}, behavior, Mutation, <<"BehaviorResult">>,
        {transit_sdk_port:limit(Port, <<"handler_action_bytes">>),96}).
capture(#bridge{port=Port}, Action) ->
    transit_sdk_port:request(Port, #{<<"capture">> => Action}, capture, not maps:is_key(<<"preparation_failure">>,Action), <<"CaptureResult">>,
        {transit_sdk_port:limit(Port, <<"handler_action_bytes">>),96}).
replay(#bridge{port=Port}, Action) ->
    transit_sdk_port:request(Port, #{<<"replay">> => Action}, replay, false, <<"ReplayResult">>,
        {transit_sdk_port:limit(Port, <<"handler_action_bytes">>),96}).
unified_query(#bridge{port=Port},Action,Mutation) ->
    transit_sdk_port:request(Port,#{<<"unified_query">>=>Action},unified_query,Mutation,<<"UnifiedQueryResult">>).
catalog_call(#bridge{port=Port},Action,Mutation) ->
    transit_sdk_port:request(Port,#{<<"catalog">>=>Action},catalog,Mutation,<<"CatalogResult">>,
        {transit_sdk_port:limit(Port,<<"catalog_line_bytes">>),96}).
close(#bridge{port = Port}) -> transit_sdk_port:close(Port).
frame(#bridge{port=Port}, Value, Codec) ->
    Bound = transit_sdk_port:limit(Port, <<"frame_payload_bytes">>),
    Payload = transit_station_value:encode(Codec, Value, Bound),
    Result = transit_sdk_port:request(Port, #{<<"frame">> => #{<<"kind">> => 1, <<"correlation">> => <<"0">>,
             <<"payload">> => transit_sdk_value:hex(Payload)}}, frame, false, undefined),
    transit_sdk_value:unhex(Result, Bound + 13).

%% A local codec does not establish a signed database connection.
codec(Override,Kind,Action) ->
    case transit_sdk_worker:open(?MODULE,Override,false) of
        {ok,W} ->
            try case transit_sdk_worker:invoke(W,{Kind,Action}) of
                {ok,V} -> V;
                {error,E} -> throw({transit_sdk,E})
            end after transit_sdk_worker:close(W) end;
        {error,E} -> throw({transit_sdk,E})
    end.
open(Override,_) -> local(Override).
evidence(_) -> undefined.
execute({Codec,Action},Bridge) when Codec =:= document_codec; Codec =:= http_codec; Codec =:= grpc_codec; Codec =:= unified_codec ->
    {{ok,?MODULE:Codec(Bridge,Action)},Bridge}.
