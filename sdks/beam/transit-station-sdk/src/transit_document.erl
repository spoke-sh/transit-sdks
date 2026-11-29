%% Direct partition changes and guarded Document heads.
-module(transit_document).
-include("transit_catalog.hrl").
-export([prepare/5,prepare/6,identity/1,proposal/5,prepared/1,head/3,live_cut/2]).
-export([revision/1,deleted_revision/1,accepted/1,document/1]).
-record(head,{selected,cut,document,accepted,revision,deleted_revision,unresolved_conflicts}).
-record(prepared,{wire}).
-opaque head() :: #head{}.
-opaque prepared() :: #prepared{}.
-export_type([head/0,prepared/0]).

identity(<<I:128>>=Id) when I=/=0 -> transit_sdk_value:hex(Id);
identity(_) -> transit_sdk_value:fail(invalid_argument,document_identity).
number(N,Min) -> integer_to_binary(transit_sdk_value:integer(N,Min,(1 bsl 64)-1)).
positive(Value) -> transit_sdk_value:integer(transit_sdk_value:wide(Value),1,(1 bsl 64)-1).
proposal(Id,Epoch,Base,Change,Bound) ->
    #{<<"definition">>=>transit_catalog_value:definition(),<<"document">>=>identity(Id),
      <<"merge_epoch">>=>number(Epoch,1),<<"base_revision">>=>number(Base,0),
      <<"change">>=>Change,<<"byte_limit">>=>transit_sdk_value:integer(Bound,1,65536)}.
prepare(Id,Epoch,Base,Change,Bound) -> prepare(Id,Epoch,Base,Change,Bound,undefined).
prepare(Id,Epoch,Base,Change,Bound,Override) ->
    transit_sdk_value:protect(fun() ->
        Input = proposal(Id,Epoch,Base,Change,Bound),
        Prepared = transit_station_bridge:codec(Override,document_codec,#{<<"prepare">>=>Input}),
        #{<<"prepared">> := Wire} = Prepared,
        #{<<"document">> := D, <<"definition">> := Definition, <<"lineage">> := Lineage,
          <<"operations">> := Operations, <<"payload">> := #{<<"base64">> := Encoded}} = Wire,
        D = maps:get(<<"document">>,Input), Definition = transit_catalog_value:definition(),
        {Lineage,Operations} = lineage(Input),
        Bytes = base64:decode(transit_sdk_value:bytes(Encoded,87384)),
        true = base64:encode(Bytes) =:= Encoded andalso byte_size(Bytes)>0 andalso byte_size(Bytes)=<Bound,
        #prepared{wire=Wire}
    end).
lineage(#{<<"change">> := Change, <<"merge_epoch">> := Epoch, <<"base_revision">> := Base}) ->
    {Profile,Parent,Replica,Count} = case Change of
        #{<<"causal">> := #{<<"sequence">> := Seq,<<"replica">> := Id,<<"edits">> := Edits}} ->
            {<<"causal_crdt">>,null,#{<<"id">>=>Id,<<"epoch">>=>Epoch,<<"sequence">>=>Seq,
                <<"preceding_sequence">>=>integer_to_binary(positive(Seq)-1)},length(Edits)};
        #{<<"merge">> := #{<<"left">> := L,<<"right">> := R}} ->
            Rev = min(transit_sdk_value:wide(maps:get(<<"through_revision">>,L)),
                      transit_sdk_value:wide(maps:get(<<"through_revision">>,R))),
            {<<"versioned">>,integer_to_binary(Rev),null,1};
        #{<<"ordered">> := _} -> {<<"versioned">>,null,null,1}
    end,
    true = Count>0 andalso Count=<65535,
    {#{<<"profile">>=>Profile,<<"merge_epoch">>=>Epoch,<<"base_revision">>=>Base,
       <<"parent_revision">>=>Parent,<<"replica">>=>Replica,<<"raw_span">>=>null},Count}.
prepared(#prepared{wire=Wire}) -> Wire.
head(null,_,_) -> undefined;
head(Head,Selected,Id) ->
    {Cut,Deleted,Deletion,Conflicts} = case Head of
        #{<<"live">> := #{<<"cut">> := C,<<"unresolved_conflicts">> := N}} -> {C,undefined,undefined,N};
        #{<<"deleted">> := #{<<"previous">> := C,<<"deleted_revision">> := R,<<"accepted">> := A}} ->
            {C,positive(R),transit_catalog_value:position(A),undefined}
    end,
    #{<<"target">> := #{<<"document">> := Id,<<"partition">> := Part},<<"accepted">> := Position,
      <<"accepted_revision">> := Revision,<<"retained_from">> := Floor,<<"state">> := State,<<"merge_epoch">> := Epoch} = Cut,
    #{<<"definition">> := Definition,<<"interpretation">> := Basis,<<"partition">> := Ordinal} = Part,
    Definition = transit_catalog_value:definition(), #{<<"partition">> := Ordinal,<<"interpretation">> := Current} = Selected,
    #transit_catalog_interpretation{object=O,revision=CutRev} = transit_catalog_value:interpretation(Basis),
    #transit_catalog_interpretation{object=O,revision=CurrentRev} = transit_catalog_value:interpretation(Current),
    true = CutRev<CurrentRev orelse Basis=:=Current, Rev = positive(Revision), true = positive(Floor)=<Rev,
    positive(Epoch), transit_catalog_value:content(State),
    Accepted = #transit_catalog_position{partition=P,next_lsn=Before} = transit_catalog_value:position(Position), true = Before>0,
    case Deletion of undefined -> ok; #transit_catalog_position{partition=P,next_lsn=After} -> true = After>Before andalso Deleted=:=Rev+1 end,
    #head{selected=Selected,cut=Cut,document=transit_sdk_value:unhex(Id,16),accepted=Accepted,revision=Rev,
          deleted_revision=Deleted,unresolved_conflicts=Conflicts}.
live_cut(#head{selected=S,deleted_revision=undefined,cut=Cut},S) -> Cut;
live_cut(_,_) -> transit_sdk_value:fail(invalid_argument,document_live_cut).
revision(#head{revision=R}) -> R.
deleted_revision(#head{deleted_revision=R}) -> R.
accepted(#head{accepted=P}) -> P.
document(#head{document=Id}) -> Id.
