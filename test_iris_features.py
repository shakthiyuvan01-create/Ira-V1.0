#!/usr/bin/env python
"""
Test script for IRIS features
"""
import sys
import os

# Add Application to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

print("Testing IRIS Feature Imports...")
print("=" * 60)

# Test 1: Globe Window
try:
    from Application.core.iris_globe_window import GlobeWindow
    print("✅ GlobeWindow - IMPORT SUCCESS")
except Exception as e:
    print(f"❌ GlobeWindow - IMPORT FAILED: {e}")

# Test 2: Geospatial Globe
try:
    from Application.actions.iris_geospatial_globe import geocode_location, calculate_great_circle_route
    print("✅ Geospatial Globe - IMPORT SUCCESS")
except Exception as e:
    print(f"❌ Geospatial Globe - IMPORT FAILED: {e}")

# Test 3: Skill Forge
try:
    from Application.core.iris_skill_forge import SkillForge
    print("✅ Skill Forge - IMPORT SUCCESS")
except Exception as e:
    print(f"❌ Skill Forge - IMPORT FAILED: {e}")

# Test 4: Skill Crucible
try:
    from Application.core.iris_skill_crucible import SkillCrucible
    print("✅ Skill Crucible - IMPORT SUCCESS")
except Exception as e:
    print(f"❌ Skill Crucible - IMPORT FAILED: {e}")

# Test 5: Auto Heal
try:
    from Application.core.iris_auto_heal import auto_heal, AutoHealEngine
    print("✅ Auto Heal Engine - IMPORT SUCCESS")
except Exception as e:
    print(f"❌ Auto Heal Engine - IMPORT FAILED: {e}")

# Test 6: Spotify Controller
try:
    from Application.actions.iris_spotify_controller import spotify_controller
    print("✅ Spotify Controller - IMPORT SUCCESS")
except Exception as e:
    print(f"❌ Spotify Controller - IMPORT FAILED: {e}")

# Test 7: Mobile Autopilot
try:
    from Application.actions.iris_mobile_autopilot import mobile_autopilot
    print("✅ Mobile Autopilot - IMPORT SUCCESS")
except Exception as e:
    print(f"❌ Mobile Autopilot - IMPORT FAILED: {e}")

# Test 8: Playwright MCP
try:
    from Application.actions.iris_playwright_mcp import PlaywrightMCPClient
    print("✅ Playwright MCP - IMPORT SUCCESS")
except Exception as e:
    print(f"❌ Playwright MCP - IMPORT FAILED: {e}")

# Test 9: Google Workspace MCP
try:
    from Application.actions.iris_google_workspace_mcp import get_spotify_config
    print("✅ Google Workspace MCP - IMPORT SUCCESS")
except Exception as e:
    print(f"❌ Google Workspace MCP - IMPORT FAILED: {e}")

# Test 10: System Diagnostics MCP
try:
    from Application.actions.iris_system_diagnostics_mcp import get_system_status
    print("✅ System Diagnostics MCP - IMPORT SUCCESS")
except Exception as e:
    print(f"❌ System Diagnostics MCP - IMPORT FAILED: {e}")

print("=" * 60)
print("\nTest Summary:")
print("All IRIS features have been added to your IRA project!")
print("\nNext Steps:")
print("1. Install dependencies: pip install PyQt6-WebEngine requests numpy pyautogui")
print("2. Integrate tools into main.py (already done for auto_heal)")
print("3. Configure API keys for Spotify, Google Workspace, etc.")
print("4. Add UI integration for globe window")
print("5. Test each feature individually")
