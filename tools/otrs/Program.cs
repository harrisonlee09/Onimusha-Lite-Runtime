using System.Text.Json;
using ReeLib;

namespace Otrs;

internal static class Program
{
    private static readonly JsonSerializerOptions JsonOptions = new() { WriteIndented = true };
    private static readonly Dictionary<string, int> Caps = new(StringComparer.OrdinalIgnoreCase)
    {
        ["original"] = int.MaxValue, ["lite"] = 2048, ["strong"] = 1024, ["ultra-strong"] = 512,
    };

    private sealed class Report
    {
        public string Profile { get; init; } = "";
        public int CatalogTextures { get; init; }
        public int FoundTextures { get; set; }
        public int ParsedTextures { get; set; }
        public int Changed { get; set; }
        public long OriginalDataBytes { get; set; }
        public long OptimizedDataBytes { get; set; }
        public long EstimatedGpuTextureBytesSaved { get; set; }
        public int ValidationErrors { get; set; }
        public Dictionary<string, int> ResolutionCounts { get; } = new();
        public Dictionary<string, int> FormatCounts { get; } = new();
        public Dictionary<string, int> Excluded { get; } = new();
        public List<string> ArchiveErrors { get; } = new();
        public int ExcludedCount => Excluded.Values.Sum();
    }

    private static int Main(string[] args)
    {
        if (args.Length == 0 || args[0] is "--help" or "-h")
        {
            Console.WriteLine("""
                otrs scan --game-dir DIR --file-list oniws_files.list [--profile strong] [--report DIR]
                otrs optimize --game-dir DIR --file-list oniws_files.list --profile original|lite|strong|ultra-strong --output DIR
                otrs verify --patch DIR
                otrs pack --patch DIR --output FILE
                otrs self-test
                otrs install --game-dir DIR --patch DIR --experimental-loose
                otrs uninstall --game-dir DIR
                scan and optimize accept --max-entry-mib N (default 64, range 1–128) and --experimental-streaming
                """);
            return 0;
        }

        try
        {
            var options = new Dictionary<string, string>(StringComparer.Ordinal);
            for (int i = 1; i < args.Length; i++)
            {
                string key = args[i];
                if (!key.StartsWith("--", StringComparison.Ordinal))
                    throw new ArgumentException($"Expected an option, got {key}.");
                string value = key is "--experimental-loose" or "--experimental-streaming" ? "true" :
                    (++i < args.Length && !args[i].StartsWith("--", StringComparison.Ordinal) ? args[i] :
                    throw new ArgumentException($"Missing value for {key}."));
                if (!options.TryAdd(key, value))
                    throw new ArgumentException($"Duplicate option {key}.");
            }

            string Required(string name) => options.Remove(name, out var value) ? value :
                throw new ArgumentException($"Required option {name}.");
            string Optional(string name, string fallback) => options.Remove(name, out var value) ? value : fallback;
            void CheckOptions()
            {
                if (options.Count != 0)
                    throw new ArgumentException($"Unknown options: {string.Join(", ", options.Keys)}.");
            }

            switch (args[0])
            {
                case "scan":
                case "optimize":
                    bool optimize = args[0] == "optimize";
                    string game = Required("--game-dir");
                    string catalog = Required("--file-list");
                    string profile = optimize ? Required("--profile") : Optional("--profile", "strong");
                    string report = Optional("--report", "");
                    string output = optimize ? Required("--output") : "";
                    if (!Caps.TryGetValue(profile, out int cap))
                        throw new ArgumentException("Unknown profile.");
                    if (!int.TryParse(Optional("--max-entry-mib", "64"), out int limit) || limit is < 1 or > 128)
                        throw new ArgumentException("Entry budget must be 1–128 MiB.");
                    bool paired = Optional("--experimental-streaming", "") == "true";
                    CheckOptions();
                    return Process(game, catalog, profile, cap, limit << 20, output, report, paired);
                case "self-test":
                    CheckOptions();
                    SelfTest.Run();
                    return 0;
                case "verify":
                    string patch = Required("--patch");
                    CheckOptions();
                    VerifyPayload(patch);
                    Console.WriteLine("Patch file checksums and texture layout verified.");
                    return 0;
                case "pack":
                    patch = Required("--patch");
                    output = Required("--output");
                    CheckOptions();
                    VerifyPayload(patch);
                    PatchPak.Export(patch, output);
                    return 0;
                case "install":
                    game = Required("--game-dir");
                    patch = Required("--patch");
                    bool experimental = Optional("--experimental-loose", "") == "true";
                    CheckOptions();
                    if (experimental) VerifyPayload(patch);
                    PatchOperations.Install(game, patch, experimental);
                    return 0;
                case "uninstall":
                    game = Required("--game-dir");
                    CheckOptions();
                    PatchOperations.Uninstall(game);
                    return 0;
                default:
                    throw new ArgumentException($"Unknown operation {args[0]}.");
            }
        }
        catch (Exception ex) when (ex is ArgumentException or IOException or InvalidDataException or UnauthorizedAccessException or InvalidOperationException)
        {
            Console.Error.WriteLine(ex.Message);
            return 1;
        }
    }

    internal static void VerifyPayload(string patch)
    {
        string root = PatchOperations.ExistingDirectory(patch);
        var files = PatchOperations.Verify(root).Files
            .ToDictionary(file => file.RelativePath, StringComparer.OrdinalIgnoreCase);
        foreach (var file in files.Values)
        {
            if (PakTextures.IsCompanionPath(file.RelativePath)) continue;
            var texture = OniTexture.Read(File.ReadAllBytes(PatchOperations.CheckedPath(root, file.RelativePath)), true);
            PatchTexture? companion = null;
            if (file.RelativePath.StartsWith(PakTextures.Prefix, StringComparison.OrdinalIgnoreCase))
                files.TryGetValue(PakTextures.CompanionPath(file.RelativePath), out companion);
            if (texture.HasStreamingMetadata != (companion is not null))
                throw new InvalidDataException($"Incomplete streaming pair: {file.RelativePath}");
            if (companion is not null)
                OniTexture.ValidatePair(texture, OniTexture.Read(
                    File.ReadAllBytes(PatchOperations.CheckedPath(root, companion.RelativePath))));
        }
    }

    internal static int Process(string gameDir, string catalog, string profile, int cap, int entryBudget,
        string outputDir, string reportDir, bool enableStreaming = false)
    {
        string game = PatchOperations.ExistingDirectory(gameDir);
        string output = outputDir.Length == 0 ? "" : PrepareDirectory(outputDir, game);
        string reports = reportDir.Length == 0 ? output : PrepareDirectory(reportDir, game);
        if (output.Length != 0 && File.Exists(PatchOperations.CheckedPath(output, "otrs-manifest.json")))
        {
            PatchOperations.Verify(output);
            throw new InvalidOperationException("Output already contains a finished patch. Use a new output directory.");
        }

        var paths = PakTextures.LoadCatalog(catalog);
        var report = new Report { Profile = profile, CatalogTextures = paths.Count };
        var written = new List<string>();
        var seen = new HashSet<ulong>();
        var earlierCompanions = new HashSet<ulong>();
        bool interrupted = false;
        ConsoleCancelEventHandler stop = (_, args) => { args.Cancel = true; Volatile.Write(ref interrupted, true); };
        Console.CancelKeyPress += stop;
        try
        {
            string[] paks = Directory.EnumerateFiles(game, "*.pak", SearchOption.TopDirectoryOnly)
                .Where(p => string.Equals(Path.GetFileName(p), "re_chunk_000.pak", StringComparison.OrdinalIgnoreCase) ||
                    IsOfficialPatchName(Path.GetFileName(p)))
                .OrderByDescending(p => p, StringComparer.OrdinalIgnoreCase)
                .ToArray();
            if (paks.Length == 0)
                throw new InvalidDataException("No re_chunk_000.pak or numbered patch PAK found in the game directory.");

            foreach (string pakPath in paks)
            {
                if (Volatile.Read(ref interrupted)) break;
                using var pak = OpenArchive(game, pakPath, paths, report);
                if (pak == null)
                    break; // A failed higher-priority archive can shadow entries of every lower-priority archive.
                var companions = pak.Entries.Where(e => PakTextures.IsCompanionPath(e.path!))
                    .GroupBy(e => e.CombinedHash).ToDictionary(g => g.Key, g => g.ToArray());
                var ambiguousBaseHashes = enableStreaming
                    ? pak.Entries.Where(e => !PakTextures.IsCompanionPath(e.path!)).GroupBy(e => e.CombinedHash)
                        .Where(group => group.Skip(1).Any()).Select(group => group.Key).ToHashSet()
                    : null;
                var pairedChanges = new HashSet<ulong>();
                foreach (var entry in pak.Entries.OrderBy(e => PakTextures.IsCompanionPath(e.path!)))
                {
                    if (Volatile.Read(ref interrupted)) break;
                    if (!seen.Add(entry.CombinedHash)) continue;
                    string path = entry.path!;
                    report.FoundTextures++;
                    try
                    {
                        if (PakTextures.IsCompanionPath(path))
                        {
                            if (!pairedChanges.Contains(entry.CombinedHash)) Increment(report.Excluded, "streaming-pair");
                            continue;
                        }
                        var companionHash = PakUtils.GetFilepathHash(PakTextures.CompanionPath(path));
                        if (paths.ContainsKey(companionHash))
                        {
                            if (!enableStreaming || !IsMaterialPath(path))
                                throw new InvalidDataException("streaming-pair");
                            if (ambiguousBaseHashes?.Contains(entry.CombinedHash) == true ||
                                earlierCompanions.Contains(companionHash) || !companions.TryGetValue(companionHash, out var candidate) || candidate.Length != 1)
                                throw new InvalidDataException("streaming-pair-cross-archive-or-ambiguous");
                            if (OptimizePair(pak, entry, candidate[0], cap, entryBudget, output, written, report))
                                pairedChanges.Add(companionHash);
                            continue;
                        }
                        if (!IsMaterialPath(path))
                        {
                            Increment(report.Excluded, "protected-or-nonmaterial-path");
                            continue;
                        }
                        PatchOperations.ValidateTexturePath(path);
                        var original = PakTextures.ReadTexture(pak, entry, entryBudget);
                        var texture = OniTexture.Read(original);
                        report.ParsedTextures++;
                        Increment(report.ResolutionCounts, $"{texture.Width}x{texture.Height}");
                        Increment(report.FormatCounts, ((ReeLib.DDS.DxgiFormat)texture.Format).ToString());
                        int level = texture.SelectLevel(cap);
                        if (level == 0)
                        {
                            Increment(report.Excluded, "within-profile-cap");
                            continue;
                        }
                        if (output.Length != 0)
                        {
                            WriteOrResume(output, path, texture.Rewrite(level));
                            written.Add(path);
                        }
                        report.Changed++;
                        report.OriginalDataBytes += original.Length;
                        report.OptimizedDataBytes += texture.OutputSize(level);
                        report.EstimatedGpuTextureBytesSaved += texture.BlockBytes - texture.RetainedBlockBytes(level);
                    }
                    catch (InvalidDataException e)
                    {
                        Increment(report.Excluded, e.Message);
                    }
                    catch (EndOfStreamException)
                    {
                        report.ValidationErrors++;
                        Increment(report.Excluded, "truncated-resource");
                    }
                    catch (NotSupportedException)
                    {
                        report.ValidationErrors++;
                        Increment(report.Excluded, "resource-exceeds-output-cap");
                    }
                }
                earlierCompanions.UnionWith(companions.Keys);
            }
        }
        finally
        {
            Console.CancelKeyPress -= stop;
        }

        if (reports.Length != 0)
        {
            WriteReport(reports, "otrs-report.json", JsonSerializer.Serialize(report, JsonOptions));
            WriteReport(reports, "otrs-report.txt",
                $"Catalog textures: {report.CatalogTextures}\nFound: {report.FoundTextures}\nChanged: {report.Changed}\n" +
                $"Excluded: {report.ExcludedCount}\nOriginal TEX bytes: {report.OriginalDataBytes}\n" +
                $"Optimized TEX bytes: {report.OptimizedDataBytes}\n" +
                $"Estimated GPU BC payload reduction (not measured KGSL): {report.EstimatedGpuTextureBytesSaved}\n" +
                $"Validation errors: {report.ValidationErrors}\n" +
                string.Join("\n", report.Excluded.Select(e => $"{e.Key}: {e.Value}")) + "\n" +
                string.Join("\n", report.ArchiveErrors));
        }
        Console.WriteLine(JsonSerializer.Serialize(report, JsonOptions));
        if (interrupted) return 130;
        if (report.ArchiveErrors.Count != 0) return 1;
        if (output.Length != 0)
            PatchOperations.WriteManifest(output, written);
        return 0;
    }

    private static bool OptimizePair(PakFile pak, ReeLib.Pak.PakEntry baseEntry, ReeLib.Pak.PakEntry companion,
        int cap, int budget, string output, List<string> written, Report report)
    {
        if (baseEntry.decompressedSize is <= 0 || companion.decompressedSize is <= 0 ||
            baseEntry.decompressedSize > budget || companion.decompressedSize > budget - baseEntry.decompressedSize)
            throw new InvalidDataException("streaming-pair-size-limit");

        string basePath = baseEntry.path!;
        string streamPath = companion.path!;
        PatchOperations.ValidateTexturePath(basePath);
        PatchOperations.ValidateTexturePath(streamPath);
        byte[] originalBase = PakTextures.ReadTexture(pak, baseEntry, budget);
        byte[] originalFull = PakTextures.ReadTexture(pak, companion, budget);
        var low = OniTexture.Read(originalBase, true);
        var full = OniTexture.Read(originalFull);
        OniTexture.ValidatePair(low, full);
        report.ParsedTextures += 2;
        Increment(report.ResolutionCounts, $"{low.Width}x{low.Height}");
        Increment(report.ResolutionCounts, $"{full.Width}x{full.Height}");
        string format = ((ReeLib.DDS.DxgiFormat)full.Format).ToString();
        Increment(report.FormatCounts, format);
        Increment(report.FormatCounts, format);
        int level = full.SelectLevel(cap);
        if (level == 0)
        {
            Increment(report.Excluded, "within-profile-cap");
            return false;
        }
        if (level >= low.Levels)
            throw new InvalidDataException("streaming-pair-insufficient-base-mips");

        // Trimming both chains by the same amount retains the existing streaming mip delta and flags.
        if (output.Length != 0)
        {
            byte[] resizedBase = low.Rewrite(level);
            byte[] resizedFull = full.Rewrite(level);
            OniTexture.ValidatePair(OniTexture.Read(resizedBase, true), OniTexture.Read(resizedFull));
            WriteOrResume(output, basePath, resizedBase);
            WriteOrResume(output, streamPath, resizedFull);
            written.Add(basePath);
            written.Add(streamPath);
        }

        report.Changed += 2;
        report.OriginalDataBytes += originalBase.Length + (long)originalFull.Length;
        report.OptimizedDataBytes += low.OutputSize(level) + (long)full.OutputSize(level);
        // Base and companion share logical mip coverage and only the full chain is counted in the estimate.
        report.EstimatedGpuTextureBytesSaved += full.BlockBytes - full.RetainedBlockBytes(level);
        return true;
    }

    private static ReeLib.PakFile? OpenArchive(string game, string path, Dictionary<ulong, string> paths, Report report)
    {
        try
        {
            return PakTextures.Open(PatchOperations.CheckedPath(game, Path.GetFileName(path)), paths);
        }
        catch (Exception e) when (e is IOException or InvalidDataException or NotImplementedException or ArgumentException)
        {
            report.ArchiveErrors.Add($"{Path.GetFileName(path)}: {e.Message}");
            return null;
        }
    }

    private static string PrepareDirectory(string path, string game)
    {
        path = Path.GetFullPath(path);
        if (path.Equals(game, StringComparison.OrdinalIgnoreCase) || PatchOperations.IsWithin(path, game))
            throw new ArgumentException("Output and reports must be outside the game installation.");
        string root = Path.GetPathRoot(path)!;
        if (path.Equals(root, StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("Use a dedicated output or report directory.");
        PatchOperations.CheckedPath(root, Path.GetRelativePath(root, path).Replace('\\', '/'));
        Directory.CreateDirectory(path);
        return PatchOperations.ExistingDirectory(path);
    }

    private static bool IsOfficialPatchName(string name) =>
        System.Text.RegularExpressions.Regex.IsMatch(name, @"\Are_chunk_000\.pak\.patch_[0-9]{3}\.pak\z",
            System.Text.RegularExpressions.RegexOptions.IgnoreCase);

    private static bool IsMaterialPath(string path)
    {
        path = path.ToLowerInvariant();
        if (path.Split('/').Any(s => s is "ui" or "gui" or "lut" or "shadow" or "font" or "icon"))
            return false;
        string name = Path.GetFileName(path);
        if (!new[] { "_alb", "_albd", "_col", "_colr", "_nrm", "_nrmr", "_nrr", "_rgh", "_met" }
            .Any(s => name.EndsWith(s + PakTextures.Suffix, StringComparison.Ordinal)))
            return false;
        return path.StartsWith(PakTextures.Prefix + "art/model/character/", StringComparison.Ordinal) ||
            path.StartsWith(PakTextures.Prefix + "art/model/stagemodel/", StringComparison.Ordinal) ||
            path.StartsWith(PakTextures.Prefix + "art/library/ground/", StringComparison.Ordinal);
    }

    private static void WriteOrResume(string output, string path, byte[] data)
    {
        string target = PatchOperations.CheckedPath(output, path);
        if (File.Exists(target))
        {
            if (new FileInfo(target).Length != data.Length || !File.ReadAllBytes(target).AsSpan().SequenceEqual(data))
                throw new IOException($"Partial output conflicts with selected profile: {path}");
            return;
        }
        var root = Path.GetPathRoot(target)!;
        if (new DriveInfo(root).AvailableFreeSpace < data.Length)
            throw new IOException($"Insufficient free space to write {path}.");
        Directory.CreateDirectory(Path.GetDirectoryName(target)!);
        target = PatchOperations.CheckedPath(output, path);
        string temp = target + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var file = new FileStream(temp, FileMode.CreateNew, FileAccess.Write))
                file.Write(data);
            File.Move(temp, target);
        }
        finally
        {
            File.Delete(temp);
        }
    }

    private static void WriteReport(string directory, string name, string content)
    {
        string target = PatchOperations.CheckedPath(directory, name);
        string temp = target + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var stream = new FileStream(temp, FileMode.CreateNew, FileAccess.Write))
            using (var writer = new StreamWriter(stream))
                writer.Write(content);
            File.Move(temp, target, true);
        }
        finally
        {
            File.Delete(temp);
        }
    }

    private static void Increment(Dictionary<string, int> counts, string key) =>
        counts[key] = counts.GetValueOrDefault(key) + 1;
}
