# Release and versioning policy

KVR RAPID FIRE M2 uses separate version numbers for the product release and its installable components.

## Version authorities

- **Product release:** Git tag in the form `vMAJOR.MINOR.PATCH`. The existing `v2.0.0` tag is an immutable historical release; do not move or recreate it.
- **Python distribution:** `[project].version` in `pyproject.toml`. Keep `src/kvr_rapid_fire/__init__.py::__version__` exactly aligned with this value.
- **Dashboard package:** `dashboard/package.json` and the root package entry in `dashboard/package-lock.json` track the dashboard component independently.

The product release version is not required to equal either component package version. This avoids falsely presenting the M2 product tag as the Python wheel or dashboard package version.

## Release process

1. Make changes on a feature branch and open a pull request to `main`.
2. Require the CI workflow to pass: Ruff, mypy, pytest, dashboard TypeScript checks, and the Vite production build.
3. Merge the approved pull request to `main`.
4. Create and push a new, unused product tag such as `v2.0.1` from the intended release commit.
5. The tag-triggered release workflow repeats validation, builds the Python wheel and source distribution, builds the dashboard, and creates a GitHub Release with generated release notes and downloadable artifacts.

Never overwrite an existing tag or release. Release automation does not publish to PyPI, connect to MetaTrader 5, or submit broker orders.

## Safety boundary

CI and release jobs run on hosted Linux runners. They do not install the Windows-only MetaTrader5 bridge, connect to a broker, or perform trading actions. M2 remains a DEMO-only, read-only market-intelligence application.
