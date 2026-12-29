# Local conversion benchmark

Essentials took about **90% fewer compressed bytes** than Full for these local
Linux amd64 builds. Worker memory and typical PDF rotation times were close.
Full had a lower p95 for the mixed queue. A single run on a shared desktop
cannot establish which profile is faster.

## Measurements

These local images came from [f2d0e99](https://github.com/paladini/i-love-open-converter/commit/f2d0e99f3c0db9ae726ec5fab52724fe62f00d0d).
They predate subsequent release work. Use measurements from the published
manifests for release download estimates.

| Metric | [Essentials](essentials.json) | [Full](full.json) |
| --- | ---: | ---: |
| Compressed OCI payload | [107,313,681 B](essentials-oci.json) | [1,061,319,647 B](full-oci.json) |
| Unpacked layer tar bytes | 306,445,312 | 2,466,293,248 |
| Local Docker image size | 431 MB | 3.58 GB |
| Cold services to both healthy, image already loaded | 12.574 s | 14.184 s |
| Web / worker peak RSS, decimal MB | 107.54 / 83.45 | 138.55 / 82.99 |
| Shared data high water including retained outputs | 154.36 MB | 154.23 MB |
| Web / worker scratch high water observed in `/tmp` | 0 / 0 B | 0 / 0 B |
| JPEG to PNG p50 / p95 | 458 / 524 ms | 488 / 707 ms |
| Six-page PDF rotation p50 / p95 | 104 / 134 ms | 103 / 132 ms |
| Mixed queue p50 / p95 | 466 / 1,019 ms | 504 / 937 ms |

The Windows host used Docker Desktop with Engine 29.7.2 and Compose 5.4.0,
16 logical CPUs on a Ryzen 7 3700X and 16.72 GB available to Docker.
Each service had a two-CPU quota, a 3 GiB memory limit and a 768 MiB
`/tmp` tmpfs. The benchmark used an isolated 256 MiB tmpfs for shared data
and 100 ms worker polling. The normal bind mount and one-second polling
interval can produce different results. Docker image size includes shared
layers and varies by storage backend. It cannot predict additional disk use.

Each run warmed both operations once, then measured 30 single JPEG uploads,
30 single PDF uploads and 30 alternating uploads submitted in groups of three.
The JPEG is seeded synthetic noise at 1280 x 960, quality 85. Each PDF page
uses a 384 x 288 version of the image. All jobs used the local API. The client
measured from submission through complete result download, polling at 25 ms
intervals and reading batched results in submission order. Percentiles use
nearest rank. Monitors sampled every 50 ms, reading the application processes'
Linux VmHWM counters and tmpfs usage. Separate RSS peaks cannot be summed
as a concurrent peak. Child processes, host RAM, and scratch allocations
shorter than a sampling interval are outside this measurement.

## Recovery checks

The harness disconnects during an incomplete multipart upload and verifies
the next PDF job succeeds. This tests cancellation during upload only.
It then reserves space on the disposable data volume until only 128 KiB
remains, submits the 832,527-byte JPEG, releases the reservation and verifies
a new conversion. Both baseline profiles returned HTTP 500 under pressure.
Neither probe left an extra job directory. The [Essentials retest](storage-retest.json)
with [the storage fix](https://github.com/paladini/i-love-open-converter/pull/162)
at `f7c1d17` returned HTTP 507 with `insufficient_storage` and a successful retry.
The current harness saves the report and returns a nonzero exit status on a 500. Require a 507 and zero extra directories in
new builds. A successful retry alone does not establish a clean rejection.

## Reproduce

Run on a local Linux-container Docker engine from a trusted checkout with
the locked development environment. The build needs internet access and
several GB of free disk. The harness uses random Compose project names,
loopback ports, disposable volumes and synthetic data. It does not mount
the checkout or the normal data directory in the test containers.
The following commands create local OCI archives and image tags.

```sh
uv sync --all-groups --locked
for profile in essentials full; do
  image="iloc-benchmark:$profile-$(git rev-parse --short HEAD)"
  docker buildx build --platform linux/amd64 --provenance=false \
    --build-arg PROFILE="$profile" -t "$image" \
    --output "type=oci,dest=../$profile.tar" .
  docker load -i "../$profile.tar"
  uv run python scripts/report_oci_image_size.py "../$profile.tar" \
    --profile "$profile" --platform linux/amd64 --json-output "../$profile-oci.json"
  uv run python scripts/benchmark_conversions.py "$image" "../$profile.json" \
    --baseline "docs/benchmarks/$profile.json"
done
```

Use `--resilience-only` in place of `--baseline ...` for the two failure probes.
For comparable runs use the same machine, image architecture, limits and
fixtures. Investigate cold start, p50, p95, RSS, data or scratch observations
above 110% of the same profile's baseline. The harness lists these in
`investigate`. Check OCI payload and installed size separately against the
same 110% budget. For a zero scratch baseline investigate any observed use.
Repeat noisy regressions twice and compare the median of three runs before
making a performance claim. Recheck after a release build or workload change.
