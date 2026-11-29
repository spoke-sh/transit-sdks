-module(transit_example_table_service).
-export([handle/2]).

handle(Turn,Binding) ->
    #{kind:=cast,body:=Body} = transit_behavior:input(Turn),
    {ok,Change} = transit_example_query_service_codec:decode(Body),
    Name = binary:replace(transit_behavior:table_name(Binding),<<"\"">>,<<"\"\"">>,[global]),
    Table = <<$\",Name/binary,$\">>,
    {Sql,Parameters} = case Change of
        {insert,K,V} -> {<<"INSERT INTO ",Table/binary," (id, value) VALUES ($1, $2)">>,[parameter(K),parameter(V)]};
        {update,K,V} -> {<<"UPDATE ",Table/binary," SET value = $2 WHERE id = $1">>,[parameter(K),parameter(V)]};
        {delete,K} -> {<<"DELETE FROM ",Table/binary," WHERE id = $1">>,[parameter(K)]}
    end,
    transit_behavior:table(Turn,Sql,Parameters).
parameter(null) -> undefined;
parameter(Value) -> {int64,{signed,Value}}.
