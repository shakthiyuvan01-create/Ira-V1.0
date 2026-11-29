"""3D globe and maps tool.

Connects the geospatial globe (ported from the owner's Brahma Sol and kept in
core/iris_globe_window.py and actions/iris_geospatial_globe.py) to IRA's tool
system. The globe opens as its own window, so IRA's orb HUD is unchanged.
"""
from __future__ import annotations


def _window():
    from core.iris_globe_window import GlobeWindow
    window = GlobeWindow.get_instance()
    if window is None:
        raise RuntimeError("The globe window could not be created.")
    return window


def globe_view(parameters: dict | None = None, player=None) -> str:
    p = parameters or {}
    action = (p.get("action") or "open").strip().lower()
    place = (p.get("location") or p.get("origin") or "").strip()
    destination = (p.get("destination") or "").strip()
    try:
        if action == "close":
            _window().close_globe()
            return "Closed the globe."

        window = _window()
        window.open_globe(mode=p.get("mode") or None)

        if action in ("open", "show"):
            if place:
                window.show_location(place)
                return f"Opened the globe at {place}."
            return "Opened the 3D globe."
        if action == "location":
            info = window.show_location(place)
            return f"Showing {info.get('location') or place} on the globe."
        if action == "flight_route":
            r = window.show_route(place, destination)
            return (f"Flight route {r['origin'].split(',')[0]} to {r['destination'].split(',')[0]}: "
                    f"{r['distance_km']:,.0f} km, about {r['flight_time']}.")
        if action == "driving_route":
            r = window.show_driving_route(place, destination)
            return (f"Driving route from {place} to {destination}: "
                    f"{r.get('distance_km', 0):,.0f} km, about {r.get('duration_str') or 'unknown time'}.")
        if action == "iss":
            info = window.show_iss_tracker() or {}
            lat, lon = info.get("lat"), info.get("lon")
            where = f" It is over {lat:.1f}, {lon:.1f}." if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) else ""
            return "Tracking the International Space Station live." + where
        if action == "earthquakes":
            quakes = window.show_earthquakes(float(p.get("min_magnitude") or 2.5)) or []
            return f"Showing {len(quakes)} earthquakes from the last day on the globe."
        if action == "nearby":
            places = window.show_nearby(p.get("query") or "restaurants", place or None) or []
            names = ", ".join(x.get("name", "") for x in places[:5] if x.get("name"))
            return f"Found {len(places)} places nearby" + (f": {names}." if names else ".")
        if action == "flights":
            flights = window.show_live_flights(place or None) or []
            return f"Showing {len(flights)} live flights" + (f" near {place}." if place else ".")
        if action == "weather_radar":
            window.toggle_weather_radar(str(p.get("enable", "true")).lower() != "false")
            return "Toggled the live weather radar on the globe."
        return f"Unknown globe action '{action}'."
    except Exception as exc:
        return f"The globe couldn't do that: {exc}"


TOOL = {
    "name": "globe_view",
    "description": (
        "Interactive 3D Earth globe and maps: show a place, flight route or driving "
        "route between cities, live ISS position, recent earthquakes, nearby places, "
        "live flights over an area, or weather radar."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "open | close | location | flight_route | driving_route | iss | earthquakes | nearby | flights | weather_radar"},
            "location": {"type": "STRING", "description": "Place name; the origin for routes"},
            "destination": {"type": "STRING", "description": "Destination for flight_route or driving_route"},
            "query": {"type": "STRING", "description": "What to find for nearby, e.g. cafes"},
            "min_magnitude": {"type": "NUMBER", "description": "Minimum magnitude for earthquakes"},
        },
        "required": ["action"],
    },
    "handler": globe_view,
}
