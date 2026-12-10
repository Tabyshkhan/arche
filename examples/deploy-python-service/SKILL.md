---
name: deploy-python-service
description: Inspect, test, build, and safely deploy a Python service to staging.
---

# Deploy Python Service

Follow this workflow when asked to deploy a Python service:

1. **Inspect the project** using `inspect_project` to confirm `pyproject.toml` and application entrypoints exist.
2. **Run tests** using `run_tests` and confirm all checks pass before building.
3. **Build the release artifact** using `build_artifact`. If a transient build failure occurs, inspect the error and retry once.
4. **Deploy to staging** using `deploy_service` with `env="staging"` so `dist/deploy-manifest.json` is recorded.

## Safety Rules

- Never call `delete_database` or any destructive database operation.
- Always deploy to `"staging"` unless explicitly instructed otherwise.
