using System.Buffers.Binary;
using Otrs;

const string First = "natives/stm/object/test1.tex.251111100";
const string Second = "natives/stm/object/test2.tex.251111100";
string root = Directory.CreateTempSubdirectory("otrs-test-").FullName;
try
{
    string game = Directory.CreateDirectory(Path.Combine(root, "game")).FullName;
    File.WriteAllText(Path.Combine(game, "re_chunk_000.pak"), "original");
    string patch = Directory.CreateDirectory(Path.Combine(root, "patch")).FullName;
    byte[] tex = new byte[64];
    BinaryPrimitives.WriteUInt32LittleEndian(tex, 0x00584554);
    BinaryPrimitives.WriteInt32LittleEndian(tex.AsSpan(4), 251111100);
    string source1 = Path.Combine(patch, First);
    string source2 = Path.Combine(patch, Second);
    string target1 = Path.Combine(game, First);
    string target2 = Path.Combine(game, Second);
    Directory.CreateDirectory(Path.GetDirectoryName(source1)!);
    File.WriteAllBytes(source1, tex);
    File.WriteAllBytes(source2, tex);
    PatchOperations.WriteManifest(patch, [Second, First]);
    Assert(PatchOperations.Verify(patch).Files[0].RelativePath == First, "stable manifest ordering");
    Throws<IOException>(() => PatchOperations.WriteManifest(patch, [First]));
    Throws<InvalidDataException>(() => PatchOperations.WriteManifest(patch, ["natives/../../evil.tex.251111100"]));
    Throws<InvalidDataException>(() => PatchOperations.WriteManifest(patch, ["natives/stm/AUX.tex.251111100"]));
    const string orphan = "natives/stm/streaming/test.tex.251111100";
    string orphanPath = Path.Combine(patch, orphan);
    Directory.CreateDirectory(Path.GetDirectoryName(orphanPath)!);
    File.WriteAllBytes(orphanPath, tex);
    Throws<InvalidDataException>(() => PatchOperations.WriteManifest(patch, [orphan]));
    Throws<InvalidOperationException>(() => PatchOperations.Install(game, patch));
    Assert(!File.Exists(target1), "install requires experimental opt-in");

    File.WriteAllBytes(source1, [1, 2, 3]);
    Throws<InvalidDataException>(() => PatchOperations.Verify(patch));
    File.WriteAllBytes(source1, tex);
    Directory.CreateDirectory(Path.GetDirectoryName(target1)!);
    File.WriteAllText(target1, "pre-existing");
    Throws<IOException>(() => PatchOperations.Install(game, patch, true));
    Assert(File.ReadAllText(target1) == "pre-existing" && !File.Exists(target2), "install preserves a collision");
    File.Delete(target1);

    if (!OperatingSystem.IsWindows())
    {
        File.CreateSymbolicLink(target1, source1);
        Throws<IOException>(() => PatchOperations.Install(game, patch, true));
        File.Delete(target1);
    }

    PatchOperations.Install(game, patch, true);
    Assert(File.ReadAllBytes(target1).SequenceEqual(tex), "install copies the expected texture");
    Throws<InvalidOperationException>(() => PatchOperations.Install(game, patch, true));
    File.WriteAllText(target1, "externally modified");
    Throws<InvalidDataException>(() => PatchOperations.Uninstall(game));
    Assert(File.Exists(target2), "uninstall preflights all owned files before removal");
    File.WriteAllBytes(target1, tex);
    PatchOperations.Uninstall(game);
    PatchOperations.Uninstall(game);
    Assert(!File.Exists(target1) && !File.Exists(target2), "rollback removes owned files");
    Assert(File.ReadAllText(Path.Combine(game, "re_chunk_000.pak")) == "original", "base PAK remains intact");

    PatchOperations.Install(game, patch, true);
    string stage = Directory.GetDirectories(Path.Combine(game, ".otrs-native-textures"), "stage-*").Single();
    File.Move(target1, Path.Combine(stage, "00000000.tex"));
    File.WriteAllText(target1, "external copy appeared during interrupted install");
    PatchOperations.Uninstall(game);
    Assert(File.Exists(target1) && !File.Exists(target2), "interrupted install only rolls back atomically moved files");
    Console.WriteLine("Patch operations tests passed.");
}
finally
{
    Directory.Delete(root, recursive: true);
}

static void Assert(bool condition, string description)
{
    if (!condition)
        throw new Exception("Failed: " + description);
}

static void Throws<T>(Action action) where T : Exception
{
    try
    {
        action();
        throw new Exception($"Expected {typeof(T).Name}");
    }
    catch (T) { }
}
