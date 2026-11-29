%% Signed callbacks over the catalog client's joined worker.
-module(transit_behavior).
-include("transit_catalog.hrl").
-export([restore/1,save/1,connection/1,principal/1,pid/1,table_name/1,bind/2,bootstrap/1,
         progress/1,retry_blocked/1,release_input/2,step/3,execute/3]).
-export([input/1,get/2,put/3,delete/2,journal/2,emit/2,read_table/2,table/3,
         document_head/2,change_document/6,write_document/2,delete_document/2,
         freeze_request/2,complete_preparation/2,complete_caller/2,cast/3,call/5,reply/3,waiting/2,cancel_wait/2]).
-record(binding,{saved,connection,principal,actor,activation}).
-record(session,{worker,binding}).
-record(turn,{owner,ref,active,event}).
-opaque binding() :: #binding{}.
-opaque session() :: #session{}.
-opaque turn() :: #turn{}.
-export_type([binding/0,session/0,turn/0]).

restore(Saved) ->
    transit_sdk_value:protect(fun() ->
        try
            Data = transit_sdk_value:bytes(Saved,65536),
            Binding = transit_sdk_value:json(Data,96),
            transit_catalog_value:validate(<<"BehaviorAction">>,#{<<"bind">> => Binding}),
            #{<<"actor">> := Actor, <<"activation">> := Activation} = Binding,
            #{<<"connection">> := Conn, <<"definition">> := Definition, <<"pid">> := Pid,
              <<"workload">> := Workload, <<"workload_policy">> := Policy, <<"code">> := Code} = Actor,
            Definition = transit_catalog_value:definition(),
            Connection = transit_catalog_value:parse_connection(Conn),
            #{<<"scope">> := #{<<"realm">> := Realm}, <<"principal">> := Principal} = Conn,
            #{<<"realm">> := R, <<"principal">> := P, <<"generation">> := G, <<"input">> := null,
              <<"pid">> := Pid, <<"code">> := Code, <<"workload">> := ActiveWorkload} = Activation,
            true = case Policy of
                <<"fixed">> -> Workload =:= ActiveWorkload;
                <<"provider_activation">> -> Workload =:= null andalso ActiveWorkload =/= null
            end,
            Realm = positive(R), Principal = transit_sdk_value:wide(P), positive(G), positive(Pid),
            #binding{saved=Data,connection=Connection,principal=Principal,actor=Actor,activation=Activation}
        catch _:_ -> transit_sdk_value:fail(invalid_argument,behavior_binding) end
    end).
save(#binding{saved=Saved}) -> Saved.
connection(#binding{connection=C}) -> C.
principal(#binding{principal=P}) -> P.
pid(#binding{actor=#{<<"pid">> := P}}) -> positive(P).
table_name(#binding{actor=#{<<"table_name">> := N}}) -> N.
bind({transit_catalog_client,Worker,_,C,P},#binding{connection=C,principal=P}=B) ->
    S = #session{worker=Worker,binding=B},
    case request(S,bind) of {ok,ok} -> {ok,S}; Error -> Error end;
bind(_,_) -> {error,transit_sdk_value:error(invalid_argument,behavior_connection)}.
bootstrap(S) -> request(S,bootstrap).
progress(S) -> request(S,inspect).
retry_blocked(S) -> request(S,retry_blocked).
release_input(S,T) when is_integer(T),T>0,T<1 bsl 64 -> request(S,{release,T});
release_input(_,_) -> {error,transit_sdk_value:error(invalid_argument,claim_turn)}.
step(S,Failure,Callback) when (Failure =:= stop orelse Failure =:= block_input),is_function(Callback,1) ->
    request(S,{step,Failure,Callback});
step(_,_,_) -> {error,transit_sdk_value:error(invalid_argument,behavior_handler)}.
request(#session{worker=W,binding=B},Action) ->
    case transit_sdk_worker:invoke(W,{signed_behavior,B,Action}) of
        {error,#transit_error{kind=unknown_outcome}=E} ->
            Claim = case Action of {release,T} -> T; _ -> undefined end,
            {uncertain,B,Claim,E};
        Reply -> Reply
    end.

execute(Bridge,B,{step,Failure,Callback}) ->
    case send(Bridge,open,atom_to_binary(Failure),true) of
        #{<<"result">> := Result} -> {ok,result(Result)};
        #{<<"ready">> := Event} -> callback(Bridge,B,Event,Callback)
    end;
execute(Bridge,#binding{actor=A,activation=X},bind) -> done(send(Bridge,bind,#{<<"actor">>=>A,<<"activation">>=>X},false));
execute(Bridge,_,inspect) ->
    #{<<"state">> := S} = send(Bridge,inspect,#{},false),
    {ok,#{declaration=>fixed(maps:get(<<"declaration">>,S),32),
          initialized=>maps:get(<<"initialized">>,S),next_turn=>positive(maps:get(<<"next_turn">>,S)),
          completed=>transit_sdk_value:wide(maps:get(<<"completed">>,S)),blocked=>maps:get(<<"blocked">>,S),
          retired=>maps:get(<<"retired">>,S),pending=>operation(maps:get(<<"pending">>,S))}};
execute(Bridge,#binding{actor=Actor,principal=P,connection=C},{release,T}) ->
    #{<<"released">> := Receipt} = send(Bridge,release_input,integer_to_binary(T),true),
    try
        #{<<"accepted">> := Pos, <<"release">> := #{<<"operation">> := Op, <<"claim">> := Claim}} = Receipt,
        #{<<"accepted">> := Previous, <<"claim">> := #{<<"target">> := Inbox}} = Claim,
        Inbox = maps:get(<<"inbox">>,Actor),
        #{scope := Scope,principal := P} = operation(Op), Scope = C#transit_catalog_connection.scope,
        Now = transit_catalog_value:position(Pos), Old = transit_catalog_value:position(Previous),
        true = later(Now,Old), {ok,Now}
    catch _:_ -> transit_sdk_value:fail(unknown_outcome,release_receipt) end;
execute(Bridge,_,Action) when Action =:= bootstrap; Action =:= retry_blocked -> done(send(Bridge,Action,#{},true)).

callback(Bridge,#binding{actor=Actor,activation=Activation}=B,Event,Fun) ->
    #{<<"scope">> := Scope, <<"source">> := #{<<"target">> := Inbox,<<"operation">> := SourceOp}, <<"claim_turn">> := ClaimText} = Event,
    Claim = positive(ClaimText),
    #{<<"principal">> := P, <<"generation">> := G, <<"turn">> := TurnText} = Scope,
    #{<<"principal">> := P, <<"generation">> := G} = Activation, Inbox = maps:get(<<"inbox">>,Actor),
    fixed(maps:get(<<"handle">>,Scope),16), fixed(maps:get(<<"declaration">>,Scope),32),
    #{scope := SourceScope} = operation(SourceOp), SourceScope = (B#binding.connection)#transit_catalog_connection.scope,
    true = Claim =< positive(TurnText),
    Ref = make_ref(), Active = atomics:new(1,[]), atomics:put(Active,1,1),
    Turn = #turn{owner=self(),ref=Ref,active=Active,event=Event},
    erlang:put({?MODULE,Ref},{Bridge,Scope,maps:get(<<"document">>,Actor)}),
    Handled = try Fun(Turn) of
        ok -> ok;
        {ok,_} -> ok;
        {error,#transit_error{}=HandlerError} -> {error,HandlerError};
        _ -> {error,transit_sdk_value:error(handler,callback)}
    catch
        throw:{transit_sdk,ThrownError} -> {error,ThrownError};
        _:_ -> {error,transit_sdk_value:error(handler,callback)}
    after atomics:put(Active,1,0),erase({?MODULE,Ref}) end,
    Action = case Handled of ok -> finish; _ -> fail end,
    try send(Bridge,Action,Scope,true) of
        #{<<"result">> := R} when Handled =:= ok -> {ok,result(R)};
        #{<<"result">> := _} -> Handled
    catch throw:{transit_sdk,#transit_error{kind=unknown_outcome}=E} -> {uncertain,B,Claim,E} end.

send(Bridge,Key,Value,Mutation) -> transit_station_bridge:behavior(Bridge,#{atom_to_binary(Key)=>Value},Mutation).
done(#{<<"done">> := _}) -> {ok,ok}.
result(R) -> known(R,[idle,committed,recovering,blocked]).
known(Value,Allowed) ->
    case [K || K <- Allowed, atom_to_binary(K) =:= Value] of
        [One] -> One; _ -> transit_sdk_value:fail(incompatible_native,behavior_tag)
    end.
positive(Text) -> transit_sdk_value:integer(transit_sdk_value:wide(Text),1,(1 bsl 64)-1).
decimal(N) -> integer_to_binary(transit_sdk_value:integer(N,1,(1 bsl 64)-1)).
fixed(H,N) -> B = transit_sdk_value:unhex(H,N), true = byte_size(B) =:= N, B.
later(#transit_catalog_position{partition=P,next_lsn=N},#transit_catalog_position{partition=P,next_lsn=O}) -> N>O;
later(_,_) -> false.
operation(null) -> undefined;
operation(#{<<"scope">> := S,<<"principal">> := P,<<"operation">> := O}) ->
    #{scope=>transit_catalog_value:parse_scope(S),principal=>P,operation=>positive(O)}.
blob(B) -> #{<<"base64">>=>base64:encode(transit_sdk_value:bytes(B,65536))}.
bytes(#{<<"base64">> := Encoded}) ->
    B = base64:decode(transit_sdk_value:bytes(Encoded,87384)),
    true = base64:encode(B) =:= Encoded, transit_sdk_value:bytes(B,65536).
input(#turn{event=E}) ->
    #{kind=>known(maps:get(<<"kind">>,E),[cast,call,reply,cancel,timeout]),body=>bytes(maps:get(<<"input">>,E)),
      origin=>origin(maps:get(<<"origin">>,E)),claim_turn=>positive(maps:get(<<"claim_turn">>,E)),
      turn=>positive(maps:get(<<"turn">>,maps:get(<<"scope">>,E))),correlation=>transit_sdk_value:wide(maps:get(<<"correlation">>,E))}.
origin(null) -> undefined;
origin(#{<<"actor">> := #{<<"realm">> := R,<<"pid">> := P,<<"generation">> := G,<<"principal">> := U,
                        <<"code">> := Code,<<"workload">> := Workload,<<"transaction">> := Op}}) ->
    {actor,#{realm=>positive(R),pid=>positive(P),generation=>positive(G),principal=>transit_sdk_value:wide(U),
             code=>Code,workload=>Workload,transaction=>operation(Op)}};
origin(#{<<"external">> := P}) -> {external,transit_sdk_value:wide(P)};
origin(#{<<"observer">> := P}) -> {observer,transit_sdk_value:wide(P)}.
access(#turn{owner=Owner,ref=Ref,active=Active},Fun) ->
    transit_sdk_value:protect(fun() ->
        case {atomics:get(Active,1),self() =:= Owner} of
            {0,_} -> transit_sdk_value:fail(turn_expired,behavior_scope);
            {1,false} -> transit_sdk_value:fail(busy,behavior_owner);
            {1,true} ->
                {Bridge,Scope,Document} = erlang:get({?MODULE,Ref}),
                Fun(fun(Work) -> send(Bridge,apply,#{<<"scope">>=>Scope,<<"work">>=>Work},false) end,Document)
        end
    end).
work(T,Key,Value,Tag,Read) ->
    access(T,fun(Apply,_) -> Response = Apply(#{atom_to_binary(Key)=>Value()}), Read(maps:get(atom_to_binary(Tag),Response)) end).
write(T,K,V) -> work(T,K,V,done,fun(_)->ok end).
get(T,K) -> work(T,get,fun()->blob(K) end,value,fun(null)->undefined; (V)->bytes(V) end).
put(T,K,V) -> write(T,put,fun()->#{<<"key">>=>blob(K),<<"value">>=>blob(V)} end).
delete(T,K) -> write(T,delete,fun()->blob(K) end).
journal(T,V) -> write(T,journal,fun()->blob(V) end).
emit(T,V) -> write(T,emit,fun()->blob(V) end).
parameter(undefined) -> null;
parameter({Type,Atom}) -> #{<<"type">>=>transit_logical:type_wire(Type),<<"atom">>=>transit_logical:atom_wire(Atom)}.
table(T,Sql,Params) ->
    write(T,table,fun()->true = length(Params)=<128,
        #{<<"sql">>=>transit_sdk_value:text(Sql,65536),<<"parameters">>=>[parameter(P)||P<-Params]} end).
read_table(T,Key) ->
    work(T,read_table,fun()->true = length(Key)>0 andalso length(Key)=<128,
        [#{<<"field">>=>transit_logical:field_wire(F),<<"cell">>=>transit_logical:cell_wire(C)}||{F,C}<-strict_pairs(Key)]
    end,row,fun(null)->undefined; (Rows)->[{transit_logical:field_from_wire(maps:get(<<"field">>,R)),
                                         transit_logical:cell_from_wire(maps:get(<<"cell">>,R))}||R<-Rows] end).
strict_pairs(Values) -> true = lists:all(fun({_,_})->true; (_)->false end,Values), Values.
document_head(T,Id) ->
    access(T,fun(Apply,Selected) ->
        true = is_map(Selected), Identity = transit_document:identity(Id),
        #{<<"document_head">> := Head} = Apply(#{<<"document_head">>=>Identity}),
        transit_document:head(Head,Selected,Identity)
    end).
change_document(T,Id,Epoch,Base,Change,Bound) ->
    write(T,document_change,fun()->transit_document:proposal(Id,Epoch,Base,Change,Bound) end).
write_document(T,Prepared) -> write(T,document_mutation,fun()->transit_document:prepared(Prepared) end).
delete_document(T,Head) ->
    access(T,fun(Apply,Selected) ->
        #{<<"done">> := _} = Apply(#{<<"document_delete">>=>transit_document:live_cut(Head,Selected)}), ok end).
message(#binding{actor=A},Bytes) -> #{<<"inbox">>=>maps:get(<<"inbox">>,A),<<"pid">>=>maps:get(<<"pid">>,A),<<"payload">>=>blob(Bytes)}.
cast(T,Peer,Bytes) -> write(T,cast,fun()->message(Peer,Bytes) end).
reply(T,#binding{actor=A},Bytes) ->
    write(T,reply,fun()->#{<<"inbox">>=>maps:get(<<"inbox">>,A),<<"payload">>=>blob(Bytes)} end).
call(T,Peer,Bytes,Deadline,Observer) ->
    work(T,call,fun()->#{<<"message">>=>message(Peer,Bytes),<<"deadline_ms">>=>optional(Deadline),<<"observer">>=>optional(Observer)} end,
         correlation,fun positive/1).
optional(undefined) -> null;
optional(V) -> decimal(V).
waiting(T,Correlation) -> work(T,waiting,fun()->decimal(Correlation) end,waiting,fun(null)->undefined; (V)->V end).
cancel_wait(T,Correlation) -> write(T,cancel_wait,fun()->decimal(Correlation) end).

freeze_request(T,D) -> write(T,freeze_request,fun()->transit_capture:wire(D) end).
complete_preparation(T,D) -> work(T,complete_preparation,fun()->transit_capture:wire(D) end,not_dispatched,fun(V)->transit_capture:failure(V,D) end).
complete_caller(T,D) -> work(T,complete_caller,fun()->transit_capture:wire(D) end,outcome,fun transit_capture:outcome/1).
