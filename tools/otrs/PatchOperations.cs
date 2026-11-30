using System.Buffers.Binary;
using System.Security.Cryptography;
using System.Text.Json;

namespace Otrs;

public sealed record PatchTexture(string RelativePath, string Sha256, long Size);
public sealed record PatchManifest(int Version, PatchTexture[] Files);

public static class PatchOperations
{
    public const string ManifestName = "otrs-manifest.json";
    private const string StateDirectory = ".otrs-native-textures";
    private const string JournalName = "install.json";
    private const int TexVersion = 251111100;
    private const uint TexMagic = 0x00584554;
    private const int MinimumTexSize = 40;
    private const int MaximumTexSize = 128 * 1024 * 1024;
    private const int MaximumManifestBytes = 32 * 1024 * 1024;
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        PropertyNameCaseInsensitive = true,
        WriteIndented = true,
    };

    private sealed record InstallJournal(int Version, string StageName, PatchManifest Patch);

    public static void WriteManifest(string patch, IEnumerable<string> relativePaths)
    {
        patch = ExistingDirectory(patch);
        PatchTexture[] files = relativePaths.Select(path =>
        {
            string normalized = path.Replace('\\', '/');
            ValidateTexturePath(normalized);
            return DescribeTexture(patch, normalized);
        }).OrderBy(file => file.RelativePath, StringComparer.OrdinalIgnoreCase).ToArray();
        var manifest = new PatchManifest(1, files);
        ValidateManifest(manifest);
        WriteJsonExclusive(Path.Combine(patch, ManifestName), manifest);
    }

    public static PatchManifest Verify(string patch)
    {
        patch = ExistingDirectory(patch);
        var manifest = ReadJson<PatchManifest>(CheckedPath(patch, ManifestName));
        ValidateManifest(manifest);
        foreach (PatchTexture texture in manifest.Files)
        {
            PatchTexture actual = DescribeTexture(patch, texture.RelativePath);
            if (actual.Size != texture.Size || !string.Equals(actual.Sha256, texture.Sha256, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException($"Content mismatch: {texture.RelativePath}");
        }
        return manifest;
    }

    public static void Install(string gameDir, string patch, bool confirmLooseOverride = false)
    {
        if (!confirmLooseOverride)
            throw new InvalidOperationException("Loose texture loading has not been verified for Onimusha. Use --experimental-loose only for a controlled compatibility test.");

        gameDir = ExistingDirectory(gameDir);
        patch = ExistingDirectory(patch);
        if (IsWithin(patch, gameDir) || IsWithin(gameDir, patch))
            throw new InvalidOperationException("Keep the patch outside the game directory.");
        string basePak = CheckedPath(gameDir, "re_chunk_000.pak");
        if (!File.Exists(basePak))
            throw new FileNotFoundException("Expected base PAK is missing from the game directory.", basePak);

        PatchManifest manifest = Verify(patch);
        if (manifest.Files.Length == 0)
            return;

        string state = CheckedPath(gameDir, StateDirectory);
        Directory.CreateDirectory(state);
        using FileStream lease = Lock(state);
        string journalPath = CheckedPath(state, JournalName);
        if (File.Exists(journalPath))
            throw new InvalidOperationException("An OTRS installation exists or was interrupted. Run uninstall before installing again.");

        foreach (PatchTexture texture in manifest.Files)
            CheckDestinationAbsent(gameDir, texture.RelativePath);

        string stageName = "stage-" + Guid.NewGuid().ToString("N");
        string stage = CheckedPath(state, stageName);
        Directory.CreateDirectory(stage);
        var journal = new InstallJournal(1, stageName, manifest);
        bool journalWritten = false;
        int staged = 0;
        try
        {
            for (int index = 0; index < manifest.Files.Length; ++index)
            {
                PatchTexture texture = manifest.Files[index];
                using FileStream source = File.OpenRead(CheckedPath(patch, texture.RelativePath));
                string stagedFile = StageFile(stage, index);
                using (FileStream output = new(stagedFile, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                {
                    staged++;
                    source.CopyTo(output);
                    output.Flush(flushToDisk: true);
                }
                CheckHash(stagedFile, texture);
            }
            WriteJsonExclusive(journalPath, journal);
            journalWritten = true;

            for (int index = 0; index < manifest.Files.Length; ++index)
            {
                string destination = CheckDestinationAbsent(gameDir, manifest.Files[index].RelativePath);
                Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
                destination = CheckDestinationAbsent(gameDir, manifest.Files[index].RelativePath);
                File.Move(StageFile(stage, index), destination);
            }
        }
        catch (Exception installError)
        {
            try
            {
                if (journalWritten)
                    Rollback(gameDir, state, journalPath, journal);
                else
                    RemoveStagedFiles(stage, staged);
            }
            catch (Exception rollbackError)
            {
                throw new IOException("Installation rollback could not finish. Preserve the journal and run uninstall after resolving the error.",
                    new AggregateException(installError, rollbackError));
            }
            throw;
        }
    }

    public static void Uninstall(string gameDir)
    {
        gameDir = ExistingDirectory(gameDir);
        string state = CheckedPath(gameDir, StateDirectory);
        if (!Directory.Exists(state))
            return;
        using FileStream lease = Lock(state);
        string journalPath = CheckedPath(state, JournalName);
        if (!File.Exists(journalPath))
            return;

        var journal = ReadJson<InstallJournal>(journalPath);
        if (journal.Version != 1 || journal.StageName is null ||
            !journal.StageName.StartsWith("stage-", StringComparison.Ordinal) ||
            !Guid.TryParseExact(journal.StageName[6..], "N", out _))
            throw new InvalidDataException("Invalid OTRS ownership journal.");
        ValidateManifest(journal.Patch);
        Rollback(gameDir, state, journalPath, journal);
    }

    private static void Rollback(string gameDir, string state, string journalPath, InstallJournal journal)
    {
        string stage = CheckedPath(state, journal.StageName);
        if (!Directory.Exists(stage))
            throw new InvalidDataException("The OTRS staging journal is incomplete. No texture was removed.");
        var owned = new List<(string Path, PatchTexture Texture)>();
        for (int index = 0; index < journal.Patch.Files.Length; ++index)
        {
            PatchTexture texture = journal.Patch.Files[index];
            // The journal exists only after staging completed. A missing staging file marks an atomic move.
            if (File.Exists(StageFile(stage, index)))
                continue;
            string target = CheckedPath(gameDir, texture.RelativePath);
            if (!File.Exists(target))
                continue;
            CheckHash(target, texture);
            owned.Add((target, texture));
        }
        foreach (var (target, texture) in owned)
        {
            CheckHash(target, texture);
            File.Delete(target);
        }
        File.Delete(journalPath);
        RemoveStagedFiles(stage, journal.Patch.Files.Length);
    }

    private static FileStream Lock(string state) =>
        new(CheckedPath(state, "lock"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);

    private static string StageFile(string stage, int index) => CheckedPath(stage, $"{index:D8}.tex");

    private static void RemoveStagedFiles(string stage, int count)
    {
        if (!Directory.Exists(stage))
            return;
        for (int index = 0; index < count; ++index)
            File.Delete(StageFile(stage, index));
        Directory.Delete(stage);
    }

    private static PatchTexture DescribeTexture(string root, string relativePath)
    {
        using FileStream file = File.OpenRead(CheckedPath(root, relativePath));
        Span<byte> header = stackalloc byte[8];
        if (file.Length is < MinimumTexSize or > MaximumTexSize || file.ReadAtLeast(header, header.Length, false) != header.Length ||
            BinaryPrimitives.ReadUInt32LittleEndian(header) != TexMagic ||
            BinaryPrimitives.ReadInt32LittleEndian(header[4..]) != TexVersion)
            throw new InvalidDataException($"Expected Onimusha TEX header: {relativePath}");
        file.Position = 0;
        return new PatchTexture(relativePath, Convert.ToHexString(SHA256.HashData(file)).ToLowerInvariant(), file.Length);
    }

    private static void CheckHash(string path, PatchTexture texture)
    {
        using FileStream file = File.OpenRead(path);
        if (texture.Size != file.Length ||
            !string.Equals(Convert.ToHexString(SHA256.HashData(file)), texture.Sha256, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException($"File differs from the OTRS patch and was preserved: {texture.RelativePath}");
    }

    private static void ValidateManifest(PatchManifest? manifest)
    {
        if (manifest?.Version != 1 || manifest.Files is null)
            throw new InvalidDataException("Unsupported or missing OTRS manifest.");
        var paths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (PatchTexture texture in manifest.Files)
        {
            if (texture is null || texture.Size is < MinimumTexSize or > MaximumTexSize ||
                texture.Sha256 is null || texture.Sha256.Length != 64 || !texture.Sha256.All(Uri.IsHexDigit))
                throw new InvalidDataException("Invalid OTRS texture record.");
            ValidateTexturePath(texture.RelativePath);
            if (!paths.Add(texture.RelativePath))
                throw new InvalidDataException($"Duplicate patch path: {texture.RelativePath}");
        }
        foreach (string path in paths)
        {
            const string streamPrefix = "natives/stm/streaming/";
            if (path.StartsWith(streamPrefix, StringComparison.OrdinalIgnoreCase) &&
                !paths.Contains("natives/stm/" + path[streamPrefix.Length..]))
                throw new InvalidDataException($"Streaming companion is missing its base texture: {path}");
        }
    }

    internal static void ValidateTexturePath(string? relativePath)
    {
        if (relativePath is null || !relativePath.StartsWith("natives/", StringComparison.Ordinal) ||
            !relativePath.EndsWith(".tex.251111100", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException($"Unexpected patch path: {relativePath}");
        string[] segments = relativePath.Split('/');
        bool streamPath = relativePath.StartsWith("natives/stm/streaming/", StringComparison.OrdinalIgnoreCase);
        if (segments.Length < (streamPath ? 4 : 3) ||
            segments.Where((_, index) => !streamPath || index != 2).Any(segment =>
                !IsSafeSegment(segment) || segment.Equals("streaming", StringComparison.OrdinalIgnoreCase)))
            throw new InvalidDataException($"Unsafe or unsupported patch path: {relativePath}");
    }

    private static bool IsSafeSegment(string segment)
    {
        if (segment.Length == 0 || segment.EndsWith('.') || segment.EndsWith(' ') ||
            segment.Any(ch => char.IsControl(ch) || ch is '\\' or ':' or '<' or '>' or '"' or '|' or '?' or '*'))
            return false;
        string stem = segment.Split('.', 2)[0].TrimEnd(' ').ToUpperInvariant();
        return stem is not ("CON" or "PRN" or "AUX" or "NUL" or "CONIN$" or "CONOUT$") &&
            !((stem.StartsWith("COM", StringComparison.Ordinal) || stem.StartsWith("LPT", StringComparison.Ordinal)) &&
                stem.Length == 4 && ("0123456789¹²³".Contains(stem[3])));
    }

    internal static string ExistingDirectory(string path)
    {
        string full = Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));
        if (!Directory.Exists(full))
            throw new DirectoryNotFoundException(full);
        for (DirectoryInfo? directory = new(full); directory is not null; directory = directory.Parent)
            RejectLink(directory.FullName);
        return full;
    }

    internal static bool IsWithin(string path, string root)
    {
        string relative = Path.GetRelativePath(root, path);
        return !Path.IsPathRooted(relative) && relative != ".." &&
            !relative.StartsWith(".." + Path.DirectorySeparatorChar, StringComparison.Ordinal);
    }

    internal static string CheckedPath(string root, string relativePath)
    {
        string path = root;
        RejectLink(path);
        foreach (string segment in relativePath.Split('/'))
        {
            if (!IsSafeSegment(segment))
                throw new InvalidDataException($"Unsafe path: {relativePath}");
            path = Path.Combine(path, segment);
            RejectLink(path);
        }
        return path;
    }

    private static void RejectLink(string path)
    {
        try
        {
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                throw new IOException($"Symbolic links and junctions are not supported: {path}");
        }
        catch (FileNotFoundException) { }
        catch (DirectoryNotFoundException) { }
    }

    private static string CheckDestinationAbsent(string gameDir, string relativePath)
    {
        string destination = CheckedPath(gameDir, relativePath);
        if (File.Exists(destination) || Directory.Exists(destination))
            throw new IOException($"Refusing to overwrite existing game content: {relativePath}");
        return destination;
    }

    private static T ReadJson<T>(string path)
    {
        using FileStream input = File.OpenRead(path);
        if (input.Length > MaximumManifestBytes)
            throw new InvalidDataException("OTRS manifest exceeds its size limit.");
        try
        {
            return JsonSerializer.Deserialize<T>(input, JsonOptions)
                ?? throw new InvalidDataException($"Invalid manifest: {path}");
        }
        catch (JsonException error)
        {
            throw new InvalidDataException($"Invalid manifest: {path}", error);
        }
    }

    private static void WriteJsonExclusive<T>(string path, T value)
    {
        string temporary = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var file = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                JsonSerializer.Serialize(file, value, JsonOptions);
                if (file.Length > MaximumManifestBytes)
                    throw new InvalidDataException("OTRS manifest exceeds its size limit.");
                file.Flush(flushToDisk: true);
            }
            File.Move(temporary, path);
        }
        finally
        {
            File.Delete(temporary);
        }
    }
}
