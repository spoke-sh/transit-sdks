-module(beam_preparation_host).
-include_lib("transit_station_sdk/include/transit_catalog.hrl").
-export([main/4]).

main(A,X,C,Args) ->
    [Phase,Url,Base] = [iolist_to_binary(V) || V <- Args],
    File = fun(Suffix) -> {ok,Bytes}=file:read_file(<<Base/binary,".",Suffix/binary>>), Bytes end,
    {ok,Binding}=A:restore(File(<<"binding">>)),
    Connection=#transit_catalog_connection{scope=#transit_catalog_scope{resource=Resource}}=A:connection(Binding),
    Credential=#transit_credential{realm=Resource#transit_resource.realm,principal=A:principal(Binding),seed_file= <<Base/binary,".seed">>},
    {ok,Client}=C:open(#transit_config{url=Url,profile=native_v1,timeout_ms=30000},Credential,Connection),
    try
        Originals=lists:map(fun(P) ->
            Read=fun(Field)->File(<<P/binary,".",Field/binary>>) end,
            Capture=Read(<<"capture">>),
            {ok,D}=X:restore(Capture),
            case Phase of
                <<"refuse">> ->
                    #{<<"namespace">>:=N}=json:decode(Capture),
                    Meta=Read(<<"metadata">>),Data=Read(<<"data">>),Namespace=binary_to_integer(N),
                    R=case P of
                        <<"http">> -> #transit_http_prepared{resource=Resource,namespace=Namespace,metadata=Meta,body=Data};
                        <<"grpc">> -> #transit_grpc_prepared{resource=Resource,namespace=Namespace,metadata=Meta,batch=Data}
                    end,
                    {ok,Req}=X:request(D,Read(<<"route">>),undefined,R),
                    {ok,ok}=X:create(Client,D),
                    {ok,undefined}=X:preparation_failure(Client,D),
                    {preparation_refused,F}=X:prepare_member(Client,Req,0),
                    {preparation_refused,F}=X:prepare_member(Client,Req,0),
                    {ok,F}=X:preparation_failure(Client,D);
                _ -> ok
            end,
            {ok,#{diagnostic:=#{<<"cause">>:=Cause}}=Original}=X:preparation_failure(Client,D),
            Cause=case P of <<"http">> -> <<"InvalidHttpRequest">>; <<"grpc">> -> <<"InvalidGrpcBatch">> end,
            {D,Original}
        end,[<<"http">>,<<"grpc">>]),
        case Phase of
            <<"complete">> ->
                {ok,S}=A:bind(Client,Binding),
                Handler=fun(T) ->
                    lists:foreach(fun({D,F})->{ok,F}=A:complete_preparation(T,D) end,Originals),
                    {ok,ok}=A:put(T,<<"handled">>,<<"not_dispatched">>),ok
                end,
                finish(A,S,Handler,16);
            _ -> ok
        end
    after C:close(Client) end.
finish(A,S,H,N) when N>0 ->
    case A:step(S,block_input,H) of {ok,recovering}->finish(A,S,H,N-1); {ok,committed}->ok end.
