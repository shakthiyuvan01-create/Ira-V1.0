# Brahma Sol code attribution

Several IRA features are adapted from Brahma Sol, the owner's earlier desktop
assistant (reference copy: `Downloads\Brahma-sol-main`). They were merged at the
owner's request and renamed to fit IRA.

| IRA file | Adapted from |
|---|---|
| `core/iris_globe_window.py`, `actions/iris_geospatial_globe.py`, `assets/globe/` | `core/globe_window.py`, `actions/geospatial_globe.py`, `assets/globe/` |
| `core/iris_auto_heal.py`, `core/iris_skill_forge.py`, `core/iris_skill_crucible.py` | auto-heal engine, skill forge, skill crucible |
| `actions/iris_spotify_controller.py`, `actions/iris_system_diagnostics_mcp.py` | `actions/spotify_controller.py`, `actions/system_diagnostics_mcp.py` |
| `actions/iris_mobile_autopilot.py`, `actions/iris_connect.py`, `actions/iris_playwright_mcp.py`, `actions/iris_google_workspace_mcp.py` | the matching Brahma Sol actions |
| `core/workspace_snapshots.py` | `core/flowstate.py` |
| `core/learned_rules.py`, `core/window_context.py` | `core/learned_rules.py`, `core/window_context.py` |
| `actions/live_info.py` | `features/internet_speed_test.py`, `crypto_live_price.py`, `check_current_stock_prices.py`, `live_cricket_scores.py` |

The globe page bundles three.js, OrbitControls and Leaflet, which carry their
own MIT/BSD licenses, and uses OpenStreetMap, OSRM, USGS, RainViewer and
wheretheiss.at data under those services' terms.

Brahma Sol's licensing files disagree: `LICENSE` is GPL-3.0, while its README
describes a personal-use license and `TRADEMARK.md` restricts rebranded forks.
Before publishing or distributing IRA, settle which terms apply to these files.
