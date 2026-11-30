using System.Security.Cryptography;
using System.Text.RegularExpressions;
using ReeLib;
using ReeLib.Pak;

namespace Otrs;

internal static class PatchPak
{
    internal static void Export(string patch, string output)
    {
        patch = PatchOperations.ExistingDirectory(patch);
        PatchManifest manifest = PatchOperations.Verify(patch);
        if (manifest.Files.Length == 0)
            throw new InvalidOperationException("The patch contains no changed textures.");

        output = Path.GetFullPath(output);
        string name = Path.GetFileName(output);
        string directory = PatchOperations.ExistingDirectory(Path.GetDirectoryName(output)!);
        if (!Regex.IsMatch(name, @"^re_chunk_000\.pak\.patch_(?!000)[0-9]{3}\.pak$", RegexOptions.IgnoreCase))
            throw new ArgumentException("Use the name re_chunk_000.pak.patch_NNN.pak, with NNN from 001 to 999.");
        for (DirectoryInfo? ancestor = new(directory); ancestor != null; ancestor = ancestor.Parent)
            if (File.Exists(Path.Combine(ancestor.FullName, "re_chunk_000.pak")))
                throw new InvalidOperationException("Export PAK files outside the game installation.");
        output = PatchOperations.CheckedPath(directory, name);
        if (File.Exists(output) || Directory.Exists(output))
            throw new IOException($"PAK output already exists: {output}");

        long estimate = checked(manifest.Files.Sum(file => file.Size) + 16L + 48L * manifest.Files.Length);
        if (new DriveInfo(Path.GetPathRoot(directory)!).AvailableFreeSpace < estimate)
            throw new IOException("Insufficient space for the uncompressed patch PAK.");

        var expected = manifest.Files.ToDictionary(file => PakUtils.GetFilepathHash(file.RelativePath));
        var catalog = expected.ToDictionary(pair => pair.Key, pair => pair.Value.RelativePath);
        var writer = new PakWriter { IncludeFileListManifest = false };
        foreach (var file in manifest.Files)
            writer.AddFile(file.RelativePath, PatchOperations.CheckedPath(patch, file.RelativePath));

        string staging = Path.Combine(directory, $".otrs-{Guid.NewGuid():N}.tmp");
        try
        {
            writer.SaveTo(staging);
            using (var pak = PakTextures.Open(staging, catalog))
            {
                if (pak.Header.fileCount != expected.Count || pak.Entries.Count != expected.Count)
                    throw new InvalidDataException("Exported PAK has an unexpected entry count.");
                foreach (var entry in pak.Entries)
                {
                    if (!expected.Remove(entry.CombinedHash, out var file) || entry.decompressedSize != file.Size ||
                        entry.encryption != EncryptionType.None || entry.compression != CompressionType.None)
                        throw new InvalidDataException("Exported PAK entry metadata differs from the input.");
                    using var digest = SHA256.Create();
                    using var stream = new CryptoStream(Stream.Null, digest, CryptoStreamMode.Write);
                    pak.Read(entry, stream);
                    stream.FlushFinalBlock();
                    if (!Convert.ToHexString(digest.Hash!).Equals(file.Sha256, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException($"Exported PAK checksum mismatch: {file.RelativePath}");
                }
            }
            File.Move(staging, output);
        }
        finally
        {
            File.Delete(staging);
        }
    }
}
