# OTRS Phase 2 platforms

The Artifact contains compiled Linux ARM64 and Linux x64 command-line tools. On the phone, use Konsole in the DroidDeck Linux session. Confirm the terminal's userspace architecture before selecting an archive:

```sh
uname -m
file /bin/sh
ls /lib/ld-linux-aarch64.so.1 /lib64/ld-linux-x86-64.so.2 2>/dev/null
```

Use `otrs-linux-arm64.tar.gz` if the session can execute GNU AArch64 ELF programs. DroidDeck's pinned Bullseye root image is amd64. Use `otrs-linux-x64.tar.gz` in an amd64-only userspace such as a FEX guest. Both binaries use their target system's glibc and OpenSSL. Extract to a writable, executable directory inside the Linux session. The executable may need writable home storage for its bundled .NET files.

```sh
sha256sum -c SHA256SUMS
mkdir -p ~/otrs-phase2
tar -xzf otrs-linux-arm64.tar.gz -C ~/otrs-phase2
~/otrs-phase2/otrs self-test
~/otrs-phase2/otrs scan --game-dir "/path/to/Steam/steamapps/common/Onimusha" \
  --file-list "/path/to/oniws_files.list" --profile strong --report "$HOME/otrs-report"
```

The tool reads Steam archives in place from a directory the session can access. It needs room for the selected output, and the game files can stay on the phone. Keep the patch output separate from the game directory. See the README for the resource catalog, profile and installation/rollback instructions.

The archive labeled Android ARM64 experimental is a separate Bionic CLI using `/system/bin/linker64`. It is cross-built and inspected as ELF. It requires an Android shell that already permits running native executables and accessing both input and output. It has no APK, device permissions, or storage access grants. The build does not verify execution on Android or bypass the Android app sandbox. Prefer the Linux build in OLR Konsole.

Phase 1 native DLLs remain independently usable. No new engine budget, live mip control or zero-sharing runtime patch was safe to integrate. See the Phase 2 research notes shipped alongside the CLI.
