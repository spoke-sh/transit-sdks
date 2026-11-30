%% Independent signed requester for retained finite query results.
-module(transit_retained).
-include("transit_catalog.hrl").
-export([open/4, close/1, reference/5, initial/0, prepare_read/3, prepare_read_pair/4, prepare_status/2, prepare_select/6, publish_select/2, prepare_cancel/2, send/2]).
-export([open/2, execute/2, evidence/1]).
-record(client, {worker}).
-record(state, {bridge}).
-record(reference, {slot, authority, kind}).

open(Config,Credential,Connection,ResultUrl) ->
    case transit_sdk_worker:open(?MODULE,{Config,Credential,Connection,ResultUrl},false) of
        {ok,Worker} -> {ok,#client{worker=Worker}};
        Error -> Error
    end.
open({Config,Credential,Connection,ResultUrl},_) ->
    #state{bridge=transit_station_bridge:retained(Config,Credential,transit_catalog_value:connection(Connection,Credential),ResultUrl)}.
close(#client{worker=W}) -> transit_sdk_worker:close(W);
close(#state{bridge=B}) -> transit_station_bridge:close(B).
evidence(_) -> undefined.

json(Data) -> transit_sdk_value:json(transit_sdk_value:bytes(Data,16384),96).
u64(N) -> transit_sdk_value:integer(N,0,18446744073709551615).
positive(N) -> transit_sdk_value:integer(N,1,18446744073709551615).
digest(Bytes) when is_binary(Bytes), byte_size(Bytes)=:=32 -> Bytes;
digest(_) -> transit_sdk_value:fail(invalid_argument,retained_digest).
reference(Saved,Database,Schema,Object,Kind) ->
    transit_sdk_value:protect(fun() ->
        Slot=json(Saved),
        #{<<"definition">>:=Definition,<<"store">>:=Store,<<"upload">>:=Upload,
          <<"job">>:=Job,<<"source">>:=Ordinal,<<"request">>:=Request}=Slot,
        true=map_size(Slot)=:=6,
        Definition=maps:get(<<"definition">>,transit_sdk_value:contract(transit_station_sdk)),
        #transit_catalog_interpretation{object=StoreObject}=transit_catalog_value:interpretation(Store),
        #transit_catalog_object{scope=Scope,branch=Branch}=StoreObject,
        case Upload of null -> ok; _ ->
            #transit_catalog_interpretation{object=Other}=transit_catalog_value:interpretation(Upload),
            #transit_catalog_object{scope=Scope,branch=Branch}=Other, true=Other=/=StoreObject
        end,
        Scope=transit_catalog_value:parse_scope(maps:get(<<"scope">>,Job)),
        positive(transit_sdk_value:wide(maps:get(<<"operation">>,Job))),
        transit_sdk_value:counter(maps:get(<<"principal">>,Job),0),
        transit_sdk_value:integer(Ordinal,0,16#ffffffff), transit_catalog_value:content(Request),
        true=lists:member(Kind,[table,kv,document]),
        true=length(lists:usort([Database,Schema,Object]))=:=3,
        #reference{slot=Slot,authority=#{<<"database">>=>integer_to_binary(positive(Database)),
            <<"schema">>=>integer_to_binary(positive(Schema)),<<"table">>=>integer_to_binary(positive(Object))},kind=atom_to_binary(Kind,utf8)}
    end).

initial() -> #{index=>0,rows=>0,previous=><<0:256>>,done=>false,source=>undefined}.
cursor(#{index:=Index,rows:=Rows,previous:=Previous,done:=Done,source:=Source}=C) ->
    true=map_size(C)=:=5,
    Bound=case Index of
        0 -> true=C=:=initial(), null;
        _ -> #{basis:=Basis,schema:=Schema}=Source,
             #{<<"basis">>=>transit_sdk_value:hex(digest(Basis)),<<"schema">>=>transit_sdk_value:hex(digest(Schema))}
    end,
    #{<<"index">>=>integer_to_binary(u64(Index)),<<"rows">>=>integer_to_binary(u64(Rows)),
      <<"previous">>=>transit_sdk_value:hex(digest(Previous)),<<"done">>=>transit_sdk_value:boolean(Done),<<"source">>=>Bound}.

prepare_read(#client{worker=W},#reference{}=R,C) -> transit_sdk_worker:invoke(W,{read,R,C}).
prepare_read_pair(#client{worker=W},#reference{slot=S}=A,#reference{slot=S}=B,C) ->
    transit_sdk_worker:invoke(W,{read_pair,A,B,C});
prepare_read_pair(_,_,_,_) -> {error,invalid_reference}.
prepare_status(#client{worker=W},[#reference{}=A]) -> transit_sdk_worker:invoke(W,{status,[A]});
prepare_status(#client{worker=W},[#reference{slot=S}=A,#reference{slot=S}=B]) -> transit_sdk_worker:invoke(W,{status,[A,B]});
prepare_status(_,_) -> {error,invalid_reference}.
prepare_cancel(#client{worker=W},#reference{}=R) -> transit_sdk_worker:invoke(W,{cancel,R}).
prepare_select(#client{worker=W},Queue,Source,Sql,Parameters,Operations) ->
    transit_sdk_worker:invoke(W,{prepare_select,Queue,Source,Sql,Parameters,Operations}).
publish_select(#client{worker=W},Saved) -> transit_sdk_worker:invoke(W,{publish_select,Saved}).
send(#client{worker=W},Saved) -> transit_sdk_worker:invoke(W,{send,Saved}).

execute(Request,#state{bridge=Bridge}=State) ->
    {Action,Cancel}=case Request of
        {read,#reference{slot=Slot,authority=Authority,kind=Kind},Cursor} ->
            {#{<<"read">>=>#{<<"slot">>=>Slot,<<"authority">>=>Authority,<<"kind">>=>Kind,<<"cursor">>=>cursor(Cursor)}},false};
        {read_pair,#reference{slot=Slot,authority=A,kind=AK},#reference{slot=Slot,authority=B,kind=BK},Cursor} ->
            Sources=[#{<<"authority">>=>A,<<"kind">>=>AK},#{<<"authority">>=>B,<<"kind">>=>BK}],
            {#{<<"read_pair">>=>#{<<"slot">>=>Slot,<<"sources">>=>Sources,<<"cursor">>=>cursor(Cursor)}},false};
        {status,[#reference{slot=Slot}|_]=Refs} ->
            Sources=[#{<<"authority">>=>A,<<"kind">>=>K} || #reference{authority=A,kind=K} <- Refs],
            {#{<<"status">>=>#{<<"slot">>=>Slot,<<"sources">>=>Sources}},false};
        {cancel,#reference{slot=Slot,authority=Authority}} ->
            {#{<<"cancel">>=>#{<<"slot">>=>Slot,<<"database">>=>maps:get(<<"database">>,Authority)}},false};
        {prepare_select,Queue,Source,Sql,Parameters,#{job:=Job,pin:=Pin,append:=Append}=Ops} ->
            Originals=case maps:find(release,Ops) of {ok,Release}->[Job,Pin,Release,Append]; error->[Job,Pin,Append] end,
            true=map_size(Ops)=:=length(Originals), true=length(lists:usort(Originals))=:=length(Originals),
            Ids=maps:from_list([{atom_to_binary(K,utf8),integer_to_binary(positive(V))} || {K,V} <- maps:to_list(Ops)]),
            Values=[case P of null -> null; _ -> transit_logical:atom_wire(P) end || P <- Parameters],
            Input=#{<<"queue">>=>transit_sdk_value:json(transit_sdk_value:bytes(Queue,65536),96),
                    <<"source">>=>transit_sdk_value:json(transit_sdk_value:bytes(Source,65536),96),
                    <<"sql">>=>transit_sdk_value:bytes(Sql,65536),<<"parameters">>=>Values,<<"operations">>=>Ids},
            {#{<<"prepare_select">>=>Input},false};
        {publish_select,Saved} ->
            {#{<<"publish_select">>=>transit_sdk_value:bytes(Saved,65536)},true};
        {send,Saved} ->
            Cancelled=case maps:get(<<"action">>,json(Saved)) of
                #{<<"status">>:=_}=Tag when map_size(Tag)=:=1 -> false;
                #{<<"cancel">>:=_}=Tag when map_size(Tag)=:=1 -> true;
                #{<<"read">>:=_}=Tag when map_size(Tag)=:=1 -> false
            end,
            {#{<<"send">>=>Saved},Cancelled}
    end,
    #{<<"retained">>:=Reply}=transit_station_bridge:unified_query(Bridge,#{<<"retained">>=>Action},Cancel),
    {{ok,reply(Reply,Request,Cancel)},State}.
reply(#{<<"selection">>:=Value},{prepare_select,_,_,_,_,_},false) ->
    #{<<"saved">>:=Saved,<<"slot">>:=Slot,<<"authority">>:=#{<<"database">>:=Db,<<"schema">>:=Schema,<<"table">>:=Object}}=Value,
    SlotBytes=transit_sdk_value:encode(Slot),
    Database=transit_sdk_value:wide(Db), Namespace=transit_sdk_value:wide(Schema), Table=transit_sdk_value:wide(Object),
    Kind=case maps:get(<<"kind">>,Value) of <<"document">>->document; <<"kv">>->kv; <<"table">>->table end,
    {ok,Ref}=reference(SlotBytes,Database,Namespace,Table,Kind),
    #{saved=>transit_sdk_value:bytes(Saved,65536),reference=>Ref,slot=>SlotBytes,
      database=>Database,schema=>Namespace,object=>Table,kind=>Kind};
reply(#{<<"enqueued">>:=Receipt},{publish_select,_},true) ->
    #{<<"append">>:=#{<<"operation">>:=#{<<"operation">>:=Op},<<"kind">>:=<<"queue">>,<<"producer">>:=null,
      <<"capture">>:=null,<<"rows">>:=<<"1">>},<<"first">>:=F,<<"next">>:=N,<<"accepted">>:=At}=Receipt,
    First=transit_sdk_value:wide(F), Next=transit_sdk_value:wide(N), true=Next=:=First+1,
    Position=transit_catalog_value:position(At), true=Position#transit_catalog_position.next_lsn>0,
    #{operation=>positive(transit_sdk_value:wide(Op)),first=>First,next=>Next,accepted=>Position};
reply(#{<<"prepared">>:=Signed},Request,false) when element(1,Request)=/=send ->
    transit_sdk_value:bytes(Signed,16384);
reply(#{<<"phase">>:=<<"complete">>},{send,_},_) -> complete;
reply(#{<<"phase">>:=<<"cancelled">>},{send,_},_) -> cancelled;
reply(#{<<"phase">>:=<<"running">>},{send,_},false) -> running;
reply(#{<<"phase">>:=<<"rejected">>},{send,_},_) -> rejected;
reply(#{<<"page">>:=Page},{send,_},false) ->
    #{<<"commitments">>:=Members,<<"cursor">>:=C,<<"basis">>:=Basis,<<"schema">>:=Schema,<<"rows">>:=Count,<<"total">>:=End,<<"arrow">>:=#{<<"base64">>:=Encoded}}=Page,
    #{<<"source">>:=#{<<"basis">>:=Basis,<<"schema">>:=Schema},<<"done">>:=Done,<<"rows">>:=R,<<"index">>:=I,<<"previous">>:=P}=C,
    Rows=transit_sdk_value:wide(R), Total=case {End,Done} of {null,false} -> undefined; {R,true} -> Rows end,
    Raw=base64:decode(transit_sdk_value:bytes(Encoded,87384)), Encoded=base64:encode(Raw),
    Commitments=case Members of
        null -> [];
        [First,Second] -> [digest(transit_sdk_value:unhex(H,32)) || H <- [First,Second]]
    end,
    #{commitments=>Commitments,arrow=>transit_sdk_value:bytes(Raw,65536),rows=>transit_sdk_value:integer(Count,0,255),total=>Total,
      cursor=>#{index=>positive(transit_sdk_value:wide(I)),rows=>Rows,done=>Done,previous=>digest(transit_sdk_value:unhex(P,32)),
                source=>#{basis=>digest(transit_sdk_value:unhex(Basis,32)),schema=>digest(transit_sdk_value:unhex(Schema,32))}}}.
