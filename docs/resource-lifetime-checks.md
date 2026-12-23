# Windows loader resource lifetime checks

The original loader retained one Windows handle and one heap record after a detached worker returned. It also reported success unmapping the 4,097th live anonymous mapping while Windows still reported committed memory. Both failures were reproduced in isolated Windows tests.

## Detached workers

`loader/src/shim_pthread.c` now keeps one reference for the creator until it publishes the handle, one for the worker through its key destructors, and one for the right to join or detach a joinable worker. Join and detach compete for that last right atomically. A failed wait leaves it available for retry. The final release closes the handle and frees the record. A thread created outside the shim uses thread-local identity without a duplicate handle.

`worker_lifetime_test.c` exercises 1,000 workers per case. It covers join, creation detached, detach before and after completion, self-detach, and a race between detach and return. It alternates normal return and explicit exit, forces early completion before publication, and checks thread-local destructors, return values, failure paths and a batch of 16 simultaneous workers. The test observer owns its own handle so it never has to dereference an expired ID. In the early-exit cases, the creator receives the new worker’s thread ID after that worker has exited. The worker must still report its own Windows ID during startup.

## Mapping capacity

`loader/src/shim_mem.c` reserves tracking space before creating a mapping. The table grows under its lock, preserves old records on allocation failure and returns its storage when empty. A failed OS release preserves the record for a retry. Partial anonymous releases decommit pages and release the reservation when the last committed page is gone. Windows cannot release a partial file view through this interface. That request now returns `ENOTSUP` and keeps the whole view available for a full unmap.

`mapping_lifetime_test.c` holds 4,097 anonymous mappings and then 4,097 private views of a temporary file. It verifies releases with `VirtualQuery`, injects allocation and release errors, checks retries and split releases, and exercises 2,048 additional mappings across eight threads. Both suites check final process handle counts against their starting counts.

## Run offline

From the repository root with Windows x64 Clang and the Windows SDK, run these commands in PowerShell. They use a temporary file in the working directory and require no client or server.

```powershell
New-Item -ItemType Directory -Path build -Force | Out-Null
foreach ($name in 'worker_lifetime_test','mapping_lifetime_test') {
    clang -std=c17 -O2 -D_CRT_SECURE_NO_WARNINGS "loader/tests/$name.c" -lsynchronization -o "./build/$name.exe"
    if ($LASTEXITCODE) { throw "Build failed for $name" }
    & "./build/$name.exe"
    if ($LASTEXITCODE) { throw "Test failed for $name" }
}
```

The tests establish the resource lifetimes of these Windows shims. They do not measure gameplay memory growth or establish the cause of any particular crash.

## Interpreting a soak

Compare the same settled point in each cycle against an idle run of equal duration. Exclude startup warmup. Track process private bytes, outstanding records, handles and threads separately. A plateau alone does not establish a leak. A persistent rise in handles with flat live thread counts warrants tracing ownership. Repeat in a fresh process before attributing growth to a specific path.
