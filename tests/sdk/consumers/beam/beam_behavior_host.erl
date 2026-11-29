-module(beam_behavior_host).
-include_lib("transit_station_sdk/include/transit_catalog.hrl").
-export([main/4]).

main(A,C,D,[Mode,Url,Seed,Path]) ->
    Scenario = iolist_to_binary(Mode),
    {ok,Saved} = file:read_file(Path), {ok,B} = A:restore(Saved), Saved = A:save(B),
    Conn = #transit_catalog_connection{scope=#transit_catalog_scope{resource=#transit_resource{realm=Realm}}} = A:connection(B),
    Cred = #transit_credential{realm=Realm,principal=A:principal(B),seed_file=iolist_to_binary(Seed)},
    Config = #transit_config{url=iolist_to_binary(Url),profile=native_v1,timeout_ms=10000},
    {ok,Client} = C:open(Config,Cred,Conn),
    try
        {ok,S} = A:bind(Client,B), {ok,#{completed:=0}} = A:progress(S),
        Owner = self(),
        Handler = fun(T) ->
            Owner ! {handled,T},
            try handle(A,D,T,Scenario,A:table_name(B)) catch Class:Reason:Stack ->
                case Reason of deliberate -> ok; _ -> Owner ! {assertion,Class,element(2,hd(Stack)),element(4,hd(Stack))} end,
                error(deliberate)
            end
        end,
        Policy = case Scenario of <<"stop">> -> stop; _ -> block_input end,
        Result = finish(A,S,Policy,Handler,16),
        receive {assertion,Cl,Fn,Loc} -> error({callback_assertion,Cl,Fn,Loc}) after 0 -> ok end,
        Turn = receive {handled,V} -> V after 0 -> error(missing_callback) end,
        #{claim_turn:=Claim} = A:input(Turn),
        {ok,Progress} = A:progress(S),
        case Scenario of
            <<"stop">> ->
                case Result of
                    {uncertain,Original,Claim,#transit_error{kind=unknown_outcome}} -> Saved = A:save(Original);
                    {error,#transit_error{kind=handler}} -> ok
                end,
                #{completed:=0,pending:=Pending} = Progress, true = is_map(Pending);
            <<"exception">> -> {error,#transit_error{kind=handler}} = Result, #{completed:=0,blocked:=true} = Progress;
            <<"poison">> -> {ok,blocked} = Result, #{completed:=0,blocked:=true} = Progress;
            _ -> {ok,committed} = Result, #{completed:=1} = Progress
        end,
        case Scenario of
            <<"large">> -> {ok,Receipt} = A:release_input(S,Claim), {ok,Receipt} = A:release_input(S,Claim);
            _ -> ok
        end,
        {error,#transit_error{kind=turn_expired}} = A:put(Turn,<<"late">>,<<>>),
        receive {handled,_} -> error(repeated_callback) after 0 -> ok end
    after C:close(Client) end.

finish(A,S,P,H,N) when N>0 ->
    case A:step(S,P,H) of {ok,recovering} -> finish(A,S,P,H,N-1); Result -> Result end.
handle(A,D,T,Scenario,Table) ->
    Expected = case Scenario of <<"large">> -> binary:copy(<<255>>,1024); _ -> << <<((I*31+7) rem 256)>> || I<-lists:seq(0,127) >> end,
    #{kind:=cast,body:=Expected} = A:input(T),
    Me = self(), spawn(fun() -> Me ! {detached,A:put(T,<<"detached">>,Expected)} end),
    receive {detached,{error,#transit_error{kind=busy}}} -> ok after 5000 -> error(detached_timeout) end,
    {ok,undefined} = A:get(T,<<"value">>),
    Keys = case Scenario of <<"large">> -> [<<"value">>,<<"two">>,<<"three">>,<<"four">>,<<"five">>,<<"six">>]; _ -> [<<"value">>] end,
    lists:foreach(fun(K)->{ok,ok}=A:put(T,K,Expected) end,Keys), {ok,Expected}=A:get(T,<<"value">>),
    case Scenario of <<"dispatch">> -> erlang:halt(86); _ -> ok end,
    Field = #transit_logical_field{name= <<"id">>,type=int64},
    Key = [{Field,{value,{atom,{signed,42}}}}],
    {ok,undefined} = A:read_table(T,Key),
    {ok,ok} = A:table(T,<<"INSERT INTO ",Table/binary," (id) VALUES ($1)">>,[{int64,{signed,42}}]),
    {ok,Key} = A:read_table(T,Key),
    case Scenario of
        S when S=:= <<"decision">>; S=:= <<"exception">> -> documents(A,D,T);
        _ -> ok
    end,
    {ok,ok} = A:journal(T,<<"handled">>), {ok,ok} = A:emit(T,Expected),
    case Scenario of
        S1 when S1=:= <<"exception">>; S1=:= <<"stop">> -> error(deliberate);
        <<"poison">> -> {error,#transit_error{code= <<"TablePayloadTooLarge">>}}=A:get(T,binary:copy(<<1>>,1025)), ok;
        _ -> ok
    end.
documents(A,D,T) ->
    Root = #{<<"replica">>=>binary:copy(<<"00">>,16),<<"sequence">>=><<"0">>,<<"ordinal">>=>0},
    Edit = #{<<"object">>=>Root,<<"field">>=><<"status">>,<<"observed">>=>[],<<"value">>=>#{<<"string">>=><<"handled">>}},
    Change = #{<<"causal">>=>#{<<"replica">>=>binary:copy(<<"2a">>,16),<<"sequence">>=><<"1">>,<<"edits">>=>[Edit]}},
    lists:foreach(fun(Byte)->
        Id = binary:copy(<<Byte>>,16), {ok,undefined} = A:document_head(T,Id),
        case Byte of
            13 -> {ok,ok} = A:change_document(T,Id,1,0,Change,65536);
            14 -> {ok,Prepared} = D:prepare(Id,1,0,Change,65536), {ok,ok} = A:write_document(T,Prepared)
        end,
        {ok,Head} = A:document_head(T,Id), Id = D:document(Head), 1 = D:revision(Head), undefined = D:deleted_revision(Head),
        case Byte of 14 -> {ok,ok}=A:delete_document(T,Head), {ok,Gone}=A:document_head(T,Id), 2=D:deleted_revision(Gone); _ -> ok end
    end,[13,14]).
