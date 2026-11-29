-module(transit_example_counter).
-export([handle/2]).

handle(Turn,Requester) ->
    #{kind:=Kind,body:=Bytes,origin:=Origin} = transit_behavior:input(Turn),
    {ok,Message} = transit_example_counter_codec:decode(Bytes),
    {ok,Previous} = transit_behavior:get(Turn,<<"total">>),
    {ok,Total} = case Previous of undefined -> {ok,0}; _ -> transit_example_u64_codec:decode(Previous) end,
    Expected = transit_behavior:pid(Requester),
    case {Kind,Message,Origin} of
        {cast,{add,Amount},_} ->
            {ok,Next} = transit_example_u64_codec:encode(Total+Amount),
            transit_behavior:put(Turn,<<"total">>,Next);
        {call,read,{actor,#{pid:=Expected}}} ->
            {ok,Reply} = transit_example_reply_codec:encode({total,Total}),
            transit_behavior:reply(Turn,Requester,Reply)
    end.
