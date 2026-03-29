# Dashboards

## Current State

The repository currently contains only the scaffold dashboard app at `dashboards/sample_app/app.py`.

There is no Binance-specific dashboard implementation yet.

## Expected Direction

If dashboard work starts later, it should:

- live under `dashboards/<app>/`
- keep reusable UI under `dashboards/components/`
- document which project assets or DataNodes the dashboard depends on
- follow the current MainSequence dashboard and release workflow

## Release Expectations

Before claiming a dashboard is deployable:

1. Sync the project so the dashboard files are part of the pushed commit.
2. Create or select the target project image.
3. Verify the project resource exists.
4. Create the release with the current CLI workflow.
5. Verify the resulting `ResourceRelease`.

At the moment, none of those release checks have been completed for a Binance dashboard in this repository.
