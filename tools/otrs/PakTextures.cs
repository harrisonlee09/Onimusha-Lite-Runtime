using ReeLib;
using ReeLib.Pak;

namespace Otrs;

internal static class PakTextures
{
    internal const string Suffix = ".tex.251111100";
    internal const string Prefix = "natives/stm/";
    internal const string StreamingPrefix = Prefix + "streaming/";
    internal static bool IsCompanionPath(string path) =>
        path.StartsWith(StreamingPrefix, StringComparison.OrdinalIgnoreCase);
    internal static string CompanionPath(string path) => StreamingPrefix + path[Prefix.Length..];
    internal static string BasePath(string companion) => Prefix + companion[StreamingPrefix.Length..];

    private const int MaximumEntries = 2_000_000;

    internal static Dictionary<ulong, string> LoadCatalog(string file)
    {
        var paths = new Dictionary<ulong, string>();
        foreach (string line in File.ReadLines(file))
        {
            string path = line.Trim().Replace('\\', '/');
            if (!path.StartsWith(Prefix, StringComparison.OrdinalIgnoreCase) ||
                !path.EndsWith(Suffix, StringComparison.OrdinalIgnoreCase))
                continue;
            var hash = PakUtils.GetFilepathHash(path);
            if (paths.TryGetValue(hash, out var previous) && !path.Equals(previous, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Texture paths collide in the catalog.");
            paths[hash] = path;
        }
        if (paths.Count == 0)
            throw new InvalidDataException("No Onimusha texture paths in the catalog.");
        return paths;
    }

    internal static PakFile Open(string path, Dictionary<ulong, string> catalog)
    {
        using FileStream stream = File.OpenRead(path);
        using (var binary = new BinaryReader(stream, System.Text.Encoding.UTF8, true))
        {
            if (binary.ReadUInt32() != PakFile.Magic || binary.ReadByte() != 4 || binary.ReadByte() > 2)
                throw new InvalidDataException("Unsupported PAK header.");
            var flags = (PakFeatureFlags)binary.ReadInt16();
            int count = binary.ReadInt32();
            if (count < 0 || count > MaximumEntries || (flags & ~PakFeatureFlags.KnownFlags) != 0)
                throw new InvalidDataException("Unsupported PAK table.");
            long cursor = 16L + 48L * count;
            if ((flags & PakFeatureFlags.ExtraInteger) != 0) cursor += 4;
            if ((flags & PakFeatureFlags.ExtraData) != 0) cursor += 9;
            if ((flags & PakFeatureFlags.RemapEntries) != 0)
            {
                stream.Position = cursor;
                long remaps = binary.ReadInt64();
                if (remaps < 0 || remaps > MaximumEntries)
                    throw new InvalidDataException("Unsupported PAK remap table.");
                cursor += 8 + 16 * remaps;
            }
            if (flags != 0) cursor += 128;
            if ((flags & PakFeatureFlags.HasChunkContentTable) != 0)
            {
                stream.Position = cursor;
                int blockSize = binary.ReadInt32();
                int chunks = binary.ReadInt32();
                if (blockSize < 1 || blockSize > (4 << 20) || chunks < 0 || chunks > MaximumEntries)
                    throw new InvalidDataException("Unsupported PAK chunk table.");
                cursor += 8L + chunks * 8L;
            }
            if (cursor > stream.Length)
                throw new InvalidDataException("Truncated PAK table.");
        }

        stream.Position = 0;
        var pak = new PakFile { filepath = path };
        try
        {
            pak.ReadContents(stream, catalog);
            return pak;
        }
        catch
        {
            pak.Dispose();
            throw;
        }
    }

    internal static byte[] ReadTexture(PakFile pak, PakEntry entry, long budget)
    {
        if (entry.encryption != EncryptionType.None)
            throw new InvalidDataException("encrypted-resource");
        if (entry.decompressedSize <= 0 || entry.decompressedSize > budget ||
            entry.compressedSize < 0 || entry.compressedSize > budget)
            throw new InvalidDataException("entry-size-limit");
        if (entry.offsetType != ContentTableType.MainContents)
            throw new InvalidDataException("unsupported-chunk-resource");
        long length = new FileInfo(pak.filepath).Length;
        long readSize = entry.compression == CompressionType.None ? entry.decompressedSize : entry.compressedSize;
        if (entry.offset < 16 || readSize <= 0 || readSize > length || entry.offset > length - readSize ||
            (entry.compression == CompressionType.None && entry.decompressedSize != entry.compressedSize))
            throw new InvalidDataException("invalid-resource-range");
        var data = new byte[(int)entry.decompressedSize];
        using var buffer = new MemoryStream(data, true);
        buffer.SetLength(0);
        pak.Read(entry, buffer);
        if (buffer.Length != data.Length)
            throw new InvalidDataException("resource-size-mismatch");
        return data;
    }
}
