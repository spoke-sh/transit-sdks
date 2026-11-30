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
            #{<<"signed">>:=Signed} ->
                {ok,Reply}=Api:send(Client,Signed),
                case Reply of
                    Phase when is_atom(Phase) -> #{phase=>atom_to_binary(Phase,utf8)};
                    #{commitments:=Members,arrow:=Arrow,rows:=Rows,total:=Total,cursor:=Next} ->
                        #{commitments=>[binary:encode_hex(M,lowercase) || M <- Members],arrow=>base64:encode(Arrow),count=>Rows,total=>case Total of undefined -> null; _ -> integer_to_binary(Total) end,cursor=>wire(Next)}
                end;
            #{<<"reference">>:=#{<<"slot">>:=Slot,<<"authority">>:=A},<<"action">>:=Action} ->
                #{<<"database">>:=D,<<"schema">>:=S,<<"table">>:=T}=A,
                {ok,Ref}=Api:reference(iolist_to_binary(json:encode(Slot)),binary_to_integer(D),binary_to_integer(S),binary_to_integer(T),table),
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
