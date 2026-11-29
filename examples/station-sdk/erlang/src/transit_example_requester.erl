-module(transit_example_requester).
-export([handle/2]).

handle(Turn,Counter) ->
    #{kind:=Kind,body:=Bytes,origin:=Origin,correlation:=Correlation} = transit_behavior:input(Turn),
    {ok,Message} = transit_example_requester_codec:decode(Bytes),
    Expected = transit_behavior:pid(Counter),
    case {Kind,Message,Origin} of
        {cast,start,_} ->
            {ok,undefined} = transit_behavior:get(Turn,<<"request">>),
            {ok,Read} = transit_example_counter_codec:encode(read),
            {ok,Id} = transit_behavior:call(Turn,Counter,Read,undefined,undefined),
            {ok,Saved} = transit_example_u64_codec:encode(Id),
            transit_behavior:put(Turn,<<"request">>,Saved);
        {reply,{total,Value},{actor,#{pid:=Expected}}} ->
            {ok,Saved} = transit_behavior:get(Turn,<<"request">>),
            {ok,Correlation} = transit_example_u64_codec:decode(Saved),
            {ok,Observed} = transit_example_u64_codec:encode(Value),
            transit_behavior:put(Turn,<<"observed">>,Observed)
    end.
