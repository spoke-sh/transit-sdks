%% Recorded Exchange requests, observed outcomes and authorized transcript reads.
-module(transit_capture).
-include("transit_catalog.hrl").
-export([restore/1,save/1,wire/1,protocol/1,max_members/1,request/4,
         create/2,configure_attempts/3,followup/4,prepare_member/3,preparation_failure/2,failure/2,retire/2,abandon/2,outcome/1,execute/2]).
-export([reference/2,save_reference/1,restore_reference/1,open/3,read/1,close/1,coverage/1,replay/3]).
-record(declaration,{saved,wire,protocol,max}).
-record(request,{declaration,route,trust,metadata,data}).
-record(reference,{declaration,chain}).
-record(reader,{worker,ref,coverage}).
-record(cursor,{ref,scope,coverage,protocol,ordinal=0,bytes=0,ended=false}).
-opaque declaration() :: #declaration{}.
-opaque request() :: #request{}.
-opaque reference_value() :: #reference{}.
-opaque reader() :: #reader{}.
-export_type([declaration/0,request/0,reference_value/0,reader/0]).

restore(Saved) -> checked(fun()->declaration(transit_sdk_value:bytes(Saved,16384)) end).
declaration(Saved) ->
    V = transit_sdk_value:json(Saved),
    transit_catalog_value:validate(<<"CaptureAction">>,#{<<"create">>=>V}),
    #{<<"definition">> := Definition,<<"protocol">> := Kind,<<"limits">> := Limits} = V,
    Definition = transit_catalog_value:definition(),
    [positive(maps:get(K,V)) || K <- [<<"namespace">>,<<"id">>,<<"pid">>,<<"deadline_ms">>]],
    transit_sdk_value:wide(maps:get(<<"writer">>,V)),
    [digest(maps:get(K,V)) || K <- [<<"endpoint">>,<<"policy">>]],
    positive(maps:get(<<"capture_bytes">>,Limits)),
    Max = uint32(maps:get(<<"segments">>,Limits)), true = Max>0 andalso uint32(maps:get(<<"segment_bytes">>,Limits))>0,
    #declaration{saved=Saved,wire=V,protocol=case Kind of 1 -> http; 2 -> grpc end,max=Max}.
save(#declaration{saved=S}) -> S.
wire(#declaration{wire=V}) -> V.
protocol(#declaration{protocol=P}) -> P.
max_members(#declaration{max=N}) -> N.

request(#declaration{protocol=Kind,wire=V}=D,RouteBytes,Trust,Prepared) ->
    checked(fun()->
        {Resource,Namespace,Metadata,Body,Limit} = case {Kind,Prepared} of
            {grpc,#transit_grpc_prepared{resource=R,namespace=N,metadata=M,batch=B}} -> {R,N,M,B,65544};
            {http,#transit_http_prepared{resource=R,namespace=N,metadata=M,body=B}} -> {R,N,M,B,65536}
        end,
        #transit_resource{realm=Realm,resource=ResourceId} = Resource,
        #{<<"namespace">> := NamespaceText} = V, Namespace = positive(NamespaceText),
        Route = transit_sdk_value:json(transit_sdk_value:bytes(RouteBytes,65536)),
        #{<<"endpoint">> := Endpoint} = Route, null = maps:get(<<"ca_file">>,Endpoint,null),
        #{<<"interpretation">> := #{<<"object">> := #{<<"scope">> := Scope}}} = maps:get(<<"stream">>,V),
        #{<<"realm">> := Realm,<<"resource">> := ResourceId} = Scope,
        true = byte_size(Metadata)>0,
        #request{declaration=D,route=Route,trust=case Trust of undefined->null; <<_:256>> -> transit_sdk_value:hex(Trust) end,
                 metadata=blob(Metadata,8192),data=blob(Body,Limit)}
    end).
create(C,D) -> control(C,create,D).
retire(C,D) -> control(C,retire,D).
abandon(C,D) -> control(C,abandon,D).
control(C,K,#declaration{}=D) -> action(C,#{atom_to_binary(K)=>wire(D)},done).
configure_attempts(C,#declaration{}=D,Limit) when is_integer(Limit),Limit>=1,Limit=<16#ffffffff ->
    action(C,#{<<"attempts">>=>#{<<"capture">>=>wire(D),<<"limit">>=>Limit}},done);
configure_attempts(_,_,_) -> {error,transit_sdk_value:error(invalid_argument,capture_budget)}.
followup(C,#request{declaration=#declaration{protocol=P}=Parent,route=Route},Reason,
         #request{declaration=#declaration{protocol=P}=Child}=Next)
        when Reason=:=retry; P=:=http andalso (Reason=:=redirect orelse Reason=:=reconcile orelse Reason=:=cancel) ->
    Before = wire(Parent), After = wire(Child),
    Action = #{<<"parent">>=>Before, <<"reason">>=>atom_to_binary(Reason),
               <<"parent_http_route">>=>case P of http->Route; grpc->null end, <<"first">>=>member(Next,0)},
    action(C,#{<<"followup">>=>Action},{lineage,maps:get(<<"id">>,Before),maps:get(<<"id">>,After),Reason});
followup(_,_,_,_) -> {error,transit_sdk_value:error(invalid_argument,capture_followup)}.
member(#request{declaration=D,route=R,trust=Trust,metadata=M,data=Body},Ordinal) ->
    Protocol = D#declaration.protocol, Key = case Protocol of grpc -> <<"batch">>; http -> <<"body">> end,
    Req = #{atom_to_binary(Protocol)=>#{<<"route">>=>R,<<"metadata">>=>M,Key=>Body}},
    #{<<"capture">>=>wire(D),<<"ordinal">>=>Ordinal,<<"trust_digest">>=>Trust,<<"request">>=>Req}.
prepare_member(C,#request{declaration=D}=Req,Ordinal) when is_integer(Ordinal),Ordinal>=0,Ordinal<D#declaration.max ->
    action(C,#{<<"prepare">>=>member(Req,Ordinal)},{member,Ordinal,D});
prepare_member(_,_,_) -> {error,transit_sdk_value:error(invalid_argument,capture_ordinal)}.
preparation_failure(C,#declaration{}=D) ->
    action(C,#{<<"preparation_failure">>=>wire(D)},{failure,D}).
failure(#{<<"declaration">>:=Decl,<<"proposal">>:=Proposal,<<"input">>:=Input,<<"diagnostic">>:=Diagnostic},D) ->
    #{<<"id">>:=Id,<<"input">>:=Input}=wire(D),
    #{<<"code">>:=<<"exchange.preparation_failed">>,<<"stage">>:=<<"prepare">>,<<"outcome">>:=<<"not_applicable">>,
      <<"evidence">>:=<<"domain_status">>,<<"identity">>:=#{<<"domain">>:=<<"exchange">>,<<"id">>:=Id}}=Diagnostic,
    #{declaration=>digest(Decl),proposal=>digest(Proposal),input=>Input,diagnostic=>Diagnostic}.
action({transit_catalog_client,W,Context,_,_},Action,Check) ->
    case checked(fun()->transit_catalog_value:with_context(Context,fun()->
        transit_catalog_value:validate(<<"CaptureAction">>,Action),
        transit_sdk_value:bytes(transit_sdk_value:encode(Action),524288)
    end) end) of
        {ok,Saved} ->
            case transit_sdk_worker:invoke(W,{signed_capture,Action,Check}) of
                {error,#transit_error{kind=unknown_outcome}=E} -> {uncertain,Saved,E};
                {ok,{preparation_refused,F}} -> {preparation_refused,F};
                Other -> Other
            end;
        Error -> Error
    end.
execute(B,{Action,Check}) ->
    Response = transit_station_bridge:capture(B,Action),
    try case {Check,Response} of
        {done,#{<<"done">> := Empty}} when map_size(Empty)=:=0 -> ok;
        {{lineage,Parent,Child,Reason},#{<<"lineage">> := #{<<"parent">> := Parent,<<"child">> := Child,<<"ordinal">> := Ord,
                <<"decision">> := Decision}=Link}} when is_integer(Ord),Ord>=2,Ord=<16#ffffffff ->
            true = atom_to_binary(Reason) =:= maps:get(<<"reason">>,Decision),
            #{root=>positive(maps:get(<<"root">>,Link)),parent=>positive(Parent),child=>positive(Child),
              ordinal=>Ord,reason=>Reason,policy=>positive(maps:get(<<"policy">>,Decision)),policy_revision=>positive(maps:get(<<"revision">>,Decision)),
              root_digest=>digest(maps:get(<<"root_digest">>,Link)),parent_digest=>digest(maps:get(<<"parent_digest">>,Link)),
              child_digest=>digest(maps:get(<<"child_digest">>,Link)),request_digest=>digest(maps:get(<<"context">>,Decision)),
              root_input=>maps:get(<<"root_input">>,Link)};
        {{failure,_},#{<<"preparation_failure">>:=null}} -> undefined;
        {{failure,D},#{<<"preparation_failure">>:=F}} -> failure(F,D);
        {{member,_,D},#{<<"preparation_failure">>:=F}} -> {preparation_refused,failure(F,D)};
        {{member,N,_},#{<<"prepared">> := #{<<"ordinal">> := N,<<"declaration">> := H,<<"last">> := Last}}} ->
            #{declaration=>digest(H),ordinal=>N,last=>transit_sdk_value:boolean(Last)}
    end catch _:_ ->
        case Check of
            {failure,_} -> transit_sdk_value:fail(incompatible_native,capture_receipt);
            _ -> transit_sdk_value:fail(unknown_outcome,capture_receipt)
        end
    end.
outcome(#{<<"capture">> := D,<<"effect">> := E,<<"attempt">> := A,<<"disposition">> := Disp,
          <<"coverage">> := C,<<"terminal">> := T,<<"failure">> := F}) ->
    Coverage = decode_coverage(C), Effect = optional_number(E), Attempt = optional_number(A),
    Disposition = case Disp of <<"observed">> -> observed; <<"closed_unknown">> -> closed_unknown; <<"not_dispatched">> -> not_dispatched;
        <<"cancelled">> -> cancelled; <<"abandoned">> -> abandoned end,
    Terminal = case T of null -> undefined; #{<<"ordinal">> := Ord,<<"kind">> := K,<<"code">> := Code} ->
        true = Ord+1 =:= maps:get(members,Coverage), #{ordinal=>Ord,kind=>K,code=>Code} end,
    true = Disposition=/=observed orelse (Effect=/=undefined andalso Attempt=/=undefined andalso Terminal=/=undefined),
    Failure = case F of null -> undefined; #{<<"cause">> := #{<<"reason">> := Reason},<<"prefix">> := Prefix} ->
        #{reason=>transit_sdk_value:text(Reason,128),prefix=>decode_coverage(Prefix)} end,
    #{declaration=>digest(D),effect=>Effect,attempt=>Attempt,disposition=>Disposition,
      coverage=>Coverage,terminal=>Terminal,failure=>Failure}.

reference(#declaration{}=D,<<_:256>>=Chain) -> {ok,#reference{declaration=D,chain=Chain}};
reference(_,_) -> {error,transit_sdk_value:error(invalid_argument,replay_chain)}.
save_reference(#reference{declaration=D,chain=Chain}) ->
    transit_sdk_value:encode(#{<<"capture">>=>wire(D),<<"chain">>=>transit_sdk_value:hex(Chain)}).
restore_reference(Saved) -> checked(fun()->
    #{<<"capture">> := D,<<"chain">> := Chain} = V = transit_sdk_value:json(transit_sdk_value:bytes(Saved,16384)),
    true = map_size(V)=:=2, #reference{declaration=declaration(transit_sdk_value:encode(D)),chain=digest(Chain)}
end).
open({transit_catalog_client,W,_,_,_},#reference{}=R,Policy) when Policy=:=captured; Policy=:=require_unredacted ->
    Ref = make_ref(),
    case transit_sdk_worker:invoke(W,{signed_replay,{open,Ref,R,Policy}}) of
        {ok,C} -> {ok,#reader{worker=W,ref=Ref,coverage=C}};
        Error -> Error
    end;
open(_,_,_) -> {error,transit_sdk_value:error(invalid_argument,replay_policy)}.
coverage(#reader{coverage=C}) -> C.
read(#reader{worker=W,ref=Ref}) -> transit_sdk_worker:invoke(W,{signed_replay,{next,Ref}}).
close(#reader{worker=W,ref=Ref}) -> transit_sdk_worker:invoke(W,{signed_replay,{close,Ref}}).

replay(B,{open,Ref,#reference{declaration=D,chain=Chain},Policy},undefined) ->
    Action = #{<<"open">>=>#{<<"capture">>=>wire(D),<<"chain">>=>transit_sdk_value:hex(Chain),<<"policy">>=>atom_to_binary(Policy)}},
    #{<<"opened">> := #{<<"scope">> := Scope,<<"coverage">> := C}} = transit_station_bridge:replay(B,Action),
    positive(Scope),
    try
        #{chain := Chain} = Coverage = decode_coverage(C),
        {{ok,Coverage},#cursor{ref=Ref,scope=Scope,coverage=Coverage,protocol=protocol(D)}}
    catch Class:Reason:Stack ->
        catch transit_station_bridge:replay(B,#{<<"close">>=>Scope}), erlang:raise(Class,Reason,Stack)
    end;
replay(_,{open,_,_,_},C) -> {{error,transit_sdk_value:error(busy,replay_cursor)},C};
replay(B,{close,Ref},#cursor{ref=Ref,scope=Scope}) ->
    #{<<"closed">> := _} = transit_station_bridge:replay(B,#{<<"close">>=>Scope}), {{ok,ok},undefined};
replay(B,{next,Ref},#cursor{ref=Ref,scope=Scope,ended=false}=C) ->
    case transit_sdk_value:protect(fun()->next(transit_station_bridge:replay(B,#{<<"next">>=>Scope}),C) end) of
        {ok,Pair} -> Pair;
        Error -> {Error,C#cursor{ended=true}}
    end;
replay(_,_,C) -> {{error,transit_sdk_value:error(closed,replay_cursor)},C}.

next(#{<<"member">> := #{<<"ordinal">> := Ord,<<"kind">> := Kind,<<"bytes">> := Blob}},
     #cursor{protocol=P,ordinal=Ord,bytes=Previous,coverage=#{members:=Members,bytes:=Total}}=C) ->
    #{<<"base64">> := Encoded} = Blob, Bytes = base64:decode(transit_sdk_value:bytes(Encoded,21848)),
    true = byte_size(Bytes)=<16384 andalso base64:encode(Bytes)=:=Encoded,
    Label = maps:get(atom_to_binary(P),Kind), Size = Previous+byte_size(Bytes),
    true = Ord<Members andalso Size=<Total,
    {{ok,{member,#{ordinal=>Ord,protocol=>P,kind=>Label,data=>Bytes}}},C#cursor{ordinal=Ord+1,bytes=Size}};
next(#{<<"complete">> := #{<<"coverage">> := Raw,<<"terminal">> := Terminal}},
     #cursor{protocol=P,ordinal=N,bytes=Size,coverage=Coverage}=C) ->
    Coverage = decode_coverage(Raw), #{members:=N,bytes:=Size} = Coverage,
    #{<<"status">> := Status} = maps:get(atom_to_binary(P),Terminal),
    case P of http -> transit_sdk_value:integer(Status,200,599); grpc -> transit_sdk_value:integer(Status,0,16) end,
    {{ok,{complete,#{protocol=>P,status=>Status,coverage=>Coverage}}},C#cursor{ended=true}}.
decode_coverage(#{<<"members">> := N,<<"bytes">> := Size,<<"chain">> := Chain}) ->
    #{members=>uint32(N),bytes=>transit_sdk_value:wide(Size),chain=>digest(Chain)}.
optional_number(null) -> undefined;
optional_number(V) -> positive(V).
digest(V) -> B = transit_sdk_value:unhex(V,32), true = byte_size(B)=:=32, B.
positive(V) -> transit_sdk_value:integer(transit_sdk_value:wide(V),1,(1 bsl 64)-1).
uint32(V) -> transit_sdk_value:integer(V,0,(1 bsl 32)-1).
blob(B,Bound) -> #{<<"base64">>=>base64:encode(transit_sdk_value:bytes(B,Bound))}.
checked(F) -> transit_sdk_value:protect(fun()->try F() catch _:_ -> transit_sdk_value:fail(invalid_argument,capture_value) end end).
