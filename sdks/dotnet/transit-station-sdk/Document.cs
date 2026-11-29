using Transit.Client;
namespace Transit.Station.Sdk;

public static class Document
{
    public sealed record Reference
    {
        public ResourceRef Resource { get; }
        public ulong DocumentId { get; }
        public ulong Epoch { get; }
        public uint TypeRevision { get; }
        public ulong Revision { get; }
        public Reference(ResourceRef resource, ulong documentId, ulong epoch, uint typeRevision, ulong revision)
        {
            ArgumentNullException.ThrowIfNull(resource);
            if (documentId == 0 || epoch == 0 || typeRevision == 0) throw new ArgumentException("Invalid Document reference");
            Resource = resource;
            DocumentId = documentId;
            Epoch = epoch;
            TypeRevision = typeRevision;
            Revision = revision;
        }
    }
}
