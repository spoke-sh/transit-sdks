%% Installed immutable handler values and exact recovery boundaries.
-module(beam_direct_table_values).
-include_lib("transit_station_sdk/include/transit_catalog.hrl").
-include_lib("transit_station_sdk/include/transit_unified_query.hrl").
-export([run/0,main/0]).
-define(MAX,18446744073709551615).
main()->ok=run(),halt(0).
check(true)->ok;
check(_)->erlang:error(handler_table_assertion).
reject(Fun)->{error,_}=Fun(),put(rejected,get(rejected)+1),ok.
protected(Fun)->transit_sdk_value:protect(Fun).
encode(V)->transit_sdk_value:encode(V).
signed(N)->{value,{atom,{signed,N}}}.
schema()->#transit_catalog_schema{object=?MAX,revision=1,next_column=5,columns=[
    #transit_catalog_column{id=1,name= <<"id">>,type=int64,nullable=false},
    #transit_catalog_column{id=2,name= <<"amount">>,type={decimal,20,2}},
    #transit_catalog_column{id=3,name= <<"data">>,type=binary},
    #transit_catalog_column{id=4,name= <<"tags">>,type={list,#transit_logical_element{type=utf8,nullable=true}}}],primary_key=[1]}.
prepare(Schema)->
    I=#transit_catalog_identity{operation=?MAX},
    {Wire,_,_,_}=transit_catalog_value:action({prepare,<<"ledger">>,I,{create,Schema,false}}),
    maps:get(<<"schema">>, maps:get(<<"create">>, maps:get(<<"action">>, maps:get(<<"prepare">>,Wire)))).

run()->put(rejected,0),Schema=schema(),
    Mutation={insert,[[#transit_catalog_assignment{column=1,value=signed(7)},#transit_catalog_assignment{column=2,value={value,{atom,{decimal,12345}}}},
        #transit_catalog_assignment{column=3,value={value,{atom,{binary,<<1,2,3>>}}}},#transit_catalog_assignment{column=4,value={value,{list,[{value,{atom,{utf8,<<"red">>}}},null]}}}]]},
    EncodedSchema=prepare(Schema),Schema=transit_catalog_value:parse_schema(EncodedSchema),
    {Wire,insert}=transit_catalog_value:mutation(Mutation),Mutation=transit_catalog_value:parse_mutation(Wire),
    lists:foreach(fun(V)->reject(fun()->protected(fun()->transit_catalog_value:parse_schema(V) end) end) end,
        [maps:remove(<<"definition">>,EncodedSchema), EncodedSchema#{<<"definition">>=>binary:copy(<<"0">>,64)},
         EncodedSchema#{<<"extra">>=>true}, EncodedSchema#{<<"object">>=><<"0">>}]),
    DeepJson= <<(binary:copy(<<"[">>,97))/binary,"0",(binary:copy(<<"]">>,97))/binary>>,
    reject(fun()->protected(fun()->transit_sdk_value:json(DeepJson,96) end) end),
    lists:foreach(fun(V)->Bad=#{<<"action">>=>#{<<"insert">>=>[[#{<<"column">>=><<"1">>,<<"value">>=>#{<<"cell">>=>#{<<"value">>=>#{<<"atom">>=>#{<<"signed">>=>V}}}}}]]},<<"predicate">>=>null},
        reject(fun()->protected(fun()->transit_catalog_value:parse_mutation(Bad) end) end) end,[<<"01">>,<<"170141183460469231731687303715884105728">>]),
    WideSchema=#transit_catalog_schema{object=1,revision=1,next_column=129,columns=[#transit_catalog_column{id=I,name= <<"c",(integer_to_binary(I))/binary>>,type=int64}||I<-lists:seq(1,128)]},
    WideSchema=transit_catalog_value:parse_schema(prepare(WideSchema)),
    WideAssignments=[#transit_catalog_assignment{column=I,value=signed(I)}||I<-lists:seq(1,128)],
    Wide={insert,[WideAssignments]}, {WideWire,insert}=transit_catalog_value:mutation(Wide), Wide=transit_catalog_value:parse_mutation(WideWire),
    Rows=lists:duplicate(1024,[#transit_catalog_assignment{column=1,value=signed(1)}]),
    {_,insert}=transit_catalog_value:mutation({insert,Rows}),
    lists:foreach(fun(Bad)->reject(fun()->protected(fun()->transit_catalog_value:mutation(Bad) end) end) end,
        [{insert,[[]|Rows]}, {insert,[lists:duplicate(129,#transit_catalog_assignment{column=1,value=null})]}]),
    Update={update,[#transit_catalog_assignment{column=2,value=default}],[{compare,1,gt,{signed,0}},{state,2,null},disjunction]},
    {U,_}=transit_catalog_value:mutation(Update),Update=transit_catalog_value:parse_mutation(U),
    {D,_}=transit_catalog_value:mutation({delete,undefined}),{delete,undefined}=transit_catalog_value:parse_mutation(D),
    {NestedType,Nested}=lists:foldl(fun(_,{T,V})->{{map,int64,#transit_logical_element{type=T}},{value,{map,[{{signed,0},V}]}}} end,{int64,signed(1)},lists:seq(1,15)),
    DeepSchema=#transit_catalog_schema{object=1,revision=1,next_column=2,columns=[#transit_catalog_column{id=1,name= <<"deep">>,type=NestedType}]},
    DeepSchema=transit_catalog_value:parse_schema(prepare(DeepSchema)),
    NestedMutation={insert,[[#transit_catalog_assignment{column=1,value=Nested}]]},
    {NestedWire,insert}=transit_catalog_value:mutation(NestedMutation),
    NestedMutation=transit_catalog_value:parse_mutation(transit_sdk_value:json(encode(NestedWire),96)),
    reject(fun()->protected(fun()->transit_sdk_value:json(encode(NestedWire),32) end) end),
    Saved=#{<<"table">>=>#{<<"definition">>=>transit_catalog_value:definition(),<<"namespace">>=>1,<<"bytes">>=><<"abcdef">>}},
    Canonical=encode(Saved),Parent= <<0:8000000,Canonical/binary,0:8000000>>,
    Part=binary:part(Parent,1000000,byte_size(Canonical)),
    {ok,Intent=#transit_catalog_saved_intent{data=Owned}}=transit_catalog:restore(intent,Part),
    check(binary:referenced_byte_size(Owned)=:=byte_size(Owned)),{ok,Canonical}=transit_catalog:save(Intent),
    lists:foreach(fun(T)->reject(fun()->transit_catalog:restore(intent,encode(#{<<"table">>=>T})) end) end,
        [maps:remove(<<"definition">>,maps:get(<<"table">>,Saved)), (maps:get(<<"table">>,Saved))#{<<"bytes">>=><<"fff">>},
         (maps:get(<<"table">>,Saved))#{<<"definition">>=>binary:copy(<<"0">>,64)}]),
    Plan=#transit_unified_plan{projection=[3,1,127],predicate={compare,1,gt,{decimal,123}},limit=?MAX,output_names=[<<"tags">>,undefined,<<"last">>]},
    #{<<"projection">>:=[3,1,127],<<"limit">>:= <<"18446744073709551615">>}=transit_unified_query:plan(Plan),
    io:format("Erlang direct Table values: deep schemas, full-width identities, owned intent recovery and bounded mutations passed (~p rejections).~n",[get(rejected)]),erase(rejected),ok.
