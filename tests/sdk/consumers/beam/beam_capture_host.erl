-module(beam_capture_host).
-include_lib("transit_station_sdk/include/transit_catalog.hrl").
-export([main/5]).

main(A,X,C,G,Args) ->
    [Phase,Url,Base,Namespace,Revision,Deadline,Reader] = [iolist_to_binary(V)||V<-Args],
    File = fun(Suffix) -> {ok,Bytes} = file:read_file(<<Base/binary,".",Suffix/binary>>), Bytes end,
    {ok,B} = A:restore(File(<<"binding">>)), {ok,D} = X:restore(File(<<"c-declaration">>)),
    Conn = #transit_catalog_connection{scope=#transit_catalog_scope{resource=Resource}} = A:connection(B),
    {Principal,Suffix} = case Phase of
        <<"replay">> -> P=binary_to_integer(Reader), true=P=/=A:principal(B), {P,<<"c-reader-seed">>};
        _ -> {A:principal(B),<<"seed">>}
    end,
    Cred = #transit_credential{realm=Resource#transit_resource.realm,principal=Principal,seed_file= <<Base/binary,".",Suffix/binary>>},
    {ok,Client} = C:open(#transit_config{url=Url,profile=native_v1,timeout_ms=10000},Cred,Conn),
    Status = binary_to_integer(File(<<"status">>)),
    try case Phase of
        <<"replay">> ->
            {ok,Wrong} = X:reference(D,<<0:256>>), {error,_} = X:open(Client,Wrong,captured),
            Chain = File(<<"c-chain">>), {ok,R} = X:reference(D,Chain), {ok,Reference}=X:restore_reference(X:save_reference(R)),
            {ok,Cursor}=X:open(Client,Reference,captured),
            try
                #{chain:=Chain,members:=Members}=Coverage=X:coverage(Cursor),
                {Body,Count}=read(X,Cursor,0,Members,[],0),
                Expected=frames(File(<<"expected">>)), Count=length(Expected), Body=iolist_to_binary(Expected),
                {ok,{complete,#{status:=Status,protocol:=grpc,coverage:=Coverage}}}=X:read(Cursor),
                {error,#transit_error{kind=closed}}=X:read(Cursor)
            after {ok,ok}=X:close(Cursor) end;
        _ ->
            case Phase of
                <<"prepare">> ->
                    Req=#transit_grpc_request{method=#transit_grpc_method{path=File(<<"c-method">>),shape=unary,
                            descriptor_digest=File(<<"c-descriptor">>)},
                        metadata=[{<<"authorization">>,{secret,<<"peer">>,1}},{<<"x-original-bin">>,{literal,<<0,255,128>>}}]},
                    <<"GRB1",N:32/little,Data/binary>> = Batch = File(<<"batch">>), Messages=frames(Data), N=length(Messages),
                    {ok,Prepared}=G:prepare(Resource,binary_to_integer(Namespace),Req,Messages,
                        #{endpoint_revision=>binary_to_integer(Revision),reconcile_before_ms=>binary_to_integer(Deadline)}),
                    Batch=case Prepared of #transit_grpc_prepared{batch=Raw}->Raw; #{batch:=Raw}->Raw end,
                    Route=File(<<"c-route">>), {ok,Bad}=X:request(D,Route,<<0:256>>,Prepared),
                    {ok,ok}=X:create(Client,D), {error,#transit_error{kind=Denied}}=X:prepare_member(Client,Bad,0),
                    true=Denied=/=unknown_outcome,
                    {ok,Request}=X:request(D,Route,File(<<"c-trust">>),Prepared),
                    members(X,Client,Request,0,X:max_members(D),undefined);
                <<"complete">> -> ok
            end,
            {ok,S}=A:bind(Client,B),
            Handler=fun(T) -> case Phase of
                <<"prepare">> -> {ok,ok}=A:freeze_request(T,D),{ok,ok}=A:journal(T,<<"capture request">>),ok;
                <<"complete">> -> {ok,#{disposition:=observed,effect:=E,attempt:=Attempt,coverage:=#{chain:=Digest,members:=Count},
                                     terminal:=#{code:=Code}}}=A:complete_caller(T,D),
                    true=is_integer(E) andalso E>0 andalso is_integer(Attempt) andalso Attempt>0 andalso Count>0 andalso Code=:=Status+1,
                    Digest=File(<<"c-chain">>),ok
            end end,
            finish(A,S,Handler,16)
    end after C:close(Client) end.
frames(<<>>) -> [];
frames(<<N:32/little,B:N/binary,Rest/binary>>) -> [B|frames(Rest)].
members(X,C,Request,N,Max,Previous) when N<Max ->
    {ok,#{ordinal:=N,last:=Last,declaration:=Id}=R}=X:prepare_member(C,Request,N), {ok,R}=X:prepare_member(C,Request,N),
    true=Previous=:=undefined orelse Id=:=Previous,
    case Last of true->ok; false->members(X,C,Request,N+1,Max,Id) end.
read(_,_,N,N,Parts,Count) -> {iolist_to_binary(lists:reverse(Parts)),Count};
read(X,R,N,Max,Parts,Count) ->
    {ok,{member,#{ordinal:=N,protocol:=grpc,kind:=Kind,data:=Bytes}}}=X:read(R),
    case Kind of
        <<"response_body">> -> read(X,R,N+1,Max,[Bytes|Parts],Count);
        <<"response_message">> -> read(X,R,N+1,Max,Parts,Count+1);
        _ -> read(X,R,N+1,Max,Parts,Count)
    end.
finish(A,S,H,N) when N>0 ->
    case A:step(S,block_input,H) of {ok,recovering}->finish(A,S,H,N-1); {ok,committed}->ok end.
