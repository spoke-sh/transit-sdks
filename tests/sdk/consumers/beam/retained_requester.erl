-module(retained_requester).
-include_lib("transit_station_sdk/include/transit_catalog.hrl").
-export([main/1]).
main(Api) ->
    In=json:decode(iolist_to_binary(io:get_line(""))),
    #{<<"url">>:=Url,<<"result">>:=Result,<<"seed">>:=Seed,<<"connection">>:=C}=maps:get(<<"config">>,In),
    Connection=#transit_catalog_connection{scope=#transit_catalog_scope{resource=#transit_resource{realm=Realm}}}=transit_catalog_value:parse_connection(C),
    Config=#transit_config{url=Url,profile=native_v1,timeout_ms=30000},
    Identity=#transit_credential{realm=Realm,principal=maps:get(<<"principal">>,C),seed_file=Seed},
    {ok,Client}=Api:open(Config,Identity,Connection,Result),
    try
        Out=case In of
            #{<<"action">>:=<<"prepare_select">>,<<"queue">>:=Queue,<<"source">>:=Source,<<"sql">>:=Sql,<<"operations">>:=Ids} ->
                Ops=maps:from_list([{K,binary_to_integer(maps:get(atom_to_binary(K,utf8),Ids))} || K <- [job,pin,release,append], maps:is_key(atom_to_binary(K,utf8),Ids)]),
                {ok,#{saved:=Saved,slot:=Slot,database:=D,schema:=S,object:=T,kind:=Kind}}=Api:prepare_select(Client,
                    iolist_to_binary(json:encode(Queue)),iolist_to_binary(json:encode(Source)),Sql,[{boolean,V} || V <- maps:get(<<"parameters">>,In)],Ops),
                #{saved=>Saved,reference=>#{slot=>json:decode(Slot),kind=>atom_to_binary(Kind,utf8),authority=>#{
                    database=>integer_to_binary(D),schema=>integer_to_binary(S),table=>integer_to_binary(T)}}};
            #{<<"action">>:=<<"publish_select">>,<<"saved">>:=Saved} ->
                {ok,#{operation:=Op,first:=First,next:=Next,accepted:=#transit_catalog_position{partition=P,next_lsn=Lsn}}}=Api:publish_select(Client,Saved),
                #{operation=>integer_to_binary(Op),first=>integer_to_binary(First),next=>integer_to_binary(Next),
                  accepted=>#{partition=>integer_to_binary(P),next_lsn=>integer_to_binary(Lsn)}};
            #{<<"signed">>:=Signed} ->
                {ok,Reply}=Api:send(Client,Signed),
                case Reply of
                    Phase when is_atom(Phase) -> #{phase=>atom_to_binary(Phase,utf8)};
                    #{commitments:=Members,arrow:=Arrow,rows:=Rows,total:=Total,cursor:=Next} ->
                        #{commitments=>[binary:encode_hex(M,lowercase) || M <- Members],arrow=>base64:encode(Arrow),count=>Rows,total=>case Total of undefined -> null; _ -> integer_to_binary(Total) end,cursor=>wire(Next)}
                end;
            #{<<"reference">>:=#{<<"slot">>:=Slot,<<"authority">>:=A},<<"action">>:=Action} ->
                #{<<"database">>:=D,<<"schema">>:=S,<<"table">>:=T}=A,
                Kind=case maps:get(<<"kind">>,maps:get(<<"reference">>,In),<<"table">>) of <<"table">> -> table; <<"kv">> -> kv; <<"document">> -> document end,
                {ok,Ref}=Api:reference(iolist_to_binary(json:encode(Slot)),binary_to_integer(D),binary_to_integer(S),binary_to_integer(T),Kind),
                {ok,Work}=case Action of
                    Action when Action=:=<<"read">>; Action=:=<<"status">> -> Cursor=case maps:get(<<"cursor">>,In,null) of null->Api:initial(); Prev->cursor(Prev) end,
                                 case maps:get(<<"secondary">>,maps:get(<<"reference">>,In),null) of
                                     null when Action=:=<<"status">> -> Api:prepare_status(Client,[Ref]);
                                     null -> Api:prepare_read(Client,Ref,Cursor);
                                     #{<<"database">>:=BD,<<"schema">>:=BS,<<"table">>:=BT} ->
                                         {ok,Second}=Api:reference(iolist_to_binary(json:encode(Slot)),binary_to_integer(BD),binary_to_integer(BS),binary_to_integer(BT),kv),
                                         case Action of
                                             <<"status">> -> Api:prepare_status(Client,[Ref,Second]);
                                             <<"read">> -> Api:prepare_read_pair(Client,Ref,Second,Cursor)
                                         end
                                 end;
                    <<"cancel">> -> Api:prepare_cancel(Client,Ref)
                end,
                #{signed=>Work}
        end,
        io:put_chars([json:encode(Out),"\n"])
    after Api:close(Client) end.

cursor(#{<<"index">>:=I,<<"rows">>:=R,<<"previous">>:=P,<<"done">>:=D,<<"basis">>:=B,<<"schema">>:=S}) ->
    #{index=>binary_to_integer(I),rows=>binary_to_integer(R),previous=>binary:decode_hex(P),done=>D,
      source=>#{basis=>binary:decode_hex(B),schema=>binary:decode_hex(S)}}.
wire(#{index:=I,rows:=R,previous:=P,done:=D,source:=#{basis:=B,schema:=S}}) ->
    #{index=>integer_to_binary(I),rows=>integer_to_binary(R),previous=>binary:encode_hex(P,lowercase),done=>D,
      basis=>binary:encode_hex(B,lowercase),schema=>binary:encode_hex(S,lowercase)}.
