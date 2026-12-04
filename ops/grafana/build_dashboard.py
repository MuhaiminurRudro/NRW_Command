"""Builds ops/grafana/provisioning/dashboards/nrw-overview.json (plan 7.5). Edit here, then run:
    python ops/grafana/build_dashboard.py ops/grafana/provisioning/dashboards/nrw-overview.json
Grafana re-reads provisioned dashboards every 30 s."""
import json, sys
DS = {"type": "prometheus", "uid": "prometheus"}
panels = []
pid = [0]

def t(expr, legend="", instant=False):
    return {"datasource": DS, "expr": expr, "legendFormat": legend, "refId": chr(65 + 0), "instant": instant, "range": not instant}

def targets(*ts):
    out = []
    for i, x in enumerate(ts):
        x = dict(x); x["refId"] = chr(65 + i); out.append(x)
    return out

def panel(kind, title, x, y, w, h, tgts, desc="", unit=None, extra=None, mappings=None, thresholds=None, min_=None, max_=None):
    pid[0] += 1
    defaults = {}
    if unit: defaults["unit"] = unit
    if mappings: defaults["mappings"] = mappings
    if thresholds: defaults["thresholds"] = {"mode": "absolute", "steps": thresholds}
    if min_ is not None: defaults["min"] = min_
    if max_ is not None: defaults["max"] = max_
    p = {"id": pid[0], "type": kind, "title": title, "description": desc, "datasource": DS,
         "gridPos": {"x": x, "y": y, "w": w, "h": h}, "targets": targets(*tgts),
         "fieldConfig": {"defaults": defaults, "overrides": []}, "options": {}}
    if extra: p.update(extra)
    panels.append(p)

GREEN, ORANGE, RED, GREY = "green", "orange", "red", "text"
def steps(*pairs): return [{"color": c, "value": v} for v, c in pairs]
def vmap(d): return [{"type": "value", "options": {str(k): {"text": v[0], "color": v[1], "index": i} for i, (k, v) in enumerate(d.items())}}]
stat_opts = {"options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}, "colorMode": "background", "graphMode": "none", "textMode": "value_and_name" , "justifyMode": "center"}}
stat_opts_val = {"options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}, "colorMode": "background", "graphMode": "none", "textMode": "value", "justifyMode": "center"}}
ts_opts = lambda stack=False: {"options": {"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True}, "tooltip": {"mode": "multi", "sort": "desc"}},
                               "fieldConfig": None}

# Row 0: headline stats
panel("stat", "Ranker", 0, 0, 4, 4, [t("max(nrw_ranker_fallback)", instant=True)],
      "Learned ranker or the MCDA fallback (rule F10: every item REVIEW REQUIRED).",
      mappings=vmap({0: ("learned", GREEN), 1: ("FALLBACK", RED)}), thresholds=steps((None, GREEN), (1, RED)), extra=stat_opts_val)
panel("stat", "Database", 4, 0, 4, 4, [t("max(nrw_db_read_only)", instant=True)],
      "1 = the API serves its read-only cache because the database failed (plan 7.6).",
      mappings=vmap({0: ("OK", GREEN), 1: ("READ-ONLY", RED)}), thresholds=steps((None, GREEN), (1, RED)), extra=stat_opts_val)
panel("stat", "Open circuit breakers", 8, 0, 4, 4, [t("sum(nrw_circuit_open)", instant=True)],
      "Roles, ranker or database whose breaker is open (calls skipped until a half-open trial).",
      thresholds=steps((None, GREEN), (1, RED)), extra=stat_opts_val)
panel("stat", "REVIEW REQUIRED items", 12, 0, 4, 4, [t("max(nrw_review_required_items)", instant=True)],
      "Queue items that need a human review before any dispatch.",
      thresholds=steps((None, GREEN), (1, ORANGE), (8, RED)), extra=stat_opts_val)
panel("stat", "Snapshot age", 16, 0, 4, 4, [t("max(nrw_snapshot_age_seconds)", instant=True)],
      "Wall-clock age of the queue snapshot being served.", unit="s",
      thresholds=steps((None, GREEN), (600, ORANGE), (3600, RED)), extra=stat_opts_val)
panel("stat", "Requests / s", 20, 0, 4, 4, [t('sum(rate(http_requests_total{route=~"/api.*"}[1m]))', instant=True)],
      "API request rate (all /api routes).", unit="reqps", thresholds=steps((None, "blue")), extra=stat_opts_val)

# Row 1: traffic
panel("timeseries", "Request rate by route", 0, 4, 12, 8,
      [t('sum by (route) (rate(http_requests_total{route=~"/api.*"}[1m]))', "{{route}}")], unit="reqps")
panel("timeseries", "Latency p50 / p95 (all /api routes)", 12, 4, 12, 8,
      [t('histogram_quantile(0.50, sum by (le) (rate(http_request_duration_seconds_bucket{route=~"/api.*"}[1m])))', "p50"),
       t('histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{route=~"/api.*"}[1m])))', "p95")], unit="s")

# Row 2: errors and ingest
panel("timeseries", "Error rate (5xx share; 503 = read-only refusals)", 0, 12, 12, 8,
      [t('(sum(rate(http_requests_total{status=~"5.."}[1m])) or vector(0)) / clamp_min(sum(rate(http_requests_total[1m])), 1e-9)', "5xx share"),
       t('sum by (status) (rate(http_requests_total{status=~"[45]..", route=~"/api.*"}[1m]))', "{{status}} / s")],
      "Left axis: share of all requests answered 5xx (soft max 5 %). Right axis: 4xx and 5xx answers per second by status.",
      unit="percentunit", extra={"fieldConfig": {"defaults": {"unit": "percentunit", "min": 0, "custom": {"axisSoftMax": 0.05}}, "overrides": [
          {"matcher": {"id": "byRegexp", "options": ".*/ s"}, "properties": [
              {"id": "unit", "value": "reqps"}, {"id": "custom.axisPlacement", "value": "right"},
              {"id": "custom.axisSoftMax", "value": 0.5}, {"id": "custom.drawStyle", "value": "bars"}]}]}})
panel("bargauge", "Ingest rows since API start: accepted vs rejected", 12, 12, 12, 8,
      [t('sum by (kind, result) (nrw_ingest_rows_total)', "{{kind}} {{result}}", instant=True)],
      "Every row is validated; rejected rows are logged with a reason and never reach the models.",
      extra={"options": {"orientation": "horizontal", "displayMode": "basic", "showUnfilled": True, "namePlacement": "left",
                         "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}},
             "fieldConfig": {"defaults": {"color": {"mode": "fixed", "fixedColor": "green"}}, "overrides": [
                 {"matcher": {"id": "byRegexp", "options": ".*rejected"}, "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": "red"}}]}]}})

# Row 3: roles and data age
panel("state-timeline", "Role health (1 up, 0 down) and circuit breakers", 0, 20, 12, 8,
      [t('max by (role) (nrw_role_up)', "{{role}}"), t('max by (name) (nrw_circuit_open)', "breaker {{name}}")],
      "Roles R1-R4 (temporal, hydraulic, reports, impact). A breaker row is red while it is open.",
      mappings=vmap({0: ("down / closed", GREY), 1: ("up / OPEN", GREEN)}),
      extra={"options": {"showValue": "never", "mergeValues": True, "rowHeight": 0.8, "legend": {"showLegend": False}},
             "fieldConfig": {"defaults": {"mappings": [], "color": {"mode": "thresholds"},
                                          "thresholds": {"mode": "absolute", "steps": [{"color": "red", "value": None}, {"color": "green", "value": 1}]}},
                             "overrides": [{"matcher": {"id": "byRegexp", "options": "breaker.*"}, "properties": [
                                 {"id": "thresholds", "value": {"mode": "absolute", "steps": [{"color": "green", "value": None}, {"color": "red", "value": 1}]}}]}]}})
panel("bargauge", "Data age per DMA (simulated clock)", 12, 20, 12, 8,
      [t('max by (dma_id, source) (nrw_dma_data_age_seconds)', "{{dma_id}} {{source}}", instant=True)],
      "Age of the latest metrics row and pressure reading per DMA, measured from AS_OF. R1 expects metrics <= 30 h.",
      unit="s", extra={"options": {"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True,
                                   "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}},
                       "fieldConfig": {"defaults": {"unit": "s", "min": 0, "thresholds": {"mode": "absolute", "steps": [
                           {"color": "green", "value": None}, {"color": "orange", "value": 108000}, {"color": "red", "value": 172800}]}}, "overrides": []}})

# Row 4: queue, cases, fusion
panel("timeseries", "REVIEW REQUIRED items over time", 0, 28, 8, 8, [t("max(nrw_review_required_items)", "review required")])
# A table, not a bar gauge: a bar gauge hides the series name when there is only one transition type.
_tr = t('sum by (from_status, to_status) (nrw_case_transitions_total)', instant=True)
panel("table", "Case transitions since API start", 8, 28, 8, 8, [_tr],
      "Human and system (fusion, work-order sync) case transitions. 'none' = the case was opened.",
      extra={"options": {"showHeader": True, "cellHeight": "sm", "sortBy": [{"displayName": "Count", "desc": True}]},
             "fieldConfig": {"defaults": {"custom": {"align": "left", "width": 130}}, "overrides": []},
             "transformations": [
                 {"id": "reduce", "options": {"reducers": ["lastNotNull"], "labelsToFields": True}},
                 {"id": "organize", "options": {
                     "excludeByName": {"Field": True},
                     "indexByName": {"from_status": 0, "to_status": 1, "Last *": 2},
                     "renameByName": {"from_status": "From", "to_status": "To", "Last *": "Count"}}}]})
panel("timeseries", "Fusion run duration p50 / p95 and runs", 16, 28, 8, 8,
      [t('histogram_quantile(0.50, sum by (le) (rate(nrw_fusion_duration_seconds_bucket[5m])))', "p50"),
       t('histogram_quantile(0.95, sum by (le) (rate(nrw_fusion_duration_seconds_bucket[5m])))', "p95"),
       t('sum by (result) (increase(nrw_fusion_runs_total[5m]))', "runs {{result}} (5m)")], unit="s",
      extra={"fieldConfig": {"defaults": {"unit": "s"}, "overrides": [
          {"matcher": {"id": "byRegexp", "options": "runs.*"}, "properties": [{"id": "unit", "value": "short"}, {"id": "custom.axisPlacement", "value": "right"}, {"id": "custom.drawStyle", "value": "bars"}]}]}})

for p in panels:
    if p["type"] == "timeseries" and not p["options"]:
        p["options"] = {"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True}, "tooltip": {"mode": "multi", "sort": "desc"}}
    if p.get("fieldConfig") is None:
        p["fieldConfig"] = {"defaults": {}, "overrides": []}

dash = {"uid": "nrw-overview", "title": "NRW Command — platform overview", "tags": ["nrw"], "timezone": "browser",
        "schemaVersion": 39, "version": 1, "editable": False, "graphTooltip": 1, "refresh": "5s",
        "time": {"from": "now-30m", "to": "now"}, "timepicker": {"refresh_intervals": ["5s", "10s", "30s", "1m"]},
        "panels": panels, "templating": {"list": []}, "annotations": {"list": []},
        "description": "Plan 7.5: requests, latency, errors, ingest, role health, data age, review required, cases, fusion."}
json.dump(dash, open(sys.argv[1], "w", encoding="utf-8"), indent=2, ensure_ascii=False)
print(len(panels), "panels")
