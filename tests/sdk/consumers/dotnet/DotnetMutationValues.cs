using Transit.Client;
using Transit.Station.Sdk;
using C = Transit.Station.Sdk.Catalog;
using L = Transit.Station.Sdk.Logical;

internal static class MutationValues
{
    static void Check(bool condition)
    {
        if (!condition) throw new InvalidOperationException("Catalog value assertion failed");
    }

    static void Reject(Action action)
    {
        try { action(); }
        catch (Exception error) when (error is ArgumentException or TransitException) { return; }
        throw new InvalidOperationException("Expected an invalid Catalog value to be rejected");
    }

    public static void Run()
    {
        var type = new L.Scalar(L.ScalarKind.Int64);
        List<C.Column> columns = [new(1, "id", type, false), new(2, "data", new L.Scalar(L.ScalarKind.Binary))];
        List<ulong> keys = [1];
        var schema = new C.Schema(ulong.MaxValue, 1, 3, columns, keys);
        columns.Clear();
        keys.Clear();
        Check(schema.ObjectId == ulong.MaxValue && schema.Columns.Count == 2 && schema.PrimaryKey.Single() == 1);

        byte[] bytes = [1, 2, 3];
        List<L.Cell> elements = [new L.Present(new L.Binary(new L.BinaryData(bytes))), new L.Null()];
        List<C.Assignment> assignments = [new(1, new L.Present(new L.Signed(7))),
            new(2, new L.Present(new L.Sequence(L.SequenceKind.List, elements)))];
        List<IReadOnlyList<C.Assignment>> rows = [assignments];
        var insert = new C.Insert(rows);
        bytes[0] = 9;
        elements.Clear();
        assignments.Clear();
        rows.Clear();
        var row = insert.Rows.Single();
        var value = (C.CellValue)row[1].Value;
        var sequence = (L.Sequence)((L.Present)value.Cell).Value;
        var binary = (L.Binary)((L.Present)sequence.Cells[0]).Value;
        Check(row.Count == 2 && sequence.Cells.Count == 2 && binary.Bytes.Copy().SequenceEqual(new byte[] {1, 2, 3}));
        var copy = binary.Bytes.Copy();
        copy[0] = 4;
        Check(binary.Bytes.Copy()[0] == 1);

        var wide = Enumerable.Range(1, 128).Select(i => new C.Assignment((ulong)i, new C.Default())).ToArray();
        Check(new C.Insert([wide]).Rows.Single().Count == 128);
        Check(new C.Insert(Enumerable.Repeat<IReadOnlyList<C.Assignment>>([wide[0]], 1024).ToArray()).Rows.Count == 1024);
        Reject(() => new C.Insert(Enumerable.Repeat<IReadOnlyList<C.Assignment>>([wide[0]], 1025).ToArray()));
        Reject(() => new C.Insert([wide.Append(wide[0]).ToArray()]));
        Reject(() => new C.Schema(1, 1, 1, []));
        Reject(() => new C.Counts(1, 2));
        Check(new C.Counts(2, 1).Changed == 1);

        List<byte> projection = [3, 1, 127];
        List<string?> names = ["tags", null, "last"];
        var query = new UnifiedQuery.Plan(projection, limit: ulong.MaxValue, outputNames: names);
        projection.Clear();
        names.Clear();
        Check(query.Projection.SequenceEqual(new byte[] {3, 1, 127}) && query.OutputNames![2] == "last" && query.Limit == ulong.MaxValue);
    }
}
