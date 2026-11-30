# Phase 3 PAK evidence

The PAK tracer does not modify game archives. Run capture on the Linux side of the same Wine/Proton session, where the archive paths and processes are visible. Capture needs Python 3.11 or newer, strace with `--syscall-limit` and a permitted ptrace relationship. Linux host and Android/PRoot ptrace restrictions differ. If the runtime denies tracing, record the failure and retain existing OS security settings. The host test does not establish Android compatibility.

For the live session, set `game` to the actual Linux-visible game directory and `logs` to a private, writable directory outside the game tree. Use a new output path each run.

```bash
python3 pak-trace.py capture \
  --archive "official=$game/re_chunk_000.pak.patch_001.pak" \
  --archive "otrs=$game/re_chunk_000.pak.patch_002.pak" \
  --output "$logs/pak-events.jsonl" --raw "$logs/pak-spool.txt" \
  --limit 10000 --pid "$wine_game_pid"

python3 pak-trace.py analyze --input "$logs/pak-events.jsonl" \
  --archive "official=$game/re_chunk_000.pak.patch_001.pak" \
  --archive "otrs=$game/re_chunk_000.pak.patch_002.pak"
```

Attach is subject to the kernel's ptrace permissions and misses activity before attach. If allowed, wrap the normal launch command with `capture [options] -- COMMAND ARGUMENTS` from startup. Preserve the original Steam client, command arguments, credentials and Proton settings. The trace filters to explicitly selected files and traces at most the requested number of matching syscalls. Event JSON exposes archive labels, timestamp, operation and byte counts or offsets. The optional raw spool includes archive pathnames and may be reused using `sanitize --input SPOOL --output NEW_JSONL --archive LABEL=PAK` if the launcher is killed before normal serialization. Store the spool privately. Do not share it publicly. A zero-event log is ambiguous if attach was denied, if setup failed, or if capture stopped before the title loaded. Tracing introduces timing overhead. Use untraced sessions for memory/FPS comparisons.

- An open records successful access and timestamp. Compare Archive 001 and 002 open/read chronology for the same run. Archive mount distinction and precedence require stronger evidence.
- Positive sequential reads count bytes with unknown position. Shared handles and asynchronous calls make inferred offsets unreliable.
- A mapping is only a mapped address range. Page faulting and resource consumption are separate.
- Positioned reads support partial and full payload coverage by intersecting offsets with plain v4 index entries. Full coverage can still be prefetch. The analyzer declines encrypted, remapped or chunk-backed indexes and continues reporting observed I/O on those archives. Payload evidence can only use the exact same archive file as capture.
- Overlap samples identify the same resource hash in multiple readable indexes. Evidence is stronger when the OTRS resource is fully read and the official resource is not read during the same interval. Open order on its own does not establish override priority.

## Match an observed image to OTRS content

For a resource sampled from a draw with independent graphics capture/debugging, export the raw BC bytes of its bound image's top mip, without DDS headers or row padding. Pass the width, height and DXGI format from the same observed binding. Select an entry hash from the scoped trace or known patch catalog. The tool computes the corresponding OTRS payload fingerprint while dropping file-row padding.

```bash
python3 pak-trace.py compare-mip \
  --pak "$game/re_chunk_000.pak.patch_002.pak" --entry-hash 0123456789abcdef \
  --draw-mip "$logs/observed-mip0.bc" --draw-descriptor 1024x512:98
```

A match confirms the observed resource bytes and descriptor equal the chosen OTRS entry. It does not establish archive causality if the baseline also produces identical bytes. That requires comparing the same scene against the baseline and linking the bound image to the candidate's independent positioned-read evidence. No graphics capture layer is bundled. A renderer that decompresses or rewrites its format may prevent an exact match. Omitting both `--draw-mip` and `--draw-descriptor` prints the expected fingerprint only. Keep game-derived bytes and hashes local.

## Tests

`python3 tools/phase3/test-pak-trace.py` runs synthetic parser, index, coverage and top-mip fingerprint tests. `OLR_TEST_STRACE=1 python3 tools/phase3/test-pak-trace.py` also launches a local isolated process to perform a real positional read against a synthetic PAK. None of these tests demonstrates Onimusha's actual patch load behavior.

Neither a trace nor the match method requires altering the base PAK, the official patch, authentication, or loader settings.
