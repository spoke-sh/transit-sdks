-module(transit_erlang_counter).
-include_lib("transit_station_sdk/include/transit_catalog.hrl").
-export([main/1]).

main([Path,Role]) -> run(Path,Role,1);
main([Path,Role,"--commits",N]) -> run(Path,Role,list_to_integer(N)).
run(Path,Role,Count) when Count>0 ->
    {ok,F} = file:open(Path,[read,binary,raw]),
    {ok,Bytes} = try file:read(F,262145) after file:close(F) end, true = byte_size(Bytes)=<262144,
    Config = json:decode(Bytes),
    {ok,Actor} = transit_behavior:restore(iolist_to_binary(json:encode(maps:get(<<"binding">>,Config)))),
    {ok,Peer} = transit_behavior:restore(iolist_to_binary(json:encode(maps:get(<<"peer_binding">>,Config)))),
    Connection = transit_behavior:connection(Actor),
    #transit_catalog_connection{scope=#transit_catalog_scope{resource=#transit_resource{realm=Realm}}} = Connection,
    Credential = #transit_credential{realm=Realm,principal=transit_behavior:principal(Actor),seed_file=maps:get(<<"seed_file">>,Config)},
    ClientConfig = #transit_config{url=maps:get(<<"url">>,Config),profile=native_v1},
    {ok,Client} = transit_catalog:open(ClientConfig,Credential,Connection),
    try
        {ok,S} = transit_catalog:bind_behavior(Client,Actor), {ok,ok} = transit_behavior:bootstrap(S),
        Handler = case Role of
            "service" -> fun(T)->transit_example_counter:handle(T,Peer) end;
            "requester" -> fun(T)->transit_example_requester:handle(T,Peer) end;
            "table" -> fun(T)->transit_example_table_service:handle(T,Actor) end
        end,
        advance(S,Handler,Count)
    after transit_catalog:close(Client) end.
advance(_,_,0) -> ok;
advance(S,H,Count) ->
    case transit_behavior:step(S,block_input,H) of
        {ok,committed} ->
            {ok,#{completed:=Done}}=transit_behavior:progress(S),
            io:put_chars([json:encode(#{completed=>Done}),"\n"]), advance(S,H,Count-1);
        {ok,idle} -> timer:sleep(20), advance(S,H,Count);
        {ok,recovering} -> advance(S,H,Count);
        _ -> error(original_requires_resolution)
    end.
