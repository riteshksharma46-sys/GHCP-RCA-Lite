# ============================================================================
# rca_sso.ps1 — SSO Cookie Extraction (PLACEHOLDER)
# ============================================================================
#
# This script is a placeholder for the SSO cookie refresh process.
# It must be run from the Windows work machine where Edge is authenticated
# with your corporate SSO session.
#
# What this script refreshes:
#   - ServiceNow session cookies (via Edge CDP / existing browser session)
#   - Splunk session token (via Playwright with msedge channel)
#
# Prerequisites:
#   - Microsoft Edge installed and authenticated with corporate SSO
#   - Playwright installed: python -m playwright install msedge
#   - The rca-sso alias configured in your PowerShell profile
#
# IMPORTANT: This script does NOT contain browser automation code.
# Browser automation for cookie extraction is handled by the existing
# rca-sso tool from the parent rca-agent-GHCP project. Refer to:
#   - The rca-sso alias in Microsoft.PowerShell_profile.ps1.example
#   - The parent project's cookie extraction implementation
#
# Cookie extraction cannot be automated within the agent itself.
# The agent detects stale credentials at pre-flight and instructs the
# user to run `rca-sso` manually. See agent/preflight.py for details.
#
# Usage:
#   From PowerShell on the Windows work machine:
#     .\scripts\rca_sso.ps1
#   Or via the alias:
#     rca-sso
# ============================================================================

Write-Host ""
Write-Host "============================================" -ForegroundColor Yellow
Write-Host " RCA SSO Cookie Refresh — PLACEHOLDER" -ForegroundColor Yellow
Write-Host "============================================" -ForegroundColor Yellow
Write-Host ""
Write-Host "This script refreshes authentication cookies for:" -ForegroundColor Cyan
Write-Host "  1. ServiceNow  — session cookies via Edge CDP" -ForegroundColor White
Write-Host "  2. Splunk       — session token via Playwright (msedge)" -ForegroundColor White
Write-Host ""
Write-Host "Requirements:" -ForegroundColor Cyan
Write-Host "  - Must be run from the Windows work machine" -ForegroundColor White
Write-Host "  - Edge must be authenticated with corporate SSO" -ForegroundColor White
Write-Host "  - Playwright msedge channel must be installed" -ForegroundColor White
Write-Host ""
Write-Host "This is a placeholder. Wire up the actual cookie extraction" -ForegroundColor Red
Write-Host "from the parent rca-agent-GHCP project's rca-sso implementation." -ForegroundColor Red
Write-Host ""
