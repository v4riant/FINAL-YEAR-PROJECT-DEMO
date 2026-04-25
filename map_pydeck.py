"""
PyDeck-based maps for TITAN dispatch and driver app.
Uses Streamlit's built-in st.pydeck_chart with Carto tiles (no API key).
Coordinates: inputs as [lat, lon]; internally converted to [lon, lat] for PyDeck.
"""
import pydeck as pdk


def _hex_to_rgba(hex_color, alpha=255):
    """Convert '#rrggbb' to [r, g, b, alpha]."""
    h = hex_color.lstrip("#")
    if len(h) == 6:
        return [int(h[i : i + 2], 16) for i in (0, 2, 4)] + [alpha]
    return [0, 128, 255, alpha]


def _latlon_to_lonlat(coord):
    """[lat, lon] -> [lon, lat] for PyDeck."""
    if not coord or len(coord) < 2:
        return None
    return [float(coord[1]), float(coord[0])]


def _path_latlon_to_lonlat(coords):
    """Convert list of [lat, lon] to list of [lon, lat]."""
    return [_latlon_to_lonlat(c) for c in coords if c and len(c) >= 2]


def build_route_map(
    center_lat,
    center_lon,
    zoom,
    routes=None,
    origin=None,
    destination=None,
    origin_name=None,
    destination_name=None,
    points=None,
    path_ghost=None,
    hazards=None,
    green_wave=None,
    isoline_coords=None,
    height=600,
    map_style=None,
    mapbox_key=None,
    highlight_route_index=None,
):
    """
    Build a PyDeck Deck for display with st.pydeck_chart.
    Mapbox GL JS: use map_style='mapbox://styles/mapbox/navigation-night-v1' and mapbox_key for dark mode.

    - routes: list of dicts { "coords": [[lat,lon],...], "color": "#hex" (optional) }
    - origin / destination: [lat, lon] or None (origin = Mapbox Point = snapped to road)
    - isoline_coords: 5-min isochrone polygon — semi-transparent blue/green coverage area
    - map_style: Mapbox style URL (e.g. satellite-streets-v12, navigation-night-v1)
    - mapbox_key: Mapbox access token (required when using mapbox:// style)
    - highlight_route_index: if set, this route is drawn last (on top) and thicker (7px)
    """
    view = pdk.ViewState(
        latitude=center_lat,
        longitude=center_lon,
        zoom=zoom,
        pitch=0,
        bearing=0,
    )
    layers = []

    # Route polylines (PathLayer) — 4 distinct colors: red, cyan, yellow, green. Highlighted route drawn last (on top) and thicker.
    if routes:
        route_colors = ["#ff003c", "#00f3ff", "#ffcc00", "#00ff9d"]
        idx_order = []
        if highlight_route_index is not None and 0 <= highlight_route_index < len(routes):
            for i in range(min(4, len(routes))):
                if i != highlight_route_index:
                    idx_order.append(i)
            idx_order.append(highlight_route_index)
        else:
            idx_order = list(range(min(4, len(routes))))
        for i in idx_order:
            r = routes[i] if i < len(routes) else None
            if not r:
                continue
            coords = r.get("coords") or []
            if len(coords) < 2:
                continue
            path = _path_latlon_to_lonlat(coords)
            color_hex = r.get("color") or route_colors[i % len(route_colors)]
            rgba = _hex_to_rgba(color_hex, 240)
            is_highlight = i == highlight_route_index
            w = 7 if is_highlight else 4
            w_min = 4 if is_highlight else 2
            layers.append(
                pdk.Layer(
                    "PathLayer",
                    data=[{"path": path, "color": rgba}],
                    get_path="path",
                    get_color="color",
                    get_width=w,
                    width_scale=1,
                    width_min_pixels=w_min,
                    width_units="pixels",
                    cap_rounded=True,
                    joint_rounded=True,
                )
            )

    # 5-min isochrone (reachability zone) — semi-transparent blue/green high-tech coverage area
    if isoline_coords and len(isoline_coords) >= 3:
        try:
            poly_lonlat = _path_latlon_to_lonlat(isoline_coords)
            if poly_lonlat and len(poly_lonlat) >= 3:
                layers.append(
                    pdk.Layer(
                        "PolygonLayer",
                        data=[{"polygon": poly_lonlat, "color": [0, 200, 255, 50]}],
                        get_polygon="polygon",
                        get_fill_color="color",
                        get_line_color=[0, 220, 255, 180],
                        get_line_width=40,
                        line_width_min_pixels=2,
                        pickable=False,
                    )
                )
        except Exception:
            pass

    # Ghost trail (dashed path)
    if path_ghost and len(path_ghost) >= 2:
        path = _path_latlon_to_lonlat(path_ghost)
        layers.append(
            pdk.Layer(
                "PathLayer",
                data=[{"path": path, "color": [0, 255, 157, 180]}],
                get_path="path",
                get_color="color",
                get_width=4,
                width_units="pixels",
                width_min_pixels=2,
                cap_rounded=True,
                joint_rounded=True,
            )
        )

    # Origin / Destination: pin icon 📍 (small dot under pin, no big circle)
    _pin_radius = 14
    _pin_label_size = 12
    scatter_data = []
    text_label_data = []
    if origin and len(origin) >= 2:
        lonlat = _latlon_to_lonlat(origin)
        scatter_data.append({
            "coordinates": lonlat,
            "radius": _pin_radius,
            "color": _hex_to_rgba("#2196F3"),
            "name": "ORIGIN" + (f": {origin_name}" if origin_name else ""),
        })
        text_label_data.append({"coordinates": lonlat, "text": "📍", "name": "ORIGIN" + (f" — {origin_name}" if origin_name else "")})
    if destination and len(destination) >= 2:
        lonlat = _latlon_to_lonlat(destination)
        scatter_data.append({
            "coordinates": lonlat,
            "radius": _pin_radius,
            "color": _hex_to_rgba("#f44336"),
            "name": "DESTINATION" + (f": {destination_name}" if destination_name else ""),
        })
        text_label_data.append({"coordinates": lonlat, "text": "📍", "name": "DESTINATION" + (f" — {destination_name}" if destination_name else "")})
    if points:
        for p in points:
            lat = p.get("lat") if p.get("lat") is not None else p.get("current_lat")
            lon = p.get("lon") if p.get("lon") is not None else p.get("current_lon")
            if lat is None or lon is None:
                coords = p.get("coordinates")
                if coords and len(coords) >= 2:
                    lonlat = _latlon_to_lonlat(coords) if coords[0] < 90 else list(coords)
                else:
                    continue
            else:
                lonlat = [float(lon), float(lat)]
            scatter_data.append({
                "coordinates": lonlat,
                "radius": p.get("radius", 100),
                "color": _hex_to_rgba(p.get("color", "#4CAF50"), p.get("alpha", 255)),
                "name": p.get("name", ""),
            })
    if hazards:
        for h in hazards:
            lat, lon = h.get("lat"), h.get("lon")
            if lat is None or lon is None:
                continue
            scatter_data.append({
                "coordinates": [float(lon), float(lat)],
                "radius": 80,
                "color": _hex_to_rgba("#ff9800"),
                "name": str(h.get("type", "Hazard")),
            })
    if green_wave:
        for s in green_wave:
            lat, lon = s.get("Lat"), s.get("Lon")
            if lat is None or lon is None:
                continue
            scatter_data.append({
                "coordinates": [float(lon), float(lat)],
                "radius": 350,
                "color": [0, 255, 0, 75],
                "name": str(s.get("Area", "Green Wave")),
            })
    if scatter_data:
        layers.append(
            pdk.Layer(
                "ScatterplotLayer",
                data=scatter_data,
                get_position="coordinates",
                get_radius="radius",
                get_fill_color="color",
                get_line_color="color",
                line_width_min_pixels=1,
                pickable=True,
            )
        )
    # Pin icon labels (📍)
    if text_label_data:
        try:
            layers.append(
                pdk.Layer(
                    "TextLayer",
                    data=text_label_data,
                    get_position="coordinates",
                    get_text="text",
                    get_size=_pin_label_size,
                    get_color=[255, 255, 255],
                )
            )
        except Exception:
            pass

    if not layers:
        layers.append(
            pdk.Layer(
                "ScatterplotLayer",
                data=[{"coordinates": [center_lon, center_lat], "radius": 1, "color": [0, 0, 0, 0]}],
                get_position="coordinates",
                get_radius="radius",
                get_fill_color="color",
            )
        )

    api_keys = {}
    if mapbox_key and str(mapbox_key).strip():
        api_keys["mapbox"] = mapbox_key
    map_provider = "mapbox" if (map_style and "mapbox" in (map_style or "")) else "carto"
    return pdk.Deck(
        layers=layers,
        initial_view_state=view,
        map_style=map_style,
        api_keys=api_keys if api_keys else None,
        map_provider=map_provider,
        tooltip={"html": "<b>{name}</b>", "style": {"backgroundColor": "steelblue", "color": "white"}},
    )
