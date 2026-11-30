using System.Buffers.Binary;
using ReeLib;

namespace Otrs;

public sealed class OniTexture
{
    public const int Version = 251111100;
    private const int HeaderBytes = 40;
    private const int EntryBytes = 16;
    private readonly byte[] data;
    private readonly Mip[] mips;
    private readonly int bytesPerBlock;

    public int Width { get; }
    public int Height { get; }
    public int Format { get; }
    public int Levels => mips.Length;
    public long BlockBytes { get; }
    private const uint StreamingBits = (uint)(ReeLib.Tex.TexFlags.IsStreaming | ReeLib.Tex.TexFlags.StreamedMipBits);
    public bool HasStreamingMetadata => ((uint)Read32(28) & StreamingBits) != 0;
    private bool HasStreamingFlag => ((uint)Read32(28) & (uint)ReeLib.Tex.TexFlags.IsStreaming) != 0;
    private int ExtraMips => (int)(((uint)Read32(28) & (uint)ReeLib.Tex.TexFlags.StreamedMipBits) >> 13);
    private record struct Mip(int Offset, int Pitch, int Size);

    private OniTexture(byte[] bytes, bool allowStreaming)
    {
        if (TexFile.GetPrimarySerializerVersion(new GameIdentifier(nameof(GameName.oniws))) != ReeLib.Tex.TexSerializerVersion.Modern ||
            TexFile.GetFileExtension(TexFile.GetGameVersionConfigs(new GameIdentifier(nameof(GameName.oniws)))[0]) != Version)
            throw new InvalidOperationException("Unexpected REE-Lib Onimusha serialization profile.");

        // PRAGMATA uses the same integer version. Select OniWS Modern before reading any mip table.
        data = bytes;
        if (data.Length < HeaderBytes || BinaryPrimitives.ReadUInt32LittleEndian(data) != TexFile.Magic ||
            Read32(4) != Version)
            throw new InvalidDataException("unknown-tex-header");

        Width = Read16(8);
        Height = Read16(10);
        if (Width <= 0 || Height <= 0 || Read16(12) != 1 || data[14] != 1 || Read32(24) != 0)
            throw new InvalidDataException("non-single-2d");
        if (Read32(20) != -1 || data[32] != 0 || data[33] != 0)
            throw new InvalidDataException("unsupported-swizzle");
        if (HasStreamingMetadata && !allowStreaming)
            throw new InvalidDataException("streaming-flag");

        Format = Read32(16);
        bytesPerBlock = Format switch {
            71 or 72 or 80 or 81 => 8,
            74 or 75 or 77 or 78 or 83 or 84 or 95 or 96 or 98 or 99 => 16,
            _ => throw new InvalidDataException("unsupported-format"),
        };
        int table = data[15];
        int count = table / EntryBytes;
        int maxLevels = System.Numerics.BitOperations.Log2((uint)Math.Max(Width, Height)) + 1;
        if (table == 0 || table % EntryBytes != 0 || count > maxLevels || HeaderBytes + table > data.Length)
            throw new InvalidDataException("invalid-mip-table");
        mips = new Mip[count];
        int next = HeaderBytes + table;
        long gpuBytes = 0;
        for (int level = 0; level < count; level++)
        {
            int index = HeaderBytes + EntryBytes * level;
            long offset = BinaryPrimitives.ReadInt64LittleEndian(data.AsSpan(index));
            int pitch = Read32(index + 8);
            int size = Read32(index + 12);
            int row = RowBytes(Width, level);
            int rows = Rows(Height, level);
            if (offset != next || pitch < row || pitch % bytesPerBlock != 0 || size <= 0 ||
                (long)pitch * rows != size || size > data.Length - next)
                throw new InvalidDataException("unexpected-mip-layout");
            mips[level] = new Mip(next, pitch, size);
            next += size;
            gpuBytes += (long)row * rows;
        }
        if (next != data.Length)
            throw new InvalidDataException("trailing-texture-data");
        BlockBytes = gpuBytes;
    }

    public static OniTexture Read(byte[] bytes, bool allowStreaming = false) => new(bytes, allowStreaming);

    internal static void ValidatePair(OniTexture baseTexture, OniTexture fullTexture)
    {
        int extra = baseTexture.ExtraMips;
        if (!baseTexture.HasStreamingFlag || extra == 0 || fullTexture.HasStreamingMetadata ||
            baseTexture.Format != fullTexture.Format || fullTexture.Levels != baseTexture.Levels + extra ||
            Dimension(fullTexture.Width, extra) != baseTexture.Width ||
            Dimension(fullTexture.Height, extra) != baseTexture.Height)
            throw new InvalidDataException("unsupported-streaming-pair-metadata");

        for (int mip = 0; mip < baseTexture.Levels; mip++)
        {
            var small = baseTexture.mips[mip];
            var large = fullTexture.mips[mip + extra];
            int rowBytes = baseTexture.RowBytes(baseTexture.Width, mip);
            for (int row = 0; row < Rows(baseTexture.Height, mip); row++)
            {
                if (!baseTexture.data.AsSpan(small.Offset + row * small.Pitch, rowBytes)
                        .SequenceEqual(fullTexture.data.AsSpan(large.Offset + row * large.Pitch, rowBytes)))
                    throw new InvalidDataException("streaming-pair-payload-mismatch");
            }
        }
    }
    private int Read16(int offset) => BinaryPrimitives.ReadInt16LittleEndian(data.AsSpan(offset));
    private int Read32(int offset) => BinaryPrimitives.ReadInt32LittleEndian(data.AsSpan(offset));
    private static int Dimension(int length, int level) => Math.Max(1, length >> level);
    private int RowBytes(int width, int level) => (Dimension(width, level) + 3) / 4 * bytesPerBlock;
    private static int Rows(int height, int level) => (Dimension(height, level) + 3) / 4;

    public int SelectLevel(int cap)
    {
        for (int level = 0; level < mips.Length; level++)
            if (Math.Max(Dimension(Width, level), Dimension(Height, level)) <= cap)
                return level;
        throw new InvalidDataException("insufficient-source-mips");
    }

    public int OutputSize(int level) => HeaderBytes + (Levels - level) * EntryBytes + data.Length - mips[level].Offset;

    public long RetainedBlockBytes(int firstLevel)
    {
        long size = 0;
        for (int level = firstLevel; level < Levels; level++)
            size += (long)RowBytes(Width, level) * Rows(Height, level);
        return size;
    }

    public byte[] Rewrite(int firstLevel)
    {
        byte[] target = new byte[OutputSize(firstLevel)];
        data.AsSpan(0, HeaderBytes).CopyTo(target);
        BinaryPrimitives.WriteInt16LittleEndian(target.AsSpan(8), (short)Dimension(Width, firstLevel));
        BinaryPrimitives.WriteInt16LittleEndian(target.AsSpan(10), (short)Dimension(Height, firstLevel));
        target[15] = (byte)((Levels - firstLevel) * EntryBytes);
        int start = HeaderBytes + target[15];
        data.AsSpan(mips[firstLevel].Offset).CopyTo(target.AsSpan(start));
        for (int i = firstLevel; i < Levels; i++)
        {
            var mip = mips[i];
            int entry = HeaderBytes + (i - firstLevel) * EntryBytes;
            BinaryPrimitives.WriteInt64LittleEndian(target.AsSpan(entry), start + mip.Offset - mips[firstLevel].Offset);
            BinaryPrimitives.WriteInt32LittleEndian(target.AsSpan(entry + 8), mip.Pitch);
            BinaryPrimitives.WriteInt32LittleEndian(target.AsSpan(entry + 12), mip.Size);
        }
        var reread = Read(target, HasStreamingMetadata);
        if (reread.Format != Format || reread.Levels != Levels - firstLevel ||
            !target.AsSpan(start).SequenceEqual(data.AsSpan(mips[firstLevel].Offset)))
            throw new InvalidDataException("texture-round-trip-validation-failed");
        return target;
    }
}
