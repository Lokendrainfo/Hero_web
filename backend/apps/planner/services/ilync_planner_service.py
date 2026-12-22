import html
import io
import logging
import re
import zipfile
import xml.etree.ElementTree as ET
import requests
from apps.common.ttl_cache import ttl_get, ttl_set
from apps.integrations.ilync_client import IlyncClient
from apps.integrations.exceptions import (
    IlyncAPIException,
    IlyncNotFoundException,
    IlyncTimeoutException,
    IlyncAuthException
)

logger = logging.getLogger(__name__)


def _kml_color_to_hex(kml_color: str) -> str:
    """Converts KML aabbggrr color hex string into web #rrggbb."""
    raw = str(kml_color or '').strip().lstrip('#')
    if len(raw) == 8:
        bb, gg, rr = raw[2:4], raw[4:6], raw[6:8]
        return f"#{rr}{gg}{bb}".lower()
    if len(raw) == 6:
        return f"#{raw}".lower()
    return ''


def _parse_kml_coordinates(coord_text: str):
    """Parses KML coordinate tuples 'lng,lat[,alt] ...' into GeoJSON [lng, lat] pairs."""
    coords = []
    for token in str(coord_text or '').strip().split():
        parts = token.split(',')
        if len(parts) < 2:
            continue
        try:
            lng = float(parts[0])
            lat = float(parts[1])
            if -180.0 <= lng <= 180.0 and -90.0 <= lat <= 90.0:
                coords.append([lng, lat])
        except (ValueError, TypeError):
            continue
    return coords


def _parse_kml_description_attrs(description: str) -> dict:
    """Extracts key-value pairs from KML HTML description tables (`<td>key</td><td>val</td>`)."""
    attrs = {}
    if not description:
        return attrs
    cells = re.findall(r'<td[^>]*>(.*?)</td>', description, flags=re.IGNORECASE | re.DOTALL)
    cleaned = [html.unescape(re.sub(r'<[^>]+>', '', c)).strip() for c in cells]
    # ArcGIS KML export often puts title cell first making td count odd
    start = 1 if len(cleaned) % 2 == 1 else 0
    for idx in range(start, len(cleaned) - 1, 2):
        key, val = cleaned[idx], cleaned[idx + 1]
        if key and key not in attrs:
            attrs[key] = val
    return attrs


def _classify_boq_route_style(folder_path: str, attrs: dict, kml_color: str):
    """Returns semantic (scopeType, colorHex, isDashed) for a BOQ route segment."""
    combined = f"{folder_path} {attrs.get('Type', '')} {attrs.get('remarks', '')}".upper()
    if 'NOT PART OF THE PLAN' in combined or 'NOT PART OF PLAN' in combined:
        return 'EXCLUDED', '#94a3b8', True
    if 'INCREMENTAL_OK_USABLE' in combined or 'USABLE' in combined:
        return 'INCREMENTAL_OK_USABLE', '#10b981', False
    if 'INCREMENTAL_REPLACEMENT' in combined or 'REPLACEMENT' in combined:
        return 'INCREMENTAL_REPLACEMENT', '#f59e0b', True
    if 'COMMON_OFC' in combined or 'COMMON PATH' in combined:
        return 'COMMON_OFC', '#ea580c', False
    return 'NEW', kml_color or '#0284c7', False


def _parse_boq_kmz_to_layers(kmz_bytes: bytes, boq_id: str, boq_meta: dict) -> dict:
    """Converts a NetInfra BOQ KMZ archive into HERO map-layer GeoJSON paths, nodes, and summary."""
    with zipfile.ZipFile(io.BytesIO(kmz_bytes)) as zf:
        kml_files = [name for name in zf.namelist() if name.lower().endswith('.kml')]
        if not kml_files:
            raise IlyncAPIException(message="No KML geometry found inside BOQ KMZ.", status_code=502)
        preferred = next((n for n in kml_files if n.lower().endswith('doc.kml')), kml_files[0])
        kml_bytes = zf.read(preferred)

    root = ET.fromstring(kml_bytes)

    styles_color = {}
    for st in root.findall('.//{*}Style'):
        sid = st.attrib.get('id')
        lc = st.findtext('.//{*}LineStyle/{*}color')
        hex_col = _kml_color_to_hex(lc)
        if sid and hex_col:
            styles_color[f"#{sid}"] = hex_col

    style_maps = {}
    for sm in root.findall('.//{*}StyleMap'):
        sm_id = sm.attrib.get('id')
        for pair in sm.findall('.//{*}Pair'):
            if pair.findtext('{*}key') == 'normal':
                target = (pair.findtext('{*}styleUrl') or '').strip()
                if sm_id and target in styles_color:
                    style_maps[f"#{sm_id}"] = styles_color[target]
                break
    styles_color.update(style_maps)

    path_features = []
    node_features = []
    route_idx = 0
    node_idx = 0

    def extract_placemark_geoms(geom_el):
        lines = []
        points = []
        tag = geom_el.tag.split('}')[-1]
        if tag == 'LineString':
            coords = _parse_kml_coordinates(geom_el.findtext('{*}coordinates'))
            if len(coords) >= 2:
                lines.append(coords)
        elif tag == 'Point':
            coords = _parse_kml_coordinates(geom_el.findtext('{*}coordinates'))
            if coords:
                points.append(coords[0])
        elif tag == 'Polygon':
            coords = _parse_kml_coordinates(geom_el.findtext('.//{*}outerBoundaryIs//{*}coordinates'))
            if len(coords) >= 2:
                lines.append(coords)
        elif tag == 'MultiGeometry':
            for child in geom_el:
                sub_l, sub_p = extract_placemark_geoms(child)
                lines.extend(sub_l)
                points.extend(sub_p)
        return lines, points

    def walk(el, folder_parts):
        nonlocal route_idx, node_idx
        tag = el.tag.split('}')[-1]
        if tag in ('Folder', 'Document'):
            nm = (el.findtext('{*}name') or '').strip()
            next_parts = folder_parts + ([nm] if nm else [])
            for child in el:
                walk(child, next_parts)
            return

        if tag != 'Placemark':
            for child in el:
                walk(child, folder_parts)
            return

        folder_path = ' / '.join(folder_parts)
        folder_upper = folder_path.upper()
        pm_name = (el.findtext('{*}name') or '').strip()
        style_url = (el.findtext('{*}styleUrl') or '').strip()
        kml_hex = styles_color.get(style_url, '')

        attrs = _parse_kml_description_attrs(el.findtext('{*}description') or '')
        for sd in el.findall('.//{*}SimpleData'):
            k = sd.attrib.get('name')
            if k and sd.text is not None:
                attrs.setdefault(k, sd.text.strip())
        for d in el.findall('.//{*}Data'):
            k = d.attrib.get('name')
            v = d.findtext('{*}value')
            if k and v is not None:
                attrs.setdefault(k, v.strip())

        lines = []
        points = []
        for child in el:
            sub_l, sub_p = extract_placemark_geoms(child)
            lines.extend(sub_l)
            points.extend(sub_p)

        if lines:
            scope_type, stroke_color, is_dashed = _classify_boq_route_style(folder_path, attrs, kml_hex)
            raw_len_m = attrs.get('seg_length') or attrs.get('SHAPE_Leng') or attrs.get('length_m')
            try:
                len_km = round(float(raw_len_m) / 1000.0, 3) if raw_len_m else None
            except (ValueError, TypeError):
                len_km = None

            route_code = attrs.get('seg_asset') or attrs.get('section_id') or attrs.get('ofc_name') or f"BOQ_ROUTE_{route_idx + 1}"
            route_name = attrs.get('ofc_name') or attrs.get('section_id') or pm_name or route_code
            ring_label = attrs.get('ring_no') or attrs.get('ring_code1') or ''
            if not ring_label:
                m_ring = re.search(r'Ring[-_ ]*([A-Za-z0-9]+)', folder_path, re.IGNORECASE)
                if m_ring:
                    ring_label = m_ring.group(1)

            geometry = (
                {'type': 'LineString', 'coordinates': lines[0]}
                if len(lines) == 1
                else {'type': 'MultiLineString', 'coordinates': lines}
            )
            props = {
                'routeId': route_code,
                'routeCode': route_code,
                'routeName': route_name,
                'lengthKm': len_km,
                'color': stroke_color,
                'stroke': stroke_color,
                'dashed': is_dashed,
                'scopeType': scope_type,
                'ringNo': ring_label,
                'fiberSize': attrs.get('fiber_size') or '',
                'fiberPos': attrs.get('fiber_pos') or '',
                'consMethod': attrs.get('consmethod') or '',
                'startNode': attrs.get('start_node') or attrs.get('st_pt_code') or '',
                'endNode': attrs.get('end_node') or attrs.get('ed_pt_code') or '',
                'layerFolder': folder_path,
                'status': 'EXCLUDED' if scope_type == 'EXCLUDED' else 'PLANNED',
                'source': 'NetInfra BOQ Planner',
            }
            path_features.append({
                'type': 'Feature',
                'id': f"{boq_id}_r_{route_idx}",
                'geometry': geometry,
                'properties': props,
            })
            route_idx += 1

        if points:
            # Skip redundant pure-text ring labels or equipment shifting annotations if empty/non-asset
            if 'RING_NUMBER' in folder_upper and not attrs.get('asset_code') and not attrs.get('loc_name'):
                return

            site_type = (attrs.get('site_type') or '').strip().upper()
            loc_type = (attrs.get('loc_type') or '').strip().upper()
            joint_type = (attrs.get('type') or '').strip().upper()

            if 'GP_LAYER' in folder_upper or 'GRAM_PANCHAYAT' in site_type or 'EXISTING_GP' in folder_upper or 'ABP_GP' in folder_upper or loc_type == 'GP':
                node_type = 'GP'
            elif 'BLOCK_ROUTER' in folder_upper or site_type in ('OLT', 'BSNL_OWNED') or (attrs.get('router_typ') or '').upper() == 'B':
                node_type = 'BLOCK_ROUTER'
            elif 'JOINT_LAYER' in folder_upper or joint_type in ('BJC', 'SJC', 'FJC'):
                node_type = joint_type or 'JOINT'
            else:
                node_type = site_type or loc_type or joint_type or 'NODE'

            node_name = (
                attrs.get('loc_name')
                or attrs.get('gp_name')
                or (pm_name if pm_name and pm_name.upper() not in ('RAJASTHAN', 'ASSAM', 'HARYANA') else '')
                or attrs.get('asset_code')
                or f"{node_type} #{node_idx + 1}"
            )
            node_code = attrs.get('asset_code') or attrs.get('lgd_code') or attrs.get('jc_par_str') or ''

            for pt in points:
                node_features.append({
                    'type': 'Feature',
                    'id': f"{boq_id}_n_{node_idx}",
                    'geometry': {'type': 'Point', 'coordinates': pt},
                    'properties': {
                        'nodeId': node_code or f"{boq_id}_n_{node_idx}",
                        'nodeCode': node_code,
                        'nodeName': node_name,
                        'nodeType': node_type,
                        'topologyType': node_type,
                        'ringCode': attrs.get('ring_code') or '',
                        'jointPos': attrs.get('joint_pos') or '',
                        'layerFolder': folder_path,
                        'source': 'NetInfra BOQ Planner',
                    },
                })
                node_idx += 1

    walk(root, [])

    total_km = round(
        sum(float(f['properties'].get('lengthKm') or 0.0) for f in path_features if f['properties'].get('scopeType') != 'EXCLUDED'),
        2,
    )
    meta_km = float(boq_meta.get('lengthKm') or 0.0)
    eff_len_km = round(meta_km if meta_km > 0 else total_km, 2)
    boq_name = boq_meta.get('planName') or boq_meta.get('boqName') or f"BOQ {boq_id[:8]}"

    return {
        'planId': boq_id,
        'planName': boq_name,
        'boqType': boq_meta.get('boqType') or '',
        'currentRevisionNo': boq_meta.get('currentRevisionNo'),
        'routeCount': len(path_features),
        'nodeCount': len(node_features),
        'lengthKm': eff_len_km,
        'groups': [],
        'paths': {'type': 'FeatureCollection', 'features': path_features},
        'nodes': {'type': 'FeatureCollection', 'features': node_features},
        'routes': [],
        'summary': {
            'planName': boq_name,
            'totalRoutes': len(path_features),
            'totalNodes': len(node_features),
            'totalLengthKm': eff_len_km,
            'source': 'NetInfra BOQ Planner',
        },
    }

class IlyncPlannerService:
    """
    Dedicated integration service for the iLync DT Planner API.
    Reuses the existing authenticated IlyncClient infrastructure.
    """

    def __init__(self, client=None):
        self.client = client or IlyncClient()

    def get_plan_details(self, plan_id: str) -> dict:
        """
        Fetches plan details from iLync DT Planner API:
        GET /geo/api/planner/plans/{planId}
        """
        if not plan_id or not str(plan_id).strip():
            raise ValueError("Plan ID is required and cannot be empty.")

        clean_plan_id = str(plan_id).strip()
        endpoint = f"geo/api/planner/plans/{clean_plan_id}"

        try:
            logger.info("[ILYNC_PLANNER] Fetching plan details for planId: %s", clean_plan_id)
            res = self.client.get(endpoint)
            data = res.get('data') if isinstance(res, dict) and 'data' in res else res
            
            if not isinstance(data, dict):
                data = {}

            # Calculate total route length if nested calculation exists
            calc = data.get('calculation') or {}
            rings = calc.get('rings') or []
            total_ring_length = sum(float(r.get('lengthKm') or 0.0) for r in rings if isinstance(r, dict))

            result = {
                "id": data.get("id") or clean_plan_id,
                "planId": clean_plan_id,
                "planName": data.get("planName") or f"Plan {clean_plan_id[:8]}",
                "circle": data.get("circle") or "",
                "district": data.get("district") or "",
                "blockName": data.get("blockName") or "",
                "lengthKm": round(total_ring_length or float(data.get("lengthKm") or 0.0), 2),
                "calculation": calc,
                "segments": data.get("segments") or [],
                "raw": data
            }

            logger.info("[ILYNC_PLANNER] Successfully retrieved details for plan %s (%s)", clean_plan_id, result["planName"])
            return result

        except IlyncNotFoundException:
            logger.warning("[ILYNC_PLANNER] Plan not found in iLync: %s", clean_plan_id)
            raise IlyncNotFoundException(message=f"Plan '{clean_plan_id}' not found in iLync DT Planner.")
        except IlyncTimeoutException:
            logger.error("[ILYNC_PLANNER] Timeout fetching plan details for planId: %s", clean_plan_id)
            raise IlyncTimeoutException()
        except IlyncAuthException as e:
            logger.error("[ILYNC_PLANNER] Auth error fetching plan details: %s", str(e))
            raise IlyncAuthException(message="iLync authentication failed while loading plan details.")
        except IlyncAPIException as e:
            logger.error("[ILYNC_PLANNER] API error fetching plan details for %s: %s", clean_plan_id, str(e))
            raise e
        except Exception as e:
            logger.error("[ILYNC_PLANNER] Unexpected error fetching plan details for %s: %s", clean_plan_id, str(e))
            raise IlyncAPIException(message=f"Failed to fetch plan details for '{clean_plan_id}'.", status_code=500)

    def get_plan_map_layers(self, plan_id: str, sources=None) -> dict:
        """
        Fetches map layers associated with a plan from iLync DT Planner API:
        GET /geo/api/routes/map-layers?includeSummary=true&planId={planId}&source=DTP_IMPORT&source=PLANNER&source=LAND_BASED_SURVEY
        """
        if not plan_id or not str(plan_id).strip():
            raise ValueError("Plan ID is required and cannot be empty.")

        clean_plan_id = str(plan_id).strip()
        if sources is None:
            sources = ['DTP_IMPORT', 'PLANNER', 'LAND_BASED_SURVEY']

        # Multi-value query parameters
        params = [('includeSummary', 'true'), ('planId', clean_plan_id)]
        for src in sources:
            params.append(('source', src))

        endpoint = "geo/api/routes/map-layers"

        try:
            logger.info("[ILYNC_PLANNER] Fetching map layers for planId: %s with sources %s", clean_plan_id, sources)
            res = self.client.get(endpoint, params=params)
            raw_data = res.get('data') if isinstance(res, dict) and 'data' in res else res
            
            if not isinstance(raw_data, dict):
                raw_data = {}

            groups = raw_data.get('groups') or []
            summary = raw_data.get('summary') or {}

            # Aggregate all paths (LineStrings) and nodes (Points) features from all groups
            all_path_features = []
            all_node_features = []

            for group in groups:
                if not isinstance(group, dict):
                    continue
                paths_fc = group.get('paths') or {}
                nodes_fc = group.get('nodes') or {}

                p_feats = paths_fc.get('features') if isinstance(paths_fc, dict) else []
                n_feats = nodes_fc.get('features') if isinstance(nodes_fc, dict) else []

                if isinstance(p_feats, list):
                    all_path_features.extend(p_feats)
                if isinstance(n_feats, list):
                    all_node_features.extend(n_feats)

            # Derive metrics from summary if available
            summary_sources = summary.get('sources') or []
            summary_routes = summary.get('routes') or []

            route_count = 0
            node_count = 0
            total_length_km = 0.0

            if summary_routes:
                route_count = len(summary_routes)
                total_length_km = sum(float(r.get('lengthKm') or 0.0) for r in summary_routes)
            elif summary_sources:
                route_count = sum(int(s.get('routeCount') or 0) for s in summary_sources)
                node_count = sum(int(s.get('nodeCount') or 0) for s in summary_sources)
                total_length_km = sum(float(s.get('lengthKm') or 0.0) for s in summary_sources)

            if not route_count and all_path_features:
                unique_routes = {f.get('properties', {}).get('routeId') for f in all_path_features if f.get('properties', {}).get('routeId')}
                route_count = len(unique_routes) if unique_routes else len(all_path_features)

            if not node_count and all_node_features:
                node_count = len(all_node_features)

            if not total_length_km and all_path_features:
                total_length_km = sum(float(f.get('properties', {}).get('lengthKm') or 0.0) for f in all_path_features)

            result = {
                "planId": clean_plan_id,
                "routeCount": route_count,
                "nodeCount": node_count if node_count else len(all_node_features),
                "lengthKm": round(total_length_km, 2),
                "groups": groups,
                "paths": {
                    "type": "FeatureCollection",
                    "features": all_path_features
                },
                "nodes": {
                    "type": "FeatureCollection",
                    "features": all_node_features
                },
                "routes": summary_routes,
                "summary": summary,
                "raw": raw_data
            }

            logger.info(
                "[ILYNC_PLANNER] Aggregated map layers for plan %s: %d routes, %d nodes, %s km",
                clean_plan_id, result["routeCount"], result["nodeCount"], result["lengthKm"]
            )
            return result

        except IlyncNotFoundException:
            logger.warning("[ILYNC_PLANNER] Map layers not found in iLync for planId: %s", clean_plan_id)
            raise IlyncNotFoundException(message=f"Map layers for plan '{clean_plan_id}' not found in iLync.")
        except IlyncTimeoutException:
            logger.error("[ILYNC_PLANNER] Timeout fetching map layers for planId: %s", clean_plan_id)
            raise IlyncTimeoutException()
        except IlyncAuthException as e:
            logger.error("[ILYNC_PLANNER] Auth error fetching map layers: %s", str(e))
            raise IlyncAuthException(message="iLync authentication failed while loading map layers.")
        except IlyncAPIException as e:
            logger.error("[ILYNC_PLANNER] API error fetching map layers for %s: %s", clean_plan_id, str(e))
            raise e
        except Exception as e:
            logger.error("[ILYNC_PLANNER] Unexpected error fetching map layers for %s: %s", clean_plan_id, str(e))
            raise IlyncAPIException(message=f"Failed to fetch map layers for plan '{clean_plan_id}'.", status_code=500)

    def get_all_plans(self, district=None, block=None, circle=None, search=None, page=0, size=100) -> dict:
        """
        Discovers all available plans from iLync DT Planner API:
        GET /geo/api/planner/plans
        Supports optional filtering by district, block, circle, search.
        """
        params = {"size": min(int(size or 100), 250)}
        if district and str(district).strip():
            params["district"] = str(district).strip()
        if block and str(block).strip():
            params["block"] = str(block).strip()
        if circle and str(circle).strip():
            params["circle"] = str(circle).strip()
        if search and str(search).strip():
            params["search"] = str(search).strip()
        if page:
            params["page"] = int(page)

        try:
            logger.info("[ILYNC_PLANNER] Discovering plans with params: %s", params)
            res = self.client.get("geo/api/planner/plans", params=params)
            data = res.get('data') if isinstance(res, dict) and 'data' in res else res

            raw_list = []
            if isinstance(data, dict):
                raw_list = data.get('content') or data.get('plans') or data.get('results') or []
            elif isinstance(data, list):
                raw_list = data

            plans = []
            for item in raw_list:
                if not isinstance(item, dict):
                    continue
                p_id = str(item.get('id') or '').strip()
                if not p_id:
                    continue
                p_name = item.get('planName') or item.get('name') or f"Plan {p_id[:8]}"
                p_circle = item.get('circle') or ''
                p_dist = item.get('district') or ''
                p_block = item.get('blockName') or item.get('block') or ''
                calc = item.get('calculation') or {}
                rings = calc.get('rings') or []
                total_len = sum(float(r.get('lengthKm') or 0.0) for r in rings if isinstance(r, dict))

                plans.append({
                    "id": p_id,
                    "planId": p_id,
                    "planName": p_name,
                    "circle": p_circle,
                    "district": p_dist,
                    "blockName": p_block,
                    "lengthKm": round(total_len or float(item.get("lengthKm") or 0.0), 2),
                    "ringCount": len(rings),
                    "raw": item
                })

            logger.info("[ILYNC_PLANNER] Discovered %d available plans", len(plans))
            return {
                "total": len(plans),
                "plans": plans,
                "raw": data
            }
        except IlyncAPIException as e:
            logger.error("[ILYNC_PLANNER] API error discovering plans: %s", str(e))
            raise e
        except Exception as e:
            logger.error("[ILYNC_PLANNER] Unexpected error discovering plans: %s", str(e))
            raise IlyncAPIException(message="Failed to discover plans from iLync DT Planner.", status_code=500)

    # ------------------------------------------------------------------
    # NetInfra BOQ Planner Endpoints (/geo/api/boq/...)
    # ------------------------------------------------------------------

    def get_all_boq_plans(self, district=None, block=None, circle=None, search=None, boq_type=None, page=0, size=100) -> dict:
        """
        Discovers available BOQ plans from NetInfra BOQ Planner API:
        GET /geo/api/boq/plans
        """
        eff_size = min(int(size or 100), 250)
        eff_page = int(page or 0)
        cache_key = f"netinfra_boq_plans_v1_{eff_page}_{eff_size}"
        raw_items = ttl_get(cache_key)

        if raw_items is None:
            try:
                res = self.client.get("geo/api/boq/plans", params={"page": eff_page, "size": eff_size})
                data = res.get('data') if isinstance(res, dict) and 'data' in res else res
                if isinstance(data, dict):
                    raw_items = data.get('content') or data.get('plans') or data.get('results') or []
                elif isinstance(data, list):
                    raw_items = data
                else:
                    raw_items = []
                ttl_set(cache_key, raw_items, ttl_seconds=180)
            except IlyncAPIException:
                raise
            except Exception as exc:
                logger.error("[ILYNC_BOQ_PLANNER] Error discovering BOQ plans: %s", exc)
                raise IlyncAPIException(message="Failed to discover BOQ plans from NetInfra.", status_code=500)

        d_q = str(district or '').strip().lower()
        b_q = str(block or '').strip().lower()
        c_q = str(circle or '').strip().lower()
        s_q = str(search or '').strip().lower()
        t_q = str(boq_type or '').strip().upper()

        plans = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            p_id = str(item.get('id') or '').strip()
            if not p_id:
                continue
            p_name = item.get('boqName') or item.get('planName') or item.get('name') or f"BOQ {p_id[:8]}"
            p_circle = str(item.get('circle') or '')
            p_dist = str(item.get('district') or '')
            p_block = str(item.get('blockName') or item.get('block') or '')
            p_block_id = str(item.get('blockId') or '')
            p_type = str(item.get('boqType') or '')

            if d_q and d_q not in p_dist.lower():
                continue
            if b_q and b_q not in p_block.lower() and b_q not in p_block_id.lower():
                continue
            if c_q and c_q not in p_circle.lower():
                continue
            if t_q and t_q != p_type.upper():
                continue
            if s_q and not any(s_q in v.lower() for v in (p_name, p_id, p_dist, p_block, p_circle, p_block_id, p_type)):
                continue

            total_km = float(item.get('totalRouteKm') or item.get('lengthKm') or 0.0)
            plans.append({
                "id": p_id,
                "planId": p_id,
                "planName": p_name,
                "boqName": p_name,
                "boqType": p_type,
                "status": item.get('status') or '',
                "sourceType": item.get('sourceType') or '',
                "sourceDtpPlanId": item.get('sourceDtpPlanId'),
                "circle": p_circle,
                "district": p_dist,
                "blockId": p_block_id,
                "blockName": p_block,
                "currentRevisionNo": item.get('currentRevisionNo'),
                "latestRevisionNo": item.get('latestRevisionNo'),
                "lengthKm": round(total_km, 2),
                "totalRouteKm": round(total_km, 3),
                "gpCount": int(item.get('gpCount') or 0),
                "ringCount": int(item.get('ringCount') or 0),
                "createdByName": item.get('createdByName') or '',
                "createdAt": item.get('createdAt') or '',
                "revisions": item.get('revisions') or [],
                "plannerMode": "BOQ",
            })

        return {
            "total": len(plans),
            "plans": plans,
        }

    def get_boq_plan_details(self, boq_id: str, revision_no=None) -> dict:
        """
        Fetches BOQ plan details and revision exports from NetInfra:
        GET /geo/api/boq/plans/{boqId} (or revisions/{revisionNo})
        """
        if not boq_id or not str(boq_id).strip():
            raise ValueError("BOQ Plan ID is required and cannot be empty.")

        clean_id = str(boq_id).strip()
        try:
            res = self.client.get(f"geo/api/boq/plans/{clean_id}")
            data = res.get('data') if isinstance(res, dict) and 'data' in res else res
            if not isinstance(data, dict) or not data.get('id'):
                raise IlyncNotFoundException(message=f"BOQ Plan '{clean_id}' not found in NetInfra.")

            revision = data.get('revision') if isinstance(data.get('revision'), dict) else {}
            if revision_no is not None and str(revision.get('revisionNo')) != str(revision_no):
                rev_res = self.client.get(f"geo/api/boq/plans/{clean_id}/revisions/{int(revision_no)}")
                rev_data = rev_res.get('data') if isinstance(rev_res, dict) and 'data' in rev_res else rev_res
                if isinstance(rev_data, dict):
                    revision = rev_data

            total_km = float(revision.get('totalRouteKm') or data.get('totalRouteKm') or 0.0)
            return {
                "id": data.get('id') or clean_id,
                "planId": clean_id,
                "planName": data.get('boqName') or f"BOQ {clean_id[:8]}",
                "boqName": data.get('boqName') or f"BOQ {clean_id[:8]}",
                "boqType": data.get('boqType') or '',
                "status": revision.get('status') or data.get('status') or '',
                "sourceDtpPlanId": data.get('sourceDtpPlanId'),
                "circle": data.get('circle') or '',
                "district": data.get('district') or '',
                "blockId": data.get('blockId') or '',
                "blockName": data.get('blockName') or '',
                "currentRevisionNo": revision.get('revisionNo') or data.get('currentRevisionNo'),
                "lengthKm": round(total_km, 2),
                "totalRouteKm": round(total_km, 3),
                "gpCount": int(revision.get('gpCount') or data.get('gpCount') or 0),
                "ringCount": int(revision.get('ringCount') or data.get('ringCount') or 0),
                "exports": revision.get('exports') or [],
                "files": revision.get('files') or [],
                "revision": revision,
                "plannerMode": "BOQ",
                "raw": data,
            }
        except (IlyncNotFoundException, IlyncTimeoutException, IlyncAuthException):
            raise
        except IlyncAPIException:
            raise
        except Exception as exc:
            logger.error("[ILYNC_BOQ_PLANNER] Error fetching BOQ details for %s: %s", clean_id, exc)
            raise IlyncAPIException(message=f"Failed to fetch BOQ details for '{clean_id}'.", status_code=500)

    def get_boq_plan_map_layers(self, boq_id: str, revision_no=None) -> dict:
        """
        Loads BOQ route & node GeoJSON layers from NetInfra BOQ KMZ export
        (`GET /geo/api/boq/exports/{exportId}/download` -> S3 KMZ -> KML->GeoJSON)
        or falls back to `sourceDtpPlanId` map-layers if no KMZ export exists.
        """
        if not boq_id or not str(boq_id).strip():
            raise ValueError("BOQ Plan ID is required and cannot be empty.")

        clean_id = str(boq_id).strip()
        cache_key = f"netinfra_boq_layers_v1_{clean_id}_{revision_no or 'latest'}"
        cached = ttl_get(cache_key)
        if cached is not None:
            return cached

        details = self.get_boq_plan_details(clean_id, revision_no=revision_no)
        exports = details.get('exports') or []
        kmz_export = next(
            (e for e in exports if str(e.get('format') or '').upper() in ('BOQ_KMZ', 'KMZ')),
            None,
        ) or next(
            (e for e in exports if 'KMZ' in str(e.get('format') or '').upper() or str(e.get('filename') or '').lower().endswith('.kmz')),
            None,
        )

        if kmz_export and kmz_export.get('id'):
            exp_id = kmz_export['id']
            dl_res = self.client.get(f"geo/api/boq/exports/{exp_id}/download")
            dl_data = dl_res.get('data') if isinstance(dl_res, dict) else {}
            s3_url = (dl_data or {}).get('url') if isinstance(dl_data, dict) else None
            if not s3_url:
                raise IlyncAPIException(message=f"NetInfra did not return a download URL for BOQ KMZ '{exp_id}'.", status_code=502)

            try:
                kmz_resp = requests.get(s3_url, timeout=(5.0, 30.0))
                if kmz_resp.status_code >= 400 or not kmz_resp.content:
                    raise IlyncAPIException(message=f"Failed downloading BOQ KMZ from storage (HTTP {kmz_resp.status_code}).", status_code=502)
            except IlyncAPIException:
                raise
            except Exception as exc:
                logger.error("[ILYNC_BOQ_PLANNER] S3 KMZ download failed for %s: %s", clean_id, exc)
                raise IlyncAPIException(message="Failed downloading BOQ KMZ map file from storage.", status_code=502)

            layers = _parse_boq_kmz_to_layers(kmz_resp.content, clean_id, details)
            ttl_set(cache_key, layers, ttl_seconds=600)
            return layers

        source_dtp = details.get('sourceDtpPlanId')
        if source_dtp:
            layers = self.get_plan_map_layers(source_dtp)
            layers['planId'] = clean_id
            layers['planName'] = details.get('planName') or layers.get('summary', {}).get('planName', '')
            ttl_set(cache_key, layers, ttl_seconds=600)
            return layers

        raise IlyncNotFoundException(message=f"No BOQ_KMZ map export found for BOQ Plan '{clean_id}'.")
