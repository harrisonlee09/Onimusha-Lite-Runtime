# Onimusha Texture RAM Saver

OTRS is an offline Windows x64 CLI for a local Steam installation of Onimusha: Way of the Sword. It reads numbered patch archives before the base PAK and matches entries against the Onimusha resource filename catalog. It processes one qualifying texture at a time and writes only changed resources outside the game directory.

Download [oniws_files.list](https://raw.githubusercontent.com/kagenocookie/REE-Lib-Resources/3f14ace91dff014b3767f124e5c67212e35c02e1/oniws/oniws_files.list) from the pinned REE-Lib-Resources revision. It is a filename catalog. Never upload the output patches or game files.

```powershell
.\otrs.exe scan --game-dir "D:\SteamLibrary\steamapps\common\Onimusha" --file-list .\oniws_files.list --profile strong --report .\scan-report
.\otrs.exe optimize --game-dir "D:\SteamLibrary\steamapps\common\Onimusha" --file-list .\oniws_files.list --profile strong --output .\my-patch
.\otrs.exe verify --patch .\my-patch
.\otrs.exe pack --patch .\my-patch --output .\re_chunk_000.pak.patch_001.pak
```

Scan reports candidate counts, the estimated total output TEX bytes and the estimated reduction in BC texture payload bytes. The GPU estimate excludes alignment, cache behavior and driver allocations. Optimize generates the JSON/TXT reports and the SHA-256 manifest. The profile controls the longest dimension. `original` preserves the source, `lite` caps it at 2048, `strong` at 1024 and `ultra-strong` at 512. The tool drops existing high-resolution mip levels and preserves the stored compression and bytes of remaining levels.

The converter selects Onimusha's Modern serializer via `GameName.oniws`, independently of the shared PRAGMATA file version. Eligible resources are single-image, 2D, recognized BC-format textures in selected character, stage and ground material paths. Streaming flags, streaming companions, encrypted entries, unsupported layouts, multi-image and special-purpose resources are skipped. This version has no joint streaming-pair rewrite. A patched PAK contains only verified output changes and is reread and hashed before publication. Its filename convention comes from REE Content Editor. Loading and override priority in the retail game are awaiting validation. Export PAKs outside the game folder and choose a free numbered name for any later controlled device trial.

`--max-entry-mib` defaults to 64 and accepts up to 128. It bounds each source entry and its output, with additional memory used by archive tables and managed buffers. Scan first to estimate required space. The tool checks available space before writing each output payload. To resume an interrupted run, repeat the same optimize command with the same source and profile. Existing files are accepted only if they match the newly generated output.

## Experimental loose overrides

After backing up the existing installation, close the game before running these commands. Loose loading has not been verified in the retail game. Use a separate compatibility test and the explicit opt-in.

```powershell
.\otrs.exe install --game-dir "D:\SteamLibrary\steamapps\common\Onimusha" --patch .\my-patch --experimental-loose
.\otrs.exe uninstall --game-dir "D:\SteamLibrary\steamapps\common\Onimusha"
```

The installer checks hashes, rejects existing texture destinations and records ownership in `.otrs-native-textures` in the game directory. Uninstall removes only files still matching the journal. It preserves external modifications. Base PAKs and Steam manifests are untouched. PAK export is separate from loose install; the tool does not install the exported PAK.

## Build and test

Build with .NET SDK 10 and the .NET 8 runtime. Clone [RE-Engine-Lib](https://github.com/kagenocookie/RE-Engine-Lib/tree/9fe1901968d6b2aff91c6ef34ac2a3b7af714cff) at `9fe1901968d6b2aff91c6ef34ac2a3b7af714cff` and pass its root via `-p:REELibRoot=...`. The upstream MIT notice accompanies the binary. REE Content Editor was consulted for naming and packaging. REDox is not a dependency.

```text
dotnet run --project tools/otrs/Otrs.csproj -c Release -p:REELibRoot=<checkout> -- self-test
dotnet run --project tools/otrs-tests/Otrs.PatchTests.csproj -c Release
dotnet publish tools/otrs/Otrs.csproj -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -p:REELibRoot=<checkout>
```

Synthetic tests cover TEX round-trip, profile boundaries, BC7 payload preservation, malformed data, streaming exclusion, PAK rereading, resume, and rollback. Evaluation on legally obtained retail TEX and an S24 Ultra is still needed.
