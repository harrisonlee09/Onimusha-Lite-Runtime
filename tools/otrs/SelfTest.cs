using System.Buffers.Binary;
using ReeLib;

namespace Otrs;

internal static class SelfTest
{
    internal static void Run()
    {
        byte[] original = CreateTexture();
        var texture = OniTexture.Read(original);
        Require(original.SequenceEqual(texture.Rewrite(0)), "Unchanged TEX round-trip");
        Require(texture.SelectLevel(2048) == 0 && texture.SelectLevel(1024) == 1 && texture.SelectLevel(512) == 2,
            "Profile boundaries");
        var stronger = OniTexture.Read(texture.Rewrite(2));
        Require(stronger.Width == 512 && stronger.Height == 256 && stronger.Levels == 1 && stronger.Format == 98,
            "Dimensions, level count and BC7 preservation");
        Require(stronger.BlockBytes == texture.RetainedBlockBytes(2), "BC payload estimate");

        var streaming = (byte[])original.Clone();
        streaming[28] = 1;
        ExpectInvalid(streaming, "streaming-flag");
        var corrupt = (byte[])original.Clone();
        corrupt[40] = 0;
        ExpectInvalid(corrupt, "unexpected-mip-layout");
        RequireNoLevel(texture);

        string root = Path.Combine(Path.GetTempPath(), "otrs-selftest-" + Guid.NewGuid().ToString("N"));
        try
        {
            string game = Directory.CreateDirectory(Path.Combine(root, "game")).FullName;
            string output = Path.Combine(root, "patch");
            string catalog = Path.Combine(root, "paths.list");
            const string path = "natives/stm/art/model/character/test/test_alb.tex.251111100";
            const string paired = "natives/stm/art/model/character/test/stream_test_alb.tex.251111100";
            const string companion = "natives/stm/streaming/art/model/character/test/stream_test_alb.tex.251111100";
            const string ui = "natives/stm/gui/a/test_alb.tex.251111100";
            File.WriteAllLines(catalog, [path, paired, companion, ui]);
            var writer = new PakWriter { IncludeFileListManifest = false };
            writer.AddFile(path, original);
            byte[] originalBase = texture.Rewrite(1);
            BinaryPrimitives.WriteUInt32LittleEndian(originalBase.AsSpan(28), 1 | (1 << 13));
            writer.AddFile(paired, originalBase);
            writer.AddFile(companion, original);
            writer.AddFile(ui, original);
            writer.SaveTo(Path.Combine(game, "re_chunk_000.pak"));
            Require(Program.Process(game, catalog, "strong", 1024, 16 << 20, output, "") == 0, "Optimize PAK");
            var manifest = PatchOperations.Verify(output);
            Require(manifest.Files.Length == 1 && manifest.Files[0].RelativePath == path, "Only the safe material was changed");
            var bytes = File.ReadAllBytes(Path.Combine(output, path));
            Require(bytes.SequenceEqual(texture.Rewrite(1)), "Patch compression and retained bytes");
            Require(!Directory.Exists(Path.Combine(game, "natives")), "Optimize leaves game unchanged");

            string streamingOutput = Path.Combine(root, "paired-patch");
            Require(Program.Process(game, catalog, "strong", 1024, 16 << 20, streamingOutput, "",
                enableStreaming: true) == 0, "Optimize matching streaming pair");
            Program.VerifyPayload(streamingOutput);
            var pairedManifest = PatchOperations.Verify(streamingOutput);
            Require(pairedManifest.Files.Length == 3, "Streaming output has both partners plus ordinary texture");
            var newLow = OniTexture.Read(File.ReadAllBytes(Path.Combine(streamingOutput, paired)), true);
            var newFull = OniTexture.Read(File.ReadAllBytes(Path.Combine(streamingOutput, companion)));
            OniTexture.ValidatePair(newLow, newFull);
            Require(newLow.Width == 512 && newFull.Width == 1024, "Pair keeps its mip delta");
            var badPair = (byte[])originalBase.Clone();
            badPair[^1] ^= 1;
            try
            {
                OniTexture.ValidatePair(OniTexture.Read(badPair, true), texture);
                throw new InvalidOperationException("Expected mismatch rejection.");
            }
            catch (InvalidDataException ex) when (ex.Message == "streaming-pair-payload-mismatch")
            {
            }

            string incomplete = Path.Combine(root, "incomplete");
            Directory.CreateDirectory(Path.Combine(incomplete, Path.GetDirectoryName(paired)!));
            File.Copy(Path.Combine(streamingOutput, paired), Path.Combine(incomplete, paired));
            PatchOperations.WriteManifest(incomplete, [paired]);
            try
            {
                Program.VerifyPayload(incomplete);
                throw new InvalidOperationException("Expected missing streaming partner rejection.");
            }
            catch (InvalidDataException ex) when (ex.Message.StartsWith("Incomplete streaming pair:", StringComparison.Ordinal))
            {
            }

            string denied = Path.Combine(root, "denied");
            Directory.CreateDirectory(Path.Combine(denied, Path.GetDirectoryName(path)!));
            File.WriteAllBytes(Path.Combine(denied, path), [1, 2, 3]);
            try
            {
                Program.Process(game, catalog, "strong", 1024, 16 << 20, denied, "");
                throw new InvalidOperationException("Expected invalid resume conflict.");
            }
            catch (IOException)
            {
                Require(File.ReadAllBytes(Path.Combine(denied, path)).SequenceEqual(new byte[] { 1, 2, 3 }),
                    "Resume does not overwrite a conflicting file");
            }

            string resumed = Path.Combine(root, "resumed");
            Directory.CreateDirectory(Path.Combine(resumed, Path.GetDirectoryName(path)!));
            File.WriteAllBytes(Path.Combine(resumed, path), bytes);
            Require(Program.Process(game, catalog, "strong", 1024, 16 << 20, resumed, "") == 0 &&
                PatchOperations.Verify(resumed).Files.Length == 1, "Resume accepts completed payload");

            string exported = Path.Combine(root, "re_chunk_000.pak.patch_001.pak");
            PatchPak.Export(output, exported);
            Require(File.Exists(exported), "PAK export and verified reread");

            PatchOperations.Install(game, output, confirmLooseOverride: true);
            Require(File.ReadAllBytes(Path.Combine(game, path)).SequenceEqual(bytes), "Install payload");
            PatchOperations.Uninstall(game);
            Require(!File.Exists(Path.Combine(game, path)), "Rollback removes only owned payload");
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, true);
        }
        Console.WriteLine("OTRS synthetic self-test passed.");
    }

    private static void RequireNoLevel(OniTexture texture)
    {
        try
        {
            texture.SelectLevel(256);
        }
        catch (InvalidDataException ex) when (ex.Message == "insufficient-source-mips")
        {
            return;
        }
        throw new InvalidOperationException("Expected missing mip rejection.");
    }

    private static void ExpectInvalid(byte[] texture, string reason)
    {
        try
        {
            OniTexture.Read(texture);
        }
        catch (InvalidDataException ex) when (ex.Message == reason)
        {
            return;
        }
        throw new InvalidOperationException("Expected texture rejection: " + reason);
    }

    private static void Require(bool condition, string test)
    {
        if (!condition) throw new InvalidOperationException("Self-test failed: " + test);
    }

    private static byte[] CreateTexture()
    {
        const int count = 3, width = 2048, height = 1024;
        int tableEnd = 40 + count * 16;
        int length = tableEnd + Enumerable.Range(0, count).Sum(i => (width >> i) / 4 * (height >> i) / 4 * 16);
        byte[] bytes = new byte[length];
        BinaryPrimitives.WriteUInt32LittleEndian(bytes, TexFile.Magic);
        BinaryPrimitives.WriteInt32LittleEndian(bytes.AsSpan(4), OniTexture.Version);
        BinaryPrimitives.WriteInt16LittleEndian(bytes.AsSpan(8), width);
        BinaryPrimitives.WriteInt16LittleEndian(bytes.AsSpan(10), height);
        bytes[12] = 1;
        bytes[14] = 1;
        bytes[15] = count * 16;
        BinaryPrimitives.WriteInt32LittleEndian(bytes.AsSpan(16), 98);
        BinaryPrimitives.WriteInt32LittleEndian(bytes.AsSpan(20), -1);
        int position = tableEnd;
        for (int mip = 0; mip < count; mip++)
        {
            int entry = 40 + mip * 16;
            int pitch = (width >> mip) / 4 * 16;
            int size = pitch * (height >> mip) / 4;
            BinaryPrimitives.WriteInt64LittleEndian(bytes.AsSpan(entry), position);
            BinaryPrimitives.WriteInt32LittleEndian(bytes.AsSpan(entry + 8), pitch);
            BinaryPrimitives.WriteInt32LittleEndian(bytes.AsSpan(entry + 12), size);
            bytes.AsSpan(position, size).Fill((byte)(mip + 1));
            position += size;
        }
        return bytes;
    }
}
