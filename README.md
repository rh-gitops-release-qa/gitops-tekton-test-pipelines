# GitOps test pipelines

Tekton pipelines, tasks and the test image used to test OpenShift GitOps releases. This is
the only home of the test code; other repositories call it and keep what is specific to
them:

| Repository | Keeps |
|---|---|
| this one | pipelines, tasks, step actions, test scripts, test image |
| `rh-gitops-midstream/catalog` | catalog builds, Konflux `IntegrationTestScenario`s |
| `rh-gitops-release-qa/hive-ops` | test clusters, secrets, release-candidate launchers |

## Layout

| Path | Contents |
|---|---|
| `pipelines/` | Pipelines. `catalog-gitops-z-stream.yaml` is the release test, `gitops-xks.yaml` the same idea on EKS and GKE. |
| `tasks/` | Tasks the pipelines use. `hive-suite-leg.yaml` runs suites on one cluster, from claim to release. |
| `stepactions/` | Steps shared between tasks |
| `test-image/` | The image the suites run in, and the scripts that run them |
| `examples/` | PipelineRuns to start a pipeline by hand |
| `docs/` | [How the Konflux integration tests work](docs/integration-tests.md) |

## Using it

Point a git resolver at this repository, and set `CATALOG_TASK_REVISION` to the same
revision, because the pipeline reads its tasks and test scripts from there:

```yaml
pipelineRef:
  resolver: git
  params:
    - {name: url, value: https://github.com/rh-gitops-release-qa/gitops-tekton-test-pipelines}
    - {name: revision, value: main}
    - {name: pathInRepo, value: pipelines/catalog-gitops-z-stream.yaml}
params:
  - {name: CATALOG_TASK_REVISION, value: main}
```

`CATALOG_TASK_URL` and `CATALOG_TASK_REVISION` keep their names from when this code lived
in the catalog repository. They mean this repository.

## Contributing

`main` takes changes only through pull requests. These tasks run with credentials for our
test clusters, so treat a merge as access to them.

- **This repository is public.** No credentials, internal host names, embargoed CVE details
  or logs. Secrets are named by parameter and live on the cluster that runs the pipeline.
- Workflows must not use secrets on pull requests.
- Run the checks locally with `python3 scripts/check_tekton.py` (needs PyYAML) and
  `shellcheck -x -S error`.

## History

Moved from `rh-gitops-midstream/catalog` with its history on 2026-12-25. "catalog PR 123" in
older commit messages is a pull request there.
