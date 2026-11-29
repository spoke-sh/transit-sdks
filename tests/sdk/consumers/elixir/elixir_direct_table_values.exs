alias Transit.Station.Sdk.{Catalog, Logical}

max = 18_446_744_073_709_551_615

schema = %Catalog.Schema{
  object: max,
  revision: 1,
  next_column: 4,
  columns: [
    %Catalog.Column{id: 1, name: "id", type: :int64, nullable: false},
    %Catalog.Column{id: 2, name: "amount", type: {:decimal, 20, 2}},
    %Catalog.Column{
      id: 3,
      name: "tags",
      type: {:list, %Logical.Element{type: :utf8, nullable: true}}
    }
  ],
  primary_key: [1]
}

mutation =
  {:insert,
   [
     [
       %Catalog.Assignment{column: 1, value: {:value, {:atom, {:signed, 7}}}},
       %Catalog.Assignment{column: 2, value: {:value, {:atom, {:decimal, 12345}}}},
       %Catalog.Assignment{
         column: 3,
         value: {:value, {:list, [:null, {:value, {:atom, {:utf8, "red"}}}]}}
       }
     ]
   ]}

wire = schema |> Catalog.native() |> :transit_catalog_value.schema()
^schema = wire |> :transit_catalog_value.parse_schema() |> Catalog.convert()
{changes, :insert} = mutation |> Catalog.native() |> :transit_catalog_value.mutation()
^mutation = changes |> :transit_catalog_value.parse_mutation() |> Catalog.convert()

# Catalog schema decoding must restore public logical structs at every depth,
# including element records shared by list, array and map descriptors.
for type <- [
      {:list, %Logical.Element{type: :utf8, nullable: true}},
      {:array, %Logical.Element{type: :int128}, 2},
      {:map, :utf8,
       %Logical.Element{
         type: {:list, %Logical.Element{type: {:decimal, 20, 2}, nullable: true}}
       }},
      {:structure,
       [
         %Logical.Field{
           name: "nested",
           type: {:list, %Logical.Element{type: :utf8}},
           optional: true
         }
       ]}
    ] do
  nested_schema = %Catalog.Schema{
    object: max,
    revision: 1,
    next_column: 2,
    columns: [%Catalog.Column{id: 1, name: "nested", type: type}]
  }

  ^nested_schema =
    nested_schema
    |> Catalog.native()
    |> :transit_catalog_value.schema()
    |> :transit_catalog_value.parse_schema()
    |> Catalog.convert()
end

saved = %{
  "table" => %{
    "definition" => :transit_catalog_value.definition(),
    "namespace" => 1,
    "bytes" => "abcd"
  }
}

bytes = :transit_sdk_value.encode(saved)
{:ok, intent} = Catalog.restore(:intent, bytes)
{:ok, ^bytes} = Catalog.save(intent)

{:error, _} =
  Catalog.restore(
    :intent,
    :transit_sdk_value.encode(put_in(saved, ["table", "definition"], String.duplicate("0", 64)))
  )

{:error, _} =
  Catalog.restore(:intent, :transit_sdk_value.encode(put_in(saved, ["table", "bytes"], "0")))

plan = %Transit.Station.Sdk.UnifiedQuery.Plan{
  projection: [3, 1, 127],
  output_names: ["tags", nil, "last"],
  limit: max,
  predicate: {:compare, 1, :gt, {:decimal, 123}}
}

%{"projection" => [3, 1, 127], "limit" => "18446744073709551615"} =
  plan |> Transit.Station.Sdk.UnifiedQuery.native() |> :transit_unified_query.plan()

IO.puts(
  "Elixir direct Table values: recursive schemas, saved originals and full-width query plans passed."
)
