@echo off
rem Launcher for Windows: runs the strata-agent CLI in the uv-managed project environment (same as `uv run strata-agent`).
uv run --project "%~dp0." strata-agent %*
