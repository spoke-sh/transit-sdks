using Transit.Client;
using Transit.Client.Internal;

namespace Transit.Station.Sdk;

public interface ICodec<T> where T : notnull
{
    string TypeId { get; }
    uint Version { get; }
    int MaxEncodedBytes { get; }
    byte[] Encode(T value);
    T Decode(byte[] bytes);
}
public sealed class Bytes : IEquatable<Bytes>
{
    private readonly byte[] bytes;
    public Bytes(byte[] bytes) { this.bytes = Value.Bytes(bytes, Value.MaxBody); }
    public int Length => bytes.Length;
    public byte[] Copy() => (byte[])bytes.Clone();
    public bool Equals(Bytes? other) => other is not null && bytes.AsSpan().SequenceEqual(other.bytes);
    public override bool Equals(object? other) => other is Bytes value && Equals(value);
    public override int GetHashCode() { HashCode hash = new(); hash.AddBytes(bytes); return hash.ToHashCode(); }
    public override string ToString() => $"Bytes[Length={bytes.Length}]";
}
public sealed record ReadVersion
{
    public ulong Pid { get; }
    public ulong Input { get; }
    public byte Index { get; }
    public ReadVersion(ulong pid, ulong input, byte index) { Pid = Value.Counter(pid); Input = Value.Counter(input); Index = index; }
}
public enum FailurePolicy { Stop, BlockInput }
public enum QueryComparison { Eq, Ne, Lt, Le, Gt, Ge }
public enum QueryAggregate { Rows, Count, Sum, CountValues }
