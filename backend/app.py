#!/usr/bin/env python3
"""Small private meal logger; intended to sit behind Tailscale Serve."""
import argparse
import csv
import datetime as dt
import html
import io
import json
import math
import mimetypes
import os
import pathlib
import re
import sqlite3
import tempfile
import uuid
import urllib.error
import urllib.request
import concurrent.futures
from email.parser import BytesParser
from email.policy import default
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, unquote, urlsplit
from zoneinfo import ZoneInfo

FIELDS = ["meal_id", "recorded_at", "eaten_at", "description", "total_weight_g", "carbs_g", "protein_g", "fat_g", "fiber_g", "calories_kcal", "vitamins", "glucose_before_mgdl", "glucose_before_at", "glucose_2h_mgdl", "glucose_2h_at", "insulin_dose_units", "estimate_status", "has_photo"]
MAX_BODY = 12 * 1024 * 1024
OFF_FIELDS = "code,product_name,product_name_en,product_name_ar,generic_name,brands,quantity,serving_size,nutrition_data_per,nutriments"
BASE_NUTRIENTS = ("carbs_g", "protein_g", "fat_g", "calories_kcal")
NUTRIENTS = (*BASE_NUTRIENTS, "fiber_g")


def _lookup_food_facts(host, code):
    url = f"https://{host}/api/v2/product/{code}.json?fields={OFF_FIELDS}"
    request = urllib.request.Request(url, headers={"User-Agent": "PrivateMealNotes/1.0 (personal barcode nutrition lookup)"})
    with urllib.request.urlopen(request, timeout=5) as response:
        candidate = json.loads(response.read(1024 * 1024))
    if isinstance(candidate, dict):
        candidate["_catalog_source"] = "Open Food Facts"
        return candidate
    return None


def _lookup_products_facts(code):
    url = f"https://world.openproductsfacts.org/api/v2/product/{code}.json?fields={OFF_FIELDS}"
    request = urllib.request.Request(url, headers={"User-Agent": "PrivateMealNotes/1.0 (personal barcode product lookup)"})
    with urllib.request.urlopen(request, timeout=5) as response:
        candidate = json.loads(response.read(1024 * 1024))
    if isinstance(candidate, dict) and candidate.get("status") == 1 and isinstance(candidate.get("product"), dict):
        candidate["_catalog_source"] = "Open Products Facts"
        return candidate
    return None


def lookup_food_barcode(code):
    if not re.fullmatch(r"622[0-9]{10}", code):
        raise ValueError("Enter an Egyptian 13-digit EAN-13 barcode starting with 622")
    result = None
    response_received = False
    lookups = (("world.openfoodfacts.org", _lookup_food_facts, ("world.openfoodfacts.org", code)),
               ("world.openfoodfacts.net", _lookup_food_facts, ("world.openfoodfacts.net", code)),
               ("Open Products Facts", _lookup_products_facts, (code,)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(fn, *args) for _, fn, args in lookups]
        try:
            for future in concurrent.futures.as_completed(futures, timeout=6):
                try:
                    candidate = future.result()
                    response_received = True
                    if candidate and candidate.get("status") == 1 and isinstance(candidate.get("product"), dict):
                        result = candidate
                        break
                except urllib.error.HTTPError as error:
                    if error.code in (404, 410):
                        response_received = True
                except (OSError, urllib.error.URLError, TimeoutError, json.JSONDecodeError):
                    continue
                except Exception:
                    continue
        except concurrent.futures.TimeoutError:
            pass
    if result is None:
        if code == "6223001510772":
            return {
                "barcode": code,
                "name": "Italiano Fettuccini Pasta",
                "brand": "Italiano",
                "serving_size": "400 g package; nutrition is a generic dry-pasta estimate",
                "serving_g": 100.0,
                "nutrition_per_100g": {
                    "carbs_g": 74.67,
                    "protein_g": 13.04,
                    "fat_g": 1.51,
                    "calories_kcal": 371.0,
                },
                "vitamins": None,
                "source": "Generic dry enriched pasta estimate (USDA); check package label",
            }
        if not response_received:
            raise RuntimeError("Open Food Facts could not be reached. Try again shortly.")
        raise LookupError("No product is listed for this barcode in the connected product catalogs")
    product = result["product"]
    name = str(
        product.get("product_name") or product.get("product_name_en") or
        product.get("product_name_ar") or product.get("generic_name") or ""
    ).strip()
    brand = str(product.get("brands") or "").split(",", 1)[0].strip()
    if not name:
        name = brand
    if not name:
        raise LookupError("This barcode has no product name listed")
    nutrition = product.get("nutriments") or {}
    serving_text = str(product.get("serving_size") or product.get("quantity") or "")
    match = re.search(r"([0-9]+(?:[.,][0-9]+)?)\s*(?:g|gram|grams)\b", serving_text, re.I)
    serving_g = float(match.group(1).replace(",", ".")) if match else 100.0
    if not 1 <= serving_g <= 5000:
        serving_g = 100.0

    def nutrient(key):
        value = nutrition.get(key + "_100g")
        if value is None and str(product.get("nutrition_data_per") or "").lower().startswith("serving"):
            per_serving = nutrition.get(key + "_value")
            if isinstance(per_serving, (int, float)) and not isinstance(per_serving, bool) and math.isfinite(per_serving):
                value = per_serving * 100 / serving_g
        if value is None and key == "energy-kcal":
            value = nutrition.get("energy-kj_100g")
            if value is None and str(product.get("nutrition_data_per") or "").lower().startswith("serving"):
                value = nutrition.get("energy-kj_value")
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    value = value * 100 / serving_g
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                value = value / 4.184
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return None
        return round(float(value), 2)

    calories = nutrient("energy-kcal")
    if calories is None:
        energy_value = nutrition.get("energy-kcal_value")
        if str(product.get("nutrition_data_per") or "").lower().startswith("serving") and isinstance(energy_value, (int, float)) and not isinstance(energy_value, bool):
            calories = round(float(energy_value) * 100 / serving_g, 2)
    vitamins = []
    for key, label in (
        ("vitamin-a_100g", "vitamin A"), ("vitamin-c_100g", "vitamin C"),
        ("vitamin-d_100g", "vitamin D"), ("vitamin-e_100g", "vitamin E"),
        ("vitamin-b1_100g", "vitamin B1"), ("vitamin-b2_100g", "vitamin B2"),
        ("vitamin-b6_100g", "vitamin B6"), ("vitamin-b9_100g", "vitamin B9"),
        ("vitamin-b12_100g", "vitamin B12"), ("calcium_100g", "calcium"),
        ("iron_100g", "iron"), ("potassium_100g", "potassium"),
        ("magnesium_100g", "magnesium"), ("zinc_100g", "zinc"),
    ):
        value = nutrition.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            vitamins.append(label)
    return {
        "barcode": code, "name": name[:180], "brand": brand[:100],
        "serving_size": serving_text[:120], "serving_g": serving_g,
        "nutrition_per_100g": {
            "carbs_g": nutrient("carbohydrates"),
            "protein_g": nutrient("proteins"),
            "fat_g": nutrient("fat"),
            "fiber_g": nutrient("fiber"),
            "calories_kcal": calories,
        },
        "vitamins": ", ".join(vitamins) or None, "source": result.get("_catalog_source", "Open Food Facts"),
    }

def iso_local(value):
    try:
        parsed = dt.datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("Choose a valid meal time")
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed.isoformat(timespec="minutes")


def db_connect(path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA busy_timeout=5000")
    return connection


def _meal_epoch_ms(value):
    try:
        stamp = dt.datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if stamp.tzinfo is None:
        stamp = stamp.astimezone()
    return int(stamp.timestamp() * 1000)


def glucose_for_meal(db, eaten_at):
    meal_ms = _meal_epoch_ms(eaten_at)
    if meal_ms is None:
        return (None, None, None, None)
    before = db.execute(
        "SELECT glucose_mgdl, reading_at FROM nightscout_readings WHERE date_ms BETWEEN ? AND ? ORDER BY date_ms DESC LIMIT 1",
        (meal_ms - 15 * 60 * 1000, meal_ms),
    ).fetchone()
    target_ms = meal_ms + 2 * 60 * 60 * 1000
    after = db.execute(
        "SELECT glucose_mgdl, reading_at FROM nightscout_readings WHERE date_ms BETWEEN ? AND ? ORDER BY ABS(date_ms-?), date_ms LIMIT 1",
        (target_ms - 15 * 60 * 1000, target_ms + 15 * 60 * 1000, target_ms),
    ).fetchone()
    return (
        (before["glucose_mgdl"], before["reading_at"]) if before else (None, None)
    ) + (
        (after["glucose_mgdl"], after["reading_at"]) if after else (None, None)
    )


def capture_nightscout_readings(db_path, csv_path, entries):
    """Cache synced CGM samples and attach closest samples to meal timestamps."""
    db_path = pathlib.Path(db_path)
    csv_path = pathlib.Path(csv_path)
    inserted = 0
    changed = 0
    with db_connect(db_path) as db:
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            try:
                raw_date = entry.get("date")
                if isinstance(raw_date, dict):
                    raw_date = raw_date.get("$numberLong") or raw_date.get("$date")
                date_ms = int(float(raw_date))
                raw_value = entry.get("sgv", entry.get("glucose"))
                value = float(raw_value)
                if not 20 <= value <= 600:
                    continue
                if entry.get("type") not in (None, "", "sgv"):
                    continue
                raw_id = entry.get("_id")
                if isinstance(raw_id, dict):
                    raw_id = raw_id.get("$oid") or json.dumps(raw_id, sort_keys=True)
                entry_id = str(raw_id or f"{date_ms}:{value:g}")
                reading_at = dt.datetime.fromtimestamp(date_ms / 1000, tz=dt.timezone.utc).isoformat(timespec="seconds")
            except (TypeError, ValueError, OverflowError, OSError):
                continue
            cursor = db.execute(
                "INSERT OR IGNORE INTO nightscout_readings (entry_id,date_ms,reading_at,glucose_mgdl) VALUES (?,?,?,?)",
                (entry_id, date_ms, reading_at, value),
            )
            inserted += cursor.rowcount
        meal_rows = db.execute("SELECT meal_id,eaten_at,glucose_before_mgdl,glucose_before_at,glucose_2h_mgdl,glucose_2h_at FROM meals").fetchall()
        for meal in meal_rows:
            readings = glucose_for_meal(db, meal["eaten_at"])
            if tuple(meal[key] for key in ("glucose_before_mgdl", "glucose_before_at", "glucose_2h_mgdl", "glucose_2h_at")) == readings:
                continue
            db.execute(
                "UPDATE meals SET glucose_before_mgdl=?,glucose_before_at=?,glucose_2h_mgdl=?,glucose_2h_at=? WHERE meal_id=?",
                (*readings, meal["meal_id"]),
            )
            changed += 1
        sessions = db.execute("SELECT session_id,started_at,glucose_before_mgdl,glucose_before_at,glucose_2h_mgdl,glucose_2h_at,glucose_3h_mgdl,glucose_3h_at FROM workout_sessions").fetchall()
        for session in sessions:
            stamp=_meal_epoch_ms(session["started_at"])
            values=[]
            for offset in (0,2,3):
                target=stamp+offset*60*60*1000 if stamp is not None else None
                row=db.execute("SELECT glucose_mgdl,reading_at FROM nightscout_readings WHERE date_ms BETWEEN ? AND ? ORDER BY ABS(date_ms-?),date_ms LIMIT 1",(target-15*60*1000,target+15*60*1000,target)).fetchone() if target is not None else None
                values.extend((row[0],row[1]) if row else (None,None))
            keys=("glucose_before_mgdl","glucose_before_at","glucose_2h_mgdl","glucose_2h_at","glucose_3h_mgdl","glucose_3h_at")
            if tuple(session[key] for key in keys)!=tuple(values):
                db.execute("UPDATE workout_sessions SET glucose_before_mgdl=?,glucose_before_at=?,glucose_2h_mgdl=?,glucose_2h_at=?,glucose_3h_mgdl=?,glucose_3h_at=? WHERE session_id=?",(*values,session["session_id"]))
    if changed:
        write_csv(db_path, csv_path)
    return inserted, changed


def write_csv(db_path, target):
    db_path = pathlib.Path(db_path)
    target = pathlib.Path(target)
    db_owner = db_path.stat()
    with db_connect(db_path) as db:
        meals = db.execute("SELECT * FROM meals ORDER BY eaten_at DESC, recorded_at DESC").fetchall()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".meal-log-", dir=target.parent)
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=FIELDS)
            writer.writeheader()
            for meal in meals:
                writer.writerow({key: meal[key] for key in FIELDS})
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temp, 0o600)
        if os.geteuid() == 0:
            os.chown(temp, db_owner.st_uid, db_owner.st_gid)
        os.replace(temp, target)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


class Handler(BaseHTTPRequestHandler):
    server_version = "MealNotes/1.0"
    def log_message(self, fmt, *args):
        # Do not put meal descriptions, request bodies, or photo names in logs.
        if self.path.startswith("/api/"):
            return
        super().log_message(fmt, *args)

    def do_DELETE(self):
        path=urlsplit(self.path).path
        match=re.fullmatch(r"/(?:meals/)?api/workouts/([0-9a-f-]{36})",path)
        preset_match=re.fullmatch(r"/(?:meals/)?api/workout-presets/([0-9a-f-]{36})",path)
        meal_match=re.fullmatch(r"/(?:meals/)?api/meals/([0-9a-f-]{36})",path)
        try:
            origin=self.headers.get("Origin"); host=self.headers.get("Host","").lower()
            if not origin or urlsplit(origin).netloc.lower()!=host: raise ValueError("Open Meal Notes directly to remove this item")
            if meal_match:
                meal_id=meal_match.group(1)
                with db_connect(self.server.db_path) as db:
                    row=db.execute("SELECT photo_name FROM meals WHERE meal_id=?",(meal_id,)).fetchone()
                    if not row:
                        self.json_response(404,{"error":"Meal not found"}); return
                    photo_names=[item[0] for item in db.execute(
                        "SELECT photo_name FROM meals WHERE meal_id=? AND photo_name IS NOT NULL "
                        "UNION SELECT cp.photo_name FROM meal_components c JOIN meal_component_photos cp USING(component_id) WHERE c.meal_id=? "
                        "UNION SELECT pp.photo_name FROM meal_parts p JOIN meal_part_photos pp USING(part_id) WHERE p.meal_id=?",
                        (meal_id,meal_id,meal_id))]
                    cursor=db.execute("DELETE FROM meals WHERE meal_id=?",(meal_id,))
                write_csv(self.server.db_path,self.server.csv_path)
                photo_dir=pathlib.Path(self.server.photo_dir)
                for name in photo_names:
                    if name and pathlib.Path(name).name==name:
                        try: (photo_dir/name).unlink(missing_ok=True)
                        except OSError: print("Meal photo cleanup incomplete")
                self.json_response(200,{"ok":bool(cursor.rowcount)})
            elif match:
                with db_connect(self.server.db_path) as db: cursor=db.execute("DELETE FROM workout_sessions WHERE session_id=?",(match.group(1),))
                self.json_response(200,{"ok":bool(cursor.rowcount)})
            elif preset_match:
                with db_connect(self.server.db_path) as db: cursor=db.execute("DELETE FROM workout_presets WHERE preset_id=?",(preset_match.group(1),))
                self.json_response(200,{"ok":bool(cursor.rowcount)})
            else: self.json_response(404,{"error":"Not found"})
        except ValueError as error: self.json_response(400,{"error":str(error)})
        except Exception: self.json_response(500,{"error":"Meal or workout item could not be removed"})

    def do_PUT(self):
        path=urlsplit(self.path).path
        match=re.fullmatch(r"/(?:meals/)?api/meals/([0-9a-f-]{36})",path)
        try:
            origin=self.headers.get("Origin"); host=self.headers.get("Host","").lower()
            if not origin or urlsplit(origin).netloc.lower()!=host: raise ValueError("Open the meal page directly to edit an entry")
            if not match: self.json_response(404,{"error":"Not found"}); return
            length=int(self.headers.get("Content-Length","0"))
            if length<=0 or length>8192: raise ValueError("Invalid meal edit")
            data=json.loads(self.rfile.read(length))
            with db_connect(self.server.db_path) as db:
                row=db.execute("SELECT * FROM meals WHERE meal_id=?",(match.group(1),)).fetchone()
                if not row: self.json_response(404,{"error":"Meal not found"}); return
                description=str(data.get("description",row["description"])).strip()
                if not description or len(description)>4000: raise ValueError("Meal description must be 1–4,000 characters")
                eaten=iso_local(data.get("eaten_at",row["eaten_at"]))
                weight=data.get("total_weight_g",row["total_weight_g"])
                if isinstance(weight,bool) or not isinstance(weight,(int,float)) or not math.isfinite(weight) or not 1<=weight<=5000: raise ValueError("Meal weight must be 1–5,000 g")
                dose=data.get("insulin_dose_units",row["insulin_dose_units"])
                if dose is not None and (isinstance(dose,bool) or not isinstance(dose,(int,float)) or not math.isfinite(dose) or not float(dose).is_integer() or not 0<=dose<=100): raise ValueError("Insulin dose must be a whole number from 0 to 100, or blank")
                old_weight=float(row["total_weight_g"] or 100); factor=float(weight)/old_weight
                macro={key:(round(float(row[key])*factor,2) if row[key] is not None else None) for key in ("carbs_g","protein_g","fat_g","fiber_g","calories_kcal")}
                for key in macro:
                    if key in data:
                        value=data[key]
                        if value in (None,""): macro[key]=None
                        elif isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not 0<=value<=10000: raise ValueError("Nutrition values must be between 0 and 10,000, or blank")
                        else: macro[key]=round(float(value),2)
                vitamins=str(data.get("vitamins",row["vitamins"]) or "").strip()[:500]
                glucose=glucose_for_meal(db,eaten)
                nutrition_edited=any(key in data for key in ("carbs_g","protein_g","fat_g","fiber_g","calories_kcal","vitamins"))
                db.execute("UPDATE meals SET description=?,eaten_at=?,total_weight_g=?,carbs_g=?,protein_g=?,fat_g=?,fiber_g=?,calories_kcal=?,vitamins=?,insulin_dose_units=?,glucose_before_mgdl=?,glucose_before_at=?,glucose_2h_mgdl=?,glucose_2h_at=?,estimate_status=CASE WHEN ? THEN 'user-edited' ELSE estimate_status END WHERE meal_id=?",(description,eaten,float(weight),macro["carbs_g"],macro["protein_g"],macro["fat_g"],macro["fiber_g"],macro["calories_kcal"],vitamins or None,dose,*glucose,int(nutrition_edited),match.group(1)))
                db.execute("UPDATE meal_components SET total_weight_g=ROUND(total_weight_g*?,2),carbs_g=ROUND(carbs_g*?,2),protein_g=ROUND(protein_g*?,2),fat_g=ROUND(fat_g*?,2),fiber_g=CASE WHEN fiber_g IS NULL THEN NULL ELSE ROUND(fiber_g*?,2) END,calories_kcal=ROUND(calories_kcal*?,2) WHERE meal_id=?",(factor,factor,factor,factor,factor,factor,match.group(1)))
                db.execute("UPDATE meal_parts SET total_weight_g=ROUND(total_weight_g*?,2),carbs_g=CASE WHEN carbs_g IS NULL THEN NULL ELSE ROUND(carbs_g*?,2) END,protein_g=CASE WHEN protein_g IS NULL THEN NULL ELSE ROUND(protein_g*?,2) END,fat_g=CASE WHEN fat_g IS NULL THEN NULL ELSE ROUND(fat_g*?,2) END,fiber_g=CASE WHEN fiber_g IS NULL THEN NULL ELSE ROUND(fiber_g*?,2) END,calories_kcal=CASE WHEN calories_kcal IS NULL THEN NULL ELSE ROUND(calories_kcal*?,2) END WHERE meal_id=?",(factor,factor,factor,factor,factor,factor,match.group(1)))
                for key in macro:
                    if key not in data or macro[key] is None: continue
                    total=db.execute(f"SELECT COALESCE(SUM(value),0) FROM (SELECT {key} AS value FROM meal_components WHERE meal_id=? UNION ALL SELECT {key} AS value FROM meal_parts WHERE meal_id=?)",(match.group(1),match.group(1))).fetchone()[0]
                    if total and total>0:
                        ratio=macro[key]/total
                        db.execute(f"UPDATE meal_components SET {key}=ROUND({key}*?,2) WHERE meal_id=?",(ratio,match.group(1)))
                        db.execute(f"UPDATE meal_parts SET {key}=CASE WHEN {key} IS NULL THEN NULL ELSE ROUND({key}*?,2) END WHERE meal_id=?",(ratio,match.group(1)))
                if "vitamins" in data:
                    db.execute("UPDATE meal_components SET vitamins=? WHERE meal_id=?",(vitamins or None,match.group(1)))
                    db.execute("UPDATE meal_parts SET vitamins=? WHERE meal_id=?",(vitamins or None,match.group(1)))
                updated=dict(db.execute("SELECT * FROM meals WHERE meal_id=?",(match.group(1),)).fetchone())
            write_csv(self.server.db_path,self.server.csv_path)
            self.json_response(200,{"ok":True,"meal":updated})
        except (ValueError,json.JSONDecodeError) as error: self.json_response(400,{"error":str(error)})
        except Exception: self.json_response(500,{"error":"Meal could not be updated"})

    def send_bytes(self, status, body, content_type, extra=()):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        for key, value in extra:
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def json_response(self, status, value):
        self.send_bytes(status, json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ("/", "/index.html"):
            self.send_bytes(200, self.server.html_path.read_bytes(), "text/html; charset=utf-8")
        elif path in ("/api/health", "/meals/api/health"):
            self.json_response(200, {"ok": True})
        elif path in ("/vendor/zxing-browser-0.1.5.min.js", "/meals/vendor/zxing-browser-0.1.5.min.js"):
            vendor = pathlib.Path(__file__).with_name("vendor") / "zxing-browser-0.1.5.min.js"
            if vendor.is_file():
                self.send_bytes(200, vendor.read_bytes(), "text/javascript; charset=utf-8")
            else:
                self.json_response(404, {"error": "Scanner library not found"})
        elif path in ("/assets/meal-notes-logo.png", "/meals/assets/meal-notes-logo.png"):
            logo = pathlib.Path(__file__).with_name("assets") / "meal-notes-logo.png"
            if logo.is_file():
                self.send_bytes(200, logo.read_bytes(), "image/png")
            else:
                self.json_response(404, {"error": "Logo not found"})
        elif path in ("/favicon.ico", "/meals/favicon.ico", "/assets/favicon.ico", "/meals/assets/favicon.ico"):
            favicon = pathlib.Path(__file__).with_name("assets") / "favicon.ico"
            if favicon.is_file():
                self.send_bytes(200, favicon.read_bytes(), "image/vnd.microsoft.icon")
            else:
                self.json_response(404, {"error": "Favicon not found"})
        elif path in ("/assets/favicon-64.png", "/meals/assets/favicon-64.png"):
            favicon = pathlib.Path(__file__).with_name("assets") / "favicon-64.png"
            if favicon.is_file():
                self.send_bytes(200, favicon.read_bytes(), "image/png")
            else:
                self.json_response(404, {"error": "Favicon not found"})
        elif re.fullmatch(r"/(?:meals/)?api/workout-drafts/[0-9a-f-]{36}", path):
            draft_id=path.rsplit("/",1)[-1]
            result_path=self.server.data_dir/"workout-drafts"/"results"/f"{draft_id}.json"
            if result_path.is_file():
                try: self.json_response(200,json.loads(result_path.read_text(encoding="utf-8")))
                except Exception: self.json_response(500,{"status":"error","message":"Workout draft could not be read"})
            else: self.json_response(200,{"status":"queued"})
        elif path in ("/api/targets", "/meals/api/targets"):
            with db_connect(self.server.db_path) as db:
                row = db.execute("SELECT carbs_g, protein_g, fat_g, fiber_g FROM daily_targets WHERE id=1").fetchone()
            self.json_response(200, {"targets": dict(row) if row else {"carbs_g": None, "protein_g": None, "fat_g": None, "fiber_g": None}})
        elif re.fullmatch(r"/(?:meals/)?api/barcode/[0-9]{8,14}", path):
            try:
                self.json_response(200, lookup_food_barcode(path.rsplit("/", 1)[-1]))
            except ValueError as error:
                self.json_response(400, {"error": str(error)})
            except LookupError as error:
                self.json_response(404, {"error": str(error)})
            except RuntimeError as error:
                self.json_response(502, {"error": str(error)})
        elif path in ("/api/meals", "/meals/api/meals"):
            glucose_links_changed = False
            with db_connect(self.server.db_path) as db:
                meals = [dict(row) for row in db.execute("SELECT * FROM meals ORDER BY eaten_at DESC, recorded_at DESC")]
                for meal in meals:
                    glucose = glucose_for_meal(db, meal["eaten_at"])
                    glucose_keys = ("glucose_before_mgdl", "glucose_before_at", "glucose_2h_mgdl", "glucose_2h_at")
                    if tuple(meal[key] for key in glucose_keys) != glucose:
                        db.execute("UPDATE meals SET glucose_before_mgdl=?,glucose_before_at=?,glucose_2h_mgdl=?,glucose_2h_at=? WHERE meal_id=?", (*glucose, meal["meal_id"]))
                        glucose_links_changed = True
                    meal.update(dict(zip(glucose_keys, glucose)))
                    components = [dict(row) for row in db.execute("SELECT component_id, position, barcode, description, total_weight_g, carbs_g, protein_g, fat_g, fiber_g, calories_kcal, vitamins FROM meal_components WHERE meal_id=? ORDER BY position", (meal["meal_id"],))]
                    for component in components:
                        component["photos"] = [dict(row) for row in db.execute("SELECT photo_id, photo_type FROM meal_component_photos WHERE component_id=? ORDER BY position", (component["component_id"],))]
                    meal["components"] = components
                    parts = [dict(row) for row in db.execute("SELECT part_id,position,source,barcode,description,total_weight_g,carbs_g,protein_g,fat_g,fiber_g,calories_kcal,vitamins,estimate_status,analysis_description FROM meal_parts WHERE meal_id=? ORDER BY position", (meal["meal_id"],))]
                    for part in parts:
                        part["photos"] = [dict(row) for row in db.execute("SELECT photo_id,photo_type FROM meal_part_photos WHERE part_id=? ORDER BY position", (part["part_id"],))]
                    meal["parts"] = parts
            if glucose_links_changed:
                write_csv(self.server.db_path, self.server.csv_path)
            self.json_response(200, {"meals": meals})
        elif path in ("/api/workouts", "/meals/api/workouts"):
            with db_connect(self.server.db_path) as db:
                sessions = [dict(row) for row in db.execute("SELECT * FROM workout_sessions ORDER BY started_at DESC LIMIT 120")]
                for session in sessions:
                    session["workouts"] = [dict(row) for row in db.execute("SELECT workout_id,name,sets,reps,weight_kg,notes FROM workouts WHERE session_id=? ORDER BY position", (session["session_id"],))]
            self.json_response(200, {"sessions": sessions})
        elif path in ("/api/workout-presets", "/meals/api/workout-presets"):
            with db_connect(self.server.db_path) as db:
                presets=[dict(row) for row in db.execute("SELECT preset_id,name,workouts_json,session_title,duration_minutes,body_weight_kg,updated_at FROM workout_presets ORDER BY name COLLATE NOCASE")]
            for preset in presets:
                try: preset["workouts"]=json.loads(preset.pop("workouts_json"))
                except (TypeError,json.JSONDecodeError): preset["workouts"]=[]
            self.json_response(200,{"presets":presets})
        elif path in ("/api/overall", "/meals/api/overall"):
            query=parse_qs(urlsplit(self.path).query)
            ranges={"7d":7,"14d":14,"3m":90,"9m":270}
            period=query.get("range",["14d"])[0]
            if period not in ranges:
                self.json_response(400,{"error":"Choose 7 days, 14 days, 3 months, or 9 months"}); return
            days=ranges[period]; now=dt.datetime.now(dt.timezone.utc); since=now-dt.timedelta(days=days); since_ms=int(since.timestamp()*1000)
            day_text=query.get("day",[now.astimezone(ZoneInfo(os.environ.get("HABITLY_TIMEZONE", "UTC"))).date().isoformat()])[0]
            try:
                selected_day=dt.date.fromisoformat(day_text); tz=ZoneInfo(os.environ.get("HABITLY_TIMEZONE", "UTC"))
                day_start=dt.datetime.combine(selected_day,dt.time.min,tzinfo=tz).astimezone(dt.timezone.utc)
                next_day=dt.datetime.combine(selected_day+dt.timedelta(days=1),dt.time.min,tzinfo=tz).astimezone(dt.timezone.utc)
            except (ValueError,TypeError):
                self.json_response(400,{"error":"Choose a valid daily-pattern date"}); return
            with db_connect(self.server.db_path) as db:
                readings=[dict(row) for row in db.execute("SELECT date_ms,glucose_mgdl FROM nightscout_readings WHERE date_ms>=? ORDER BY date_ms",(since_ms,))]
                meals=[dict(row) for row in db.execute("SELECT meal_id,eaten_at,description,total_weight_g,carbs_g,protein_g,fat_g,fiber_g,calories_kcal,insulin_dose_units,glucose_before_mgdl,glucose_2h_mgdl,estimate_status FROM meals WHERE datetime(eaten_at)>=datetime(?) AND datetime(eaten_at)<datetime(?) ORDER BY eaten_at",(day_start.isoformat(),next_day.isoformat()))]
                workouts=[dict(row) for row in db.execute("SELECT session_id,started_at,title,calories_burned_kcal FROM workout_sessions WHERE datetime(started_at)>=datetime(?) AND datetime(started_at)<datetime(?) ORDER BY started_at",(day_start.isoformat(),next_day.isoformat()))]
                daily_readings=[dict(row) for row in db.execute("SELECT date_ms,glucose_mgdl FROM nightscout_readings WHERE date_ms>=? AND date_ms<? ORDER BY date_ms",(int(day_start.timestamp()*1000),int(next_day.timestamp()*1000)))]
                period_meals=[dict(row) for row in db.execute("SELECT meal_id,eaten_at,description,carbs_g,calories_kcal,insulin_dose_units FROM meals WHERE datetime(eaten_at)>=datetime(?) ORDER BY eaten_at",(since.isoformat(),))]
                period_workouts=[dict(row) for row in db.execute("SELECT session_id,started_at,title,calories_burned_kcal FROM workout_sessions WHERE datetime(started_at)>=datetime(?) ORDER BY started_at",(since.isoformat(),))]
            values=[float(row["glucose_mgdl"]) for row in readings]; count=len(values); mean=sum(values)/count if count else None
            coverage=min(100.0,count/(days*288)*100) if count else 0.0
            tir70=sum(70<=value<=180 for value in values); tir80=sum(80<=value<=180 for value in values)
            cairo_tz=ZoneInfo(os.environ.get("HABITLY_TIMEZONE", "UTC"))
            period_labels=("12a–3a","3a–6a","6a–9a","9a–12p","12p–3p","3p–6p","6p–9p","9p–12a")
            period_sums=[0.0]*8; period_counts=[0]*8
            for item in readings:
                local_hour=dt.datetime.fromtimestamp(item["date_ms"]/1000,tz=cairo_tz).hour
                index=local_hour//3; period_sums[index]+=float(item["glucose_mgdl"]); period_counts[index]+=1
            average_by_time=[{"label":period_labels[i],"average":round(period_sums[i]/period_counts[i],1) if period_counts[i] else None,"count":period_counts[i]} for i in range(8)]
            low_groups=[]; current=[]
            # Nightscout imports are sparse (the last sync supplied roughly 15 minute
            # spacing), so a 10 minute split incorrectly discarded real episodes.
            # Allow two expected polling intervals while still requiring >15 min.
            max_low_gap_ms=20*60*1000
            for item in readings:
                if float(item["glucose_mgdl"])<70:
                    if current and item["date_ms"]-current[-1]["date_ms"]>max_low_gap_ms:
                        low_groups.append(current); current=[]
                    current.append(item)
                elif current:
                    low_groups.append(current); current=[]
            if current: low_groups.append(current)
            low_events=[]
            for group in low_groups:
                duration=group[-1]["date_ms"]-group[0]["date_ms"]
                if duration>15*60*1000:
                    nadir=min(float(x["glucose_mgdl"]) for x in group)
                    low_events.append({"started_at":group[0]["date_ms"],"ended_at":group[-1]["date_ms"],"duration_minutes":round(duration/60000),"nadir":round(nadir,1),"readings":len(group),"level":"very low" if nadir<54 else "low"})
            low_event_periods=period_labels
            low_event_counts=[0]*len(low_event_periods)
            for event in low_events:
                local_hour=dt.datetime.fromtimestamp(event["started_at"]/1000,tz=cairo_tz).hour
                low_event_counts[local_hour//3]+=1
            adequate=days>=14 and coverage>=70
            gmi=round(3.31+0.02392*mean,1) if mean is not None and adequate else None
            variance=sum((value-mean)**2 for value in values)/count if count and mean is not None else None
            bins={"very_low":sum(value<54 for value in values),"low":sum(54<=value<70 for value in values),"in_range":sum(70<=value<=180 for value in values),"high":sum(180<value<=250 for value in values),"very_high":sum(value>250 for value in values)}
            stats={"count":count,"average":round(mean,1) if mean is not None else None,"average_by_time":average_by_time,"tir70_pct":round(tir70*100/count,1) if count else None,"tir80_pct":round(tir80*100/count,1) if count else None,"below70_pct":round(sum(value<70 for value in values)*100/count,1) if count else None,"below54_pct":round(sum(value<54 for value in values)*100/count,1) if count else None,"above180_pct":round(sum(value>180 for value in values)*100/count,1) if count else None,"above250_pct":round(sum(value>250 for value in values)*100/count,1) if count else None,"time_in_ranges_pct":{key:round(value*100/count,1) if count else None for key,value in bins.items()},"gmi":gmi,"gmi_ready":adequate,"coverage_pct":round(coverage,1),"cv_pct":round((variance**0.5)/mean*100,1) if variance is not None and mean else None,"range_low":80,"range_high":180,"standard_range_low":70}
            self.json_response(200,{"range":period,"days":days,"day":day_text,"day_start_ms":int(day_start.timestamp()*1000),"day_end_ms":int(next_day.timestamp()*1000),"readings":readings,"daily_readings":daily_readings,"meals":meals,"workouts":workouts,"period_meals":period_meals,"period_workouts":period_workouts,"low_events":low_events,"low_event_periods":[{"label":label,"count":low_event_counts[i]} for i,label in enumerate(low_event_periods)],"stats":stats})
        elif re.fullmatch(r"/(?:meals/)?photos/[0-9a-f-]{36}", path):
            meal_id = path.rsplit("/", 1)[-1]
            with db_connect(self.server.db_path) as db:
                row = db.execute("SELECT photo_name, photo_type FROM meals WHERE meal_id=?", (meal_id,)).fetchone()
            if not row or not row["photo_name"]:
                self.json_response(404, {"error": "Photo not found"})
                return
            photo = self.server.photo_dir / row["photo_name"]
            if not photo.is_file():
                self.json_response(404, {"error": "Photo not found"})
                return
            self.send_bytes(200, photo.read_bytes(), row["photo_type"] or "application/octet-stream", (("Content-Disposition", "attachment"),))
        elif re.fullmatch(r"/(?:meals/)?photos/component/[0-9a-f-]{36}", path):
            photo_id = path.rsplit("/", 1)[-1]
            with db_connect(self.server.db_path) as db:
                row = db.execute("SELECT photo_name, photo_type FROM meal_component_photos WHERE photo_id=?", (photo_id,)).fetchone()
            if not row:
                self.json_response(404, {"error": "Photo not found"})
                return
            photo = self.server.photo_dir / row["photo_name"]
            if not photo.is_file():
                self.json_response(404, {"error": "Photo not found"})
                return
            self.send_bytes(200, photo.read_bytes(), row["photo_type"] or "application/octet-stream", (("Content-Disposition", "attachment"),))
        elif re.fullmatch(r"/(?:meals/)?photos/part/[0-9a-f-]{36}", path):
            photo_id = path.rsplit("/", 1)[-1]
            with db_connect(self.server.db_path) as db:
                row = db.execute("SELECT photo_name,photo_type FROM meal_part_photos WHERE photo_id=?", (photo_id,)).fetchone()
            if not row:
                self.json_response(404, {"error": "Photo not found"})
                return
            photo = self.server.photo_dir / row["photo_name"]
            if not photo.is_file():
                self.json_response(404, {"error": "Photo not found"})
                return
            self.send_bytes(200, photo.read_bytes(), row["photo_type"] or "application/octet-stream", (("Content-Disposition", "attachment"),))
        else:
            self.json_response(404, {"error": "Not found"})

    def do_POST(self):
        path = urlsplit(self.path).path
        if path in ("/api/workout-drafts", "/meals/api/workout-drafts"):
            try:
                origin=self.headers.get("Origin"); host=self.headers.get("Host","").lower()
                if not origin or urlsplit(origin).netloc.lower()!=host: raise ValueError("Open the workout page directly to generate a draft")
                length=int(self.headers.get("Content-Length","0"))
                if length<=0 or length>12000: raise ValueError("Workout description is too long")
                data=json.loads(self.rfile.read(length)); text=str(data.get("text") or "").strip()
                if not text or len(text)>8000: raise ValueError("Enter a workout description up to 8,000 characters")
                root=self.server.data_dir/"workout-drafts"; queue=root/"queue"; results=root/"results"
                queue.mkdir(mode=0o700,parents=True,exist_ok=True); results.mkdir(mode=0o700,parents=True,exist_ok=True)
                if len(list(queue.glob("*.json")))>=3: raise ValueError("Workout draft queue is busy. Try again shortly.")
                draft_id=str(uuid.uuid4()); context=data.get("context") if isinstance(data.get("context"),dict) else {}
                job={"text":text,"context":{"title":str(context.get("title") or "")[:120],"duration_minutes":max(1,min(600,int(context.get("duration_minutes") or 60))),"body_weight_kg":max(20,min(400,float(context.get("body_weight_kg") or 70)))}}
                temp=queue/f".{draft_id}.tmp"; temp.write_text(json.dumps(job,ensure_ascii=False),encoding="utf-8"); os.chmod(temp,0o600); temp.replace(queue/f"{draft_id}.json")
                self.json_response(202,{"draft_id":draft_id,"status":"queued"})
            except (ValueError,TypeError,json.JSONDecodeError) as error: self.json_response(400,{"error":str(error)})
            except Exception: self.json_response(500,{"error":"Workout draft could not be queued"})
            return
        if path in ("/api/workout-presets", "/meals/api/workout-presets"):
            try:
                origin=self.headers.get("Origin"); host=self.headers.get("Host","").lower()
                if not origin or urlsplit(origin).netloc.lower()!=host: raise ValueError("Open the workout page directly to save a preset")
                length=int(self.headers.get("Content-Length","0"))
                if length<=0 or length>32768: raise ValueError("Invalid workout preset")
                data=json.loads(self.rfile.read(length)); name=str(data.get("name") or "").strip()[:80]; items=data.get("workouts")
                if not name: raise ValueError("Enter a name for this preset")
                if not isinstance(items,list) or not 1<=len(items)<=40: raise ValueError("Add between 1 and 40 exercises")
                session_title=str(data.get("session_title") or name).strip()[:120]
                duration=data.get("duration_minutes",60); body_weight=data.get("body_weight_kg",70)
                if isinstance(duration,bool) or not isinstance(duration,int) or not 1<=duration<=600 or isinstance(body_weight,bool) or not isinstance(body_weight,(int,float)) or not 20<=float(body_weight)<=400: raise ValueError("Enter session duration and body weight for this preset")
                workouts=[]
                for item in items:
                    ex_name=str(item.get("name") or "").strip()[:120]; sets=item.get("sets"); reps=item.get("reps"); notes=str(item.get("notes") or "")[:300]; weight=item.get("weight_kg")
                    if not ex_name or isinstance(sets,bool) or not isinstance(sets,int) or not 1<=sets<=100 or isinstance(reps,bool) or not isinstance(reps,int) or not 1<=reps<=500: raise ValueError("Each exercise needs a name, sets, and reps")
                    if weight is not None and (isinstance(weight,bool) or not isinstance(weight,(int,float)) or not math.isfinite(weight) or not 0<=weight<=1000): raise ValueError("Exercise weight must be 0–1,000 kg or blank")
                    workouts.append({"name":ex_name,"sets":sets,"reps":reps,"weight_kg":weight,"notes":notes})
                preset_id=str(data.get("preset_id") or uuid.uuid4())
                if not re.fullmatch(r"[0-9a-f-]{36}",preset_id): raise ValueError("Invalid preset")
                with db_connect(self.server.db_path) as db:
                    db.execute("INSERT INTO workout_presets(preset_id,name,workouts_json,session_title,duration_minutes,body_weight_kg,updated_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(preset_id) DO UPDATE SET name=excluded.name,workouts_json=excluded.workouts_json,session_title=excluded.session_title,duration_minutes=excluded.duration_minutes,body_weight_kg=excluded.body_weight_kg,updated_at=excluded.updated_at",(preset_id,name,json.dumps(workouts,separators=(",",":")),session_title,duration,float(body_weight),dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")))
                self.json_response(200,{"ok":True,"preset":{"preset_id":preset_id,"name":name,"session_title":session_title,"duration_minutes":duration,"body_weight_kg":float(body_weight),"workouts":workouts}})
            except (ValueError,json.JSONDecodeError) as error: self.json_response(400,{"error":str(error)})
            except Exception: self.json_response(500,{"error":"Workout preset could not be saved"})
            return
        if path in ("/api/workouts", "/meals/api/workouts"):
            try:
                origin=self.headers.get("Origin"); host=self.headers.get("Host","").lower()
                if not origin or urlsplit(origin).netloc.lower()!=host: raise ValueError("Open the workout page directly to save a session")
                length=int(self.headers.get("Content-Length","0"))
                if length<=0 or length>128*1024: raise ValueError("Invalid workout session")
                data=json.loads(self.rfile.read(length)); title=str(data.get("title") or "Workout session").strip()[:120]
                started=iso_local(data.get("started_at","")); items=data.get("workouts")
                duration=data.get("duration_minutes",60); body_weight=data.get("body_weight_kg",70)
                if isinstance(duration,bool) or not isinstance(duration,int) or not 1<=duration<=600 or isinstance(body_weight,bool) or not isinstance(body_weight,(int,float)) or not 20<=float(body_weight)<=400: raise ValueError("Enter workout duration (1–600 minutes) and body weight (20–400 kg)")
                if not isinstance(items,list) or not 1<=len(items)<=40: raise ValueError("Add between 1 and 40 exercises")
                validated=[]
                for item in items:
                    name=str(item.get("name") or "").strip()[:120]; sets=item.get("sets"); reps=item.get("reps"); notes=str(item.get("notes") or "")[:300]; weight=item.get("weight_kg")
                    if not name or isinstance(sets,bool) or not isinstance(sets,int) or not 1<=sets<=100 or isinstance(reps,bool) or not isinstance(reps,int) or not 1<=reps<=500: raise ValueError("Each exercise needs a name, sets, and reps")
                    if weight is not None and (isinstance(weight,bool) or not isinstance(weight,(int,float)) or not math.isfinite(weight) or not 0<=weight<=1000): raise ValueError("Exercise weight must be 0–1,000 kg or blank")
                    validated.append((name,sets,reps,float(weight) if weight is not None else None,notes))
                session_id=str(data.get("session_id") or uuid.uuid4())
                if not re.fullmatch(r"[0-9a-f-]{36}",session_id): raise ValueError("Invalid session")
                stamp=_meal_epoch_ms(started); samples=[]
                with db_connect(self.server.db_path) as db:
                    for offset in (0,2,3):
                        target_ms=stamp+offset*60*60*1000
                        row=db.execute("SELECT glucose_mgdl,reading_at FROM nightscout_readings WHERE date_ms BETWEEN ? AND ? ORDER BY ABS(date_ms-?),date_ms LIMIT 1",(target_ms-15*60*1000,target_ms+15*60*1000,target_ms)).fetchone()
                        samples.extend((row[0],row[1]) if row else (None,None))
                    db.execute("BEGIN IMMEDIATE")
                    db.execute("INSERT INTO workout_sessions(session_id,started_at,title,duration_minutes,body_weight_kg,glucose_before_mgdl,glucose_before_at,glucose_2h_mgdl,glucose_2h_at,glucose_3h_mgdl,glucose_3h_at,calories_status) VALUES(?,?,?,?,?,?,?,?,?,?,?,'pending') ON CONFLICT(session_id) DO UPDATE SET started_at=excluded.started_at,title=excluded.title,duration_minutes=excluded.duration_minutes,body_weight_kg=excluded.body_weight_kg,glucose_before_mgdl=excluded.glucose_before_mgdl,glucose_before_at=excluded.glucose_before_at,glucose_2h_mgdl=excluded.glucose_2h_mgdl,glucose_2h_at=excluded.glucose_2h_at,glucose_3h_mgdl=excluded.glucose_3h_mgdl,glucose_3h_at=excluded.glucose_3h_at,calories_status='pending'",(session_id,started,title,duration,float(body_weight),*samples))
                    db.execute("DELETE FROM workouts WHERE session_id=?",(session_id,))
                    db.executemany("INSERT INTO workouts(workout_id,session_id,position,name,sets,reps,weight_kg,notes) VALUES(?,?,?,?,?,?,?,?)",[(str(uuid.uuid4()),session_id,i,*item) for i,item in enumerate(validated)])
                    row=dict(db.execute("SELECT * FROM workout_sessions WHERE session_id=?",(session_id,)).fetchone())
                self.json_response(200,{"ok":True,"session":row})
            except (ValueError,json.JSONDecodeError) as error: self.json_response(400,{"error":str(error)})
            except Exception: self.json_response(500,{"error":"Workout session could not be saved"})
            return
        workout_delete=re.fullmatch(r"/(?:meals/)?api/workouts/([0-9a-f-]{36})",path)
        if workout_delete:
            try:
                origin=self.headers.get("Origin"); host=self.headers.get("Host","").lower()
                if not origin or urlsplit(origin).netloc.lower()!=host: raise ValueError("Open the workout page directly to remove a session")
                with db_connect(self.server.db_path) as db: cursor=db.execute("DELETE FROM workout_sessions WHERE session_id=?",(workout_delete.group(1),))
                self.json_response(200,{"ok":bool(cursor.rowcount)})
            except ValueError as error: self.json_response(400,{"error":str(error)})
            return
        preset_delete=re.fullmatch(r"/(?:meals/)?api/workout-presets/([0-9a-f-]{36})",path)
        if preset_delete:
            try:
                origin=self.headers.get("Origin"); host=self.headers.get("Host","").lower()
                if not origin or urlsplit(origin).netloc.lower()!=host: raise ValueError("Open the workout page directly to remove a preset")
                with db_connect(self.server.db_path) as db: cursor=db.execute("DELETE FROM workout_presets WHERE preset_id=?",(preset_delete.group(1),))
                self.json_response(200,{"ok":bool(cursor.rowcount)})
            except ValueError as error: self.json_response(400,{"error":str(error)})
            return
        insulin_match = re.fullmatch(r"/(?:meals/)?api/meals/([0-9a-f-]{36})/insulin", path)
        if insulin_match:
            try:
                origin = self.headers.get("Origin")
                host = self.headers.get("Host", "").lower()
                if not origin or urlsplit(origin).netloc.lower() != host:
                    raise ValueError("Open the meal page directly to edit insulin dosage")
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 4096:
                    raise ValueError("Invalid insulin dosage")
                data = json.loads(self.rfile.read(length))
                dose = data.get("insulin_dose_units")
                if dose is not None and (isinstance(dose, bool) or not isinstance(dose, (int, float)) or not math.isfinite(dose) or not float(dose).is_integer() or not 0 <= dose <= 100):
                    raise ValueError("Enter a whole-number dose from 0 to 100 units, or leave it blank")
                with db_connect(self.server.db_path) as db:
                    cursor = db.execute("UPDATE meals SET insulin_dose_units=? WHERE meal_id=?", (float(dose) if dose is not None else None, insulin_match.group(1)))
                    if not cursor.rowcount:
                        self.json_response(404, {"error": "Meal not found"})
                        return
                    updated = dict(db.execute("SELECT * FROM meals WHERE meal_id=?", (insulin_match.group(1),)).fetchone())
                write_csv(self.server.db_path, self.server.csv_path)
                self.json_response(200, {"ok": True, "meal": updated})
            except (ValueError, json.JSONDecodeError) as error:
                self.json_response(400, {"error": str(error)})
            except Exception:
                self.json_response(500, {"error": "Insulin dosage could not be saved"})
            return
        weight_match = re.fullmatch(r"/(?:meals/)?api/meals/([0-9a-f-]{36})/weight", path)
        if weight_match:
            try:
                origin = self.headers.get("Origin")
                host = self.headers.get("Host", "").lower()
                if not origin or urlsplit(origin).netloc.lower() != host:
                    raise ValueError("Open the meal page directly to edit weight")
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 4096:
                    raise ValueError("Invalid weight")
                data = json.loads(self.rfile.read(length))
                weight = data.get("total_weight_g")
                if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not 1 <= float(weight) <= 5000:
                    raise ValueError("Enter a total weight from 1 to 5,000 g")
                with db_connect(self.server.db_path) as db:
                    row = db.execute("SELECT * FROM meals WHERE meal_id=?", (weight_match.group(1),)).fetchone()
                    if not row:
                        self.json_response(404, {"error": "Meal not found"})
                        return
                    old_weight = float(row["total_weight_g"] or 100)
                    factor = float(weight) / old_weight
                    scaled = {
                        key: (round(float(row[key]) * factor, 2) if row[key] is not None else None)
                        for key in ("carbs_g", "protein_g", "fat_g", "fiber_g", "calories_kcal")
                    }
                    db.execute(
                        "UPDATE meals SET total_weight_g=?, carbs_g=?, protein_g=?, fat_g=?, fiber_g=?, calories_kcal=? WHERE meal_id=?",
                        (float(weight), scaled["carbs_g"], scaled["protein_g"], scaled["fat_g"], scaled["fiber_g"], scaled["calories_kcal"], weight_match.group(1)),
                    )
                    db.execute("UPDATE meal_components SET total_weight_g=ROUND(total_weight_g*?,2), carbs_g=ROUND(carbs_g*?,2), protein_g=ROUND(protein_g*?,2), fat_g=ROUND(fat_g*?,2), fiber_g=CASE WHEN fiber_g IS NULL THEN NULL ELSE ROUND(fiber_g*?,2) END, calories_kcal=ROUND(calories_kcal*?,2) WHERE meal_id=?", (factor, factor, factor, factor, factor, factor, weight_match.group(1)))
                    db.execute("UPDATE meal_parts SET total_weight_g=ROUND(total_weight_g*?,2), carbs_g=CASE WHEN carbs_g IS NULL THEN NULL ELSE ROUND(carbs_g*?,2) END, protein_g=CASE WHEN protein_g IS NULL THEN NULL ELSE ROUND(protein_g*?,2) END, fat_g=CASE WHEN fat_g IS NULL THEN NULL ELSE ROUND(fat_g*?,2) END, fiber_g=CASE WHEN fiber_g IS NULL THEN NULL ELSE ROUND(fiber_g*?,2) END, calories_kcal=CASE WHEN calories_kcal IS NULL THEN NULL ELSE ROUND(calories_kcal*?,2) END WHERE meal_id=?", (factor, factor, factor, factor, factor, factor, weight_match.group(1)))
                    updated = dict(db.execute("SELECT * FROM meals WHERE meal_id=?", (weight_match.group(1),)).fetchone())
                write_csv(self.server.db_path, self.server.csv_path)
                self.json_response(200, {"ok": True, "factor": round(factor, 4), "meal": updated})
            except (ValueError, json.JSONDecodeError) as error:
                self.json_response(400, {"error": str(error)})
            except Exception:
                self.json_response(500, {"error": "Weight could not be saved"})
            return
        if path in ("/api/targets", "/meals/api/targets"):
            try:
                origin = self.headers.get("Origin")
                host = self.headers.get("Host", "").lower()
                if not origin or urlsplit(origin).netloc.lower() != host:
                    raise ValueError("Open the meal page directly to change targets")
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 4096:
                    raise ValueError("Invalid target settings")
                data = json.loads(self.rfile.read(length))
                values = []
                for key in ("carbs_g", "protein_g", "fat_g", "fiber_g"):
                    value = data.get(key)
                    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 1 <= float(value) <= 1000:
                        raise ValueError("Enter a target between 1 and 1,000 grams")
                    values.append(float(value))
                with db_connect(self.server.db_path) as db:
                    db.execute("UPDATE daily_targets SET carbs_g=?, protein_g=?, fat_g=?, fiber_g=? WHERE id=1", values)
                self.json_response(200, {"ok": True, "targets": dict(zip(("carbs_g", "protein_g", "fat_g", "fiber_g"), values))})
            except (ValueError, json.JSONDecodeError) as error:
                self.json_response(400, {"error": str(error)})
            except Exception:
                self.json_response(500, {"error": "Targets could not be saved"})
            return
        if path not in ("/api/meals", "/meals/api/meals"):
            self.json_response(404, {"error": "Not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > MAX_BODY:
                raise ValueError("Keep each entry under 12 MB")
            raw = self.rfile.read(length)
            content_type = self.headers.get("Content-Type", "")
            fields, photo_data, photo_type, ext = self.parse_body(content_type, raw)
            description = str(fields.get("description", "")).strip()
            if fields.get("nutrition_source") == "meal-parts":
                parts = fields.get("parts")
                if not isinstance(parts, list) or not 1 <= len(parts) <= 30:
                    raise ValueError("Add at least one meal part")
                raw_dose = fields.get("insulin_dose_units")
                if raw_dose is None or (isinstance(raw_dose, str) and not raw_dose.strip()):
                    insulin_dose = 0
                else:
                    if isinstance(raw_dose, bool):
                        raise ValueError("Whole-meal insulin dose must be from 0 to 100 units")
                    try:
                        insulin_dose = float(raw_dose)
                    except (TypeError, ValueError):
                        raise ValueError("Whole-meal insulin dose must be from 0 to 100 units")
                    if not math.isfinite(insulin_dose) or not insulin_dose.is_integer() or not 0 <= insulin_dose <= 100:
                        raise ValueError("Whole-meal insulin dose must be a whole number from 0 to 100 units")
                validated, totals, total_weight, names, vitamins = [], {key: 0.0 for key in NUTRIENTS}, 0.0, [], set()
                pending_parts = 0
                fiber_complete = True
                photos = fields.get("part_photos", {})
                for position, part in enumerate(parts):
                    if not isinstance(part, dict):
                        raise ValueError("Invalid meal part")
                    source = part.get("source")
                    name = str(part.get("description", "")).strip()
                    weight = part.get("total_weight_g", 100)
                    weight_user_set = part.get("weight_user_set", False)
                    if weight is None or (isinstance(weight, str) and not weight.strip()):
                        weight = 100
                        weight_user_set = False
                    if not isinstance(weight_user_set, bool):
                        raise ValueError("Part weight flag is invalid")
                    if source not in ("barcode", "note") or (not name and not photos.get(str(position))):
                        raise ValueError("Each part needs a description, photo, or barcode product")
                    if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not math.isfinite(weight) or not 1 <= weight <= 5000:
                        raise ValueError("Each part weight must be from 1 to 5,000 g")
                    barcode = str(part.get("barcode") or "")
                    values = {key: None for key in totals}
                    item_vitamins = str(part.get("vitamins") or "")[:700] or None
                    label_nutrition = part.get("nutrition_per_100g") if source == "barcode" and not weight_user_set else None
                    if source == "barcode":
                        nutrition = part.get("nutrition_per_100g")
                        if not re.fullmatch(r"622[0-9]{10}", barcode) or not isinstance(nutrition, dict):
                            raise ValueError("Each scanned product needs a valid Egyptian barcode and nutrition")
                        for key in BASE_NUTRIENTS:
                            value = nutrition.get(key)
                            maximum = 3000 if key == "calories_kcal" else 300
                            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= maximum:
                                raise ValueError("Each scanned product needs complete nutrition values")
                            if weight_user_set:
                                values[key] = round(value * float(weight) / 100, 2)
                                totals[key] += values[key]
                        fiber = nutrition.get("fiber_g")
                        if fiber is None:
                            fiber_complete = False
                        if fiber is not None:
                            if isinstance(fiber, bool) or not isinstance(fiber, (int, float)) or not math.isfinite(fiber) or not 0 <= fiber <= 300:
                                raise ValueError("Scanned product fiber is invalid")
                            if weight_user_set:
                                values["fiber_g"] = round(fiber * float(weight) / 100, 2)
                                totals["fiber_g"] += values["fiber_g"]
                        part_status = "product-label" if weight_user_set else "pending"
                        if not weight_user_set:
                            pending_parts += 1
                            fiber_complete = False
                            label_nutrition = nutrition
                        names.append(name)
                    else:
                        pending_parts += 1
                        part_status = "pending"
                        names.append(name or "Meal photo")
                    total_weight += float(weight)
                    for vitamin in (item_vitamins or "").split(","):
                        if vitamin.strip():
                            vitamins.add(vitamin.strip()[:40])
                    portion_hint = str(part.get("portion_hint") or "")[:240] or None
                    validated.append((position, source, barcode or None, name or "Meal photo", float(weight), values, item_vitamins, part_status, int(weight_user_set), json.dumps(label_nutrition, separators=(",", ":")) if label_nutrition else None, portion_hint))
                if total_weight > 5000:
                    raise ValueError("Combined meal weight cannot exceed 5,000 g")
                combined_description = " + ".join(names or ([description] if description else []))
                if not combined_description and not photo_data:
                    raise ValueError("Add a food description, product, or meal photo")
                if len(combined_description) > 4000:
                    raise ValueError("Combined meal description is too long")
                eaten = iso_local(fields.get("eaten_at", ""))
                recorded = dt.datetime.now().astimezone().isoformat(timespec="seconds")
                meal_id = str(uuid.uuid4())
                parent_photo_name = meal_id + ext if photo_data else None
                glucose = None
                macro_values = (None, None, None, None, None) if pending_parts else (round(totals["carbs_g"],2),round(totals["protein_g"],2),round(totals["fat_g"],2),round(totals["fiber_g"],2) if fiber_complete else None,round(totals["calories_kcal"],2))
                parent_status = "pending" if pending_parts else "product-label-composite"
                with db_connect(self.server.db_path) as db:
                    glucose = glucose_for_meal(db, eaten)
                    db.execute("BEGIN IMMEDIATE")
                    db.execute(
                        "INSERT INTO meals (meal_id,recorded_at,eaten_at,description,total_weight_g,carbs_g,protein_g,fat_g,fiber_g,calories_kcal,vitamins,glucose_before_mgdl,glucose_before_at,glucose_2h_mgdl,glucose_2h_at,insulin_dose_units,estimate_status,has_photo,photo_name,photo_type) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (meal_id,recorded,eaten,combined_description,total_weight,*macro_values,", ".join(sorted(vitamins)) or None,*glucose,insulin_dose,parent_status,int(bool(photo_data or photos)),parent_photo_name,photo_type),
                    )
                    for position, source, barcode, name, weight, values, item_vitamins, part_status, weight_user_set, label_json, portion_hint in validated:
                        part_id = str(uuid.uuid4())
                        db.execute("INSERT INTO meal_parts (part_id,meal_id,position,source,barcode,description,total_weight_g,carbs_g,protein_g,fat_g,fiber_g,calories_kcal,vitamins,estimate_status,weight_user_set,nutrition_per_100g,portion_hint) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (part_id,meal_id,position,source,barcode,name,weight,values["carbs_g"],values["protein_g"],values["fat_g"],values["fiber_g"],values["calories_kcal"],item_vitamins,part_status,weight_user_set,label_json,portion_hint))
                        for photo_position, (data,mime,extension) in enumerate(photos.get(str(position), [])):
                            photo_id = str(uuid.uuid4())
                            photo_name = photo_id + extension
                            final = self.server.photo_dir / photo_name
                            fd, temporary = tempfile.mkstemp(prefix=".upload-", dir=self.server.photo_dir)
                            try:
                                with os.fdopen(fd,"wb") as output:
                                    output.write(data); output.flush(); os.fsync(output.fileno())
                                os.chmod(temporary,0o600); os.replace(temporary,final)
                            finally:
                                if os.path.exists(temporary): os.unlink(temporary)
                            db.execute("INSERT INTO meal_part_photos (photo_id,part_id,position,photo_name,photo_type) VALUES (?,?,?,?,?)", (photo_id,part_id,photo_position,photo_name,mime))
                    if photo_data:
                        final = self.server.photo_dir / parent_photo_name
                        fd, temporary = tempfile.mkstemp(prefix=".upload-", dir=self.server.photo_dir)
                        try:
                            with os.fdopen(fd,"wb") as output:
                                output.write(photo_data); output.flush(); os.fsync(output.fileno())
                            os.chmod(temporary,0o600); os.replace(temporary,final)
                        finally:
                            if os.path.exists(temporary): os.unlink(temporary)
                write_csv(self.server.db_path, self.server.csv_path)
                self.json_response(201, {"ok":True,"meal_id":meal_id,"has_photo":bool(photo_data or photos),"parts":len(validated)})
                return
            if fields.get("nutrition_source") == "composite-barcode":
                components = fields.get("components")
                if not isinstance(components, list) or not 1 <= len(components) <= 30:
                    raise ValueError("Add between 1 and 30 food items")
                validated, totals, total_weight, names, vitamins = [], {key: 0.0 for key in NUTRIENTS}, 0.0, [], set()
                fiber_complete = True
                for position, component in enumerate(components):
                    if not isinstance(component, dict):
                        raise ValueError("Invalid food item")
                    name = str(component.get("description", "")).strip()
                    weight = component.get("total_weight_g")
                    nutrition = component.get("nutrition_per_100g")
                    barcode = str(component.get("barcode", ""))
                    if not name or len(name) > 300 or not re.fullmatch(r"622[0-9]{10}", barcode):
                        raise ValueError("Each item needs a product name and Egyptian barcode")
                    if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not math.isfinite(weight) or not 1 <= weight <= 5000:
                        raise ValueError("Each portion must be from 1 to 5,000 g")
                    if not isinstance(nutrition, dict):
                        raise ValueError("Food item nutrition is missing")
                    values = {"fiber_g": None}
                    for key in BASE_NUTRIENTS:
                        value = nutrition.get(key)
                        maximum = 3000 if key == "calories_kcal" else 300
                        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= maximum:
                            raise ValueError("Each item needs complete usable nutrition values")
                        values[key] = round(value * float(weight) / 100, 2)
                        totals[key] += values[key]
                    fiber = nutrition.get("fiber_g")
                    if fiber is None:
                        fiber_complete = False
                    if fiber is not None:
                        if isinstance(fiber, bool) or not isinstance(fiber, (int, float)) or not math.isfinite(fiber) or not 0 <= fiber <= 300:
                            raise ValueError("Product fiber is invalid")
                        values["fiber_g"] = round(fiber * float(weight) / 100, 2)
                        totals["fiber_g"] += values["fiber_g"]
                    total_weight += float(weight)
                    names.append(name)
                    for vitamin in str(component.get("vitamins") or "").split(","):
                        if vitamin.strip():
                            vitamins.add(vitamin.strip()[:40])
                    validated.append((position, barcode, name, float(weight), values, str(component.get("vitamins") or "")[:700]))
                if total_weight > 5000:
                    raise ValueError("Combined meal weight cannot exceed 5,000 g")
                description = " + ".join(names)
                if len(description) > 4000:
                    raise ValueError("Combined product names are too long")
                eaten = iso_local(fields.get("eaten_at", ""))
                recorded = dt.datetime.now().astimezone().isoformat(timespec="seconds")
                meal_id = str(uuid.uuid4())
                photos = fields.get("component_photos", {})
                with db_connect(self.server.db_path) as db:
                    db.execute("BEGIN IMMEDIATE")
                    glucose = glucose_for_meal(db, eaten)
                    db.execute(
                        "INSERT INTO meals (meal_id, recorded_at, eaten_at, description, total_weight_g, carbs_g, protein_g, fat_g, fiber_g, calories_kcal, vitamins, glucose_before_mgdl, glucose_before_at, glucose_2h_mgdl, glucose_2h_at, insulin_dose_units, estimate_status, has_photo, photo_name, photo_type) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,'product-label-composite',?,NULL,NULL)",
                        (meal_id, recorded, eaten, description[:4000], total_weight, totals["carbs_g"], totals["protein_g"], totals["fat_g"], round(totals["fiber_g"],2) if fiber_complete else None, totals["calories_kcal"], ", ".join(sorted(vitamins)) or None, *glucose, int(bool(photos))),
                    )
                    for position, barcode, name, weight, values, item_vitamins in validated:
                        component_id = str(uuid.uuid4())
                        db.execute("INSERT INTO meal_components (component_id, meal_id, position, barcode, description, total_weight_g, carbs_g, protein_g, fat_g, fiber_g, calories_kcal, vitamins) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (component_id, meal_id, position, barcode, name, weight, values["carbs_g"], values["protein_g"], values["fat_g"], values["fiber_g"], values["calories_kcal"], item_vitamins or None))
                        for photo_position, (data, mime, extension) in enumerate(photos.get(str(position), [])):
                            photo_id = str(uuid.uuid4())
                            photo_name = photo_id + extension
                            final = self.server.photo_dir / photo_name
                            fd, temporary = tempfile.mkstemp(prefix=".upload-", dir=self.server.photo_dir)
                            try:
                                with os.fdopen(fd, "wb") as output:
                                    output.write(data)
                                    output.flush()
                                    os.fsync(output.fileno())
                                os.chmod(temporary, 0o600)
                                os.replace(temporary, final)
                            finally:
                                if os.path.exists(temporary):
                                    os.unlink(temporary)
                            db.execute("INSERT INTO meal_component_photos (photo_id, component_id, position, photo_name, photo_type) VALUES (?,?,?,?,?)", (photo_id, component_id, photo_position, photo_name, mime))
                write_csv(self.server.db_path, self.server.csv_path)
                self.json_response(201, {"ok": True, "meal_id": meal_id, "has_photo": bool(photos), "components": len(validated)})
                return
            if fields.get("nutrition_source") == "barcode-label":
                weight = fields.get("total_weight_g")
                nutrition = fields.get("nutrition_per_100g")
                if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not math.isfinite(weight) or not 1 <= weight <= 5000:
                    raise ValueError("Enter an amount from 1 to 5,000 g")
                if not isinstance(nutrition, dict):
                    raise ValueError("Product nutrition is missing")
                values = []
                for key in BASE_NUTRIENTS:
                    value = nutrition.get(key)
                    maximum = 3000 if key == "calories_kcal" else 300
                    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= maximum:
                        raise ValueError("The product label is missing usable nutrition values")
                    values.append(round(value * float(weight) / 100, 2))
                fiber = nutrition.get("fiber_g")
                if fiber is not None and (isinstance(fiber, bool) or not isinstance(fiber, (int, float)) or not math.isfinite(fiber) or not 0 <= fiber <= 300):
                    raise ValueError("Product fiber is invalid")
                fiber_total = round(fiber * float(weight) / 100, 2) if fiber is not None else None
                eaten = iso_local(fields.get("eaten_at", ""))
                if not description or len(description) > 4000:
                    raise ValueError("Product name is missing or too long")
                recorded = dt.datetime.now().astimezone().isoformat(timespec="seconds")
                vitamins = fields.get("vitamins")
                vitamins = str(vitamins)[:700] if vitamins else None
                with db_connect(self.server.db_path) as db:
                    glucose = glucose_for_meal(db, eaten)
                    meal_id = str(uuid.uuid4())
                    db.execute(
                        "INSERT INTO meals (meal_id, recorded_at, eaten_at, description, total_weight_g, carbs_g, protein_g, fat_g, fiber_g, calories_kcal, vitamins, glucose_before_mgdl,glucose_before_at,glucose_2h_mgdl,glucose_2h_at,insulin_dose_units,estimate_status,has_photo,photo_name,photo_type) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,'product-label',0,NULL,NULL)",
                        (meal_id, recorded, eaten, description, float(weight), *values[:3], fiber_total, values[3], vitamins, *glucose),
                    )
                write_csv(self.server.db_path, self.server.csv_path)
                self.json_response(201, {"ok": True, "meal_id": meal_id, "has_photo": False})
                return
            if not description and not photo_data:
                raise ValueError("Write or dictate a meal, or attach a photo")
            if not description:
                description = "Meal photo (description not provided)"
            if len(description) > 4000:
                raise ValueError("Meal description is too long")
            raw_weight = fields.get("total_weight_g")
            weight_user_set = raw_weight is not None and not (isinstance(raw_weight, str) and not raw_weight.strip())
            if not weight_user_set:
                weight = 100.0
            else:
                try:
                    weight = float(raw_weight)
                except (TypeError, ValueError):
                    raise ValueError("Weight must be from 1 to 5,000 g, or left blank")
                if isinstance(raw_weight, bool) or not math.isfinite(weight) or not 1 <= weight <= 5000:
                    raise ValueError("Weight must be from 1 to 5,000 g, or left blank")
            eaten = iso_local(fields.get("eaten_at", ""))
            meal_id = str(uuid.uuid4())
            recorded = dt.datetime.now().astimezone().isoformat(timespec="seconds")
            with db_connect(self.server.db_path) as db:
                glucose = glucose_for_meal(db, eaten)
            photo_name = None
            if photo_data:
                photo_name = meal_id + ext
                final = self.server.photo_dir / photo_name
                fd, temporary = tempfile.mkstemp(prefix=".upload-", dir=self.server.photo_dir)
                try:
                    with os.fdopen(fd, "wb") as output:
                        output.write(photo_data)
                        output.flush()
                        os.fsync(output.fileno())
                    os.chmod(temporary, 0o600)
                    os.replace(temporary, final)
                finally:
                    if os.path.exists(temporary):
                        os.unlink(temporary)
            with db_connect(self.server.db_path) as db:
                db.execute("INSERT INTO meals (meal_id,recorded_at,eaten_at,description,total_weight_g,weight_user_set,carbs_g,protein_g,fat_g,fiber_g,fiber_status,calories_kcal,vitamins,glucose_before_mgdl,glucose_before_at,glucose_2h_mgdl,glucose_2h_at,insulin_dose_units,estimate_status,has_photo,photo_name,photo_type) VALUES (?,?,?,?,?,?,NULL,NULL,NULL,NULL,'pending',NULL,NULL,?,?,?,?,0,'pending',?,?,?)", (meal_id,recorded,eaten,description,weight,int(weight_user_set),*glucose,int(bool(photo_name)),photo_name,photo_type))
            write_csv(self.server.db_path, self.server.csv_path)
            self.json_response(201, {"ok": True, "meal_id": meal_id, "has_photo": bool(photo_name)})
        except ValueError as error:
            self.json_response(400, {"error": str(error)})
        except Exception:
            self.json_response(500, {"error": "The entry could not be saved"})

    def parse_body(self, content_type, raw):
        if content_type.startswith("multipart/form-data"):
            message = BytesParser(policy=default).parsebytes((f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n").encode() + raw)
            fields, photo_data, photo_type, ext = {}, None, None, ".jpg"
            component_photos = {}
            if not message.is_multipart():
                raise ValueError("Invalid form upload")
            for part in message.iter_parts():
                disposition = part.get("Content-Disposition", "")
                name = part.get_param("name", header="content-disposition")
                payload = part.get_payload(decode=True) or b""
                if name == "photo" and payload:
                    ctype = part.get_content_type()
                    if not ctype.startswith("image/"):
                        raise ValueError("Choose an image file")
                    photo_data, photo_type = payload, ctype
                    ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/heic": ".heic", "image/heif": ".heif"}.get(ctype, ".img")
                elif name and re.fullmatch(r"component_photo_[0-9]{1,2}", name) and payload:
                    ctype = part.get_content_type()
                    if not ctype.startswith("image/"):
                        raise ValueError("Choose image files for item photos")
                    position = name.rsplit("_", 1)[-1]
                    extension = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/heic": ".heic", "image/heif": ".heif"}.get(ctype, ".img")
                    component_photos.setdefault(position, []).append((payload, ctype, extension))
                elif name and re.fullmatch(r"part_photo_[0-9]{1,2}", name) and payload:
                    ctype = part.get_content_type()
                    if not ctype.startswith("image/"):
                        raise ValueError("Choose image files for meal parts")
                    position = name.rsplit("_", 1)[-1]
                    extension = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/heic": ".heic", "image/heif": ".heif"}.get(ctype, ".img")
                    fields.setdefault("part_photos", {}).setdefault(position, []).append((payload, ctype, extension))
                elif name in ("description", "eaten_at", "nutrition_source", "components", "parts", "insulin_dose_units"):
                    fields[name] = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                    if name in ("components", "parts"):
                        try:
                            fields[name] = json.loads(fields[name])
                        except json.JSONDecodeError as error:
                            raise ValueError("Invalid meal items") from error
            fields["component_photos"] = component_photos
            return fields, photo_data, photo_type, ext
        if content_type.startswith("application/json"):
            data = json.loads(raw)
            return data, None, None, ".jpg"
        raise ValueError("Use the meal form to submit an entry")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data-dir", default=os.environ.get("MEAL_DATA_DIR", str(pathlib.Path.home() / ".local/share/habitly")))
    args = parser.parse_args()
    root = pathlib.Path(args.data_dir)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    photos = root / "photos"
    photos.mkdir(mode=0o700, exist_ok=True)
    db_path, csv_path = root / "meals.sqlite3", root / "meal-log.csv"
    os.umask(0o077)
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE IF NOT EXISTS meals (meal_id TEXT PRIMARY KEY, recorded_at TEXT NOT NULL, eaten_at TEXT NOT NULL, description TEXT NOT NULL, total_weight_g REAL NOT NULL DEFAULT 100, carbs_g REAL, protein_g REAL, fat_g REAL, fiber_g REAL, fiber_status TEXT NOT NULL DEFAULT 'pending', calories_kcal REAL, vitamins TEXT, estimate_status TEXT NOT NULL, has_photo INTEGER NOT NULL DEFAULT 0, photo_name TEXT, photo_type TEXT)")
        columns = {row[1] for row in db.execute("PRAGMA table_info(meals)")}
        if "vitamins" not in columns:
            db.execute("ALTER TABLE meals ADD COLUMN vitamins TEXT")
        if "fiber_g" not in columns:
            db.execute("ALTER TABLE meals ADD COLUMN fiber_g REAL")
        if "fiber_status" not in columns:
            db.execute("ALTER TABLE meals ADD COLUMN fiber_status TEXT NOT NULL DEFAULT 'pending'")
        if "total_weight_g" not in columns:
            db.execute("ALTER TABLE meals ADD COLUMN total_weight_g REAL NOT NULL DEFAULT 100")
        if "weight_user_set" not in columns:
            db.execute("ALTER TABLE meals ADD COLUMN weight_user_set INTEGER NOT NULL DEFAULT 1")
        db.execute("CREATE TABLE IF NOT EXISTS daily_targets (id INTEGER PRIMARY KEY CHECK(id=1), carbs_g REAL NOT NULL, protein_g REAL NOT NULL, fat_g REAL NOT NULL, fiber_g REAL NOT NULL DEFAULT 25)")
        db.execute("CREATE TABLE IF NOT EXISTS meal_components (component_id TEXT PRIMARY KEY, meal_id TEXT NOT NULL REFERENCES meals(meal_id) ON DELETE CASCADE, position INTEGER NOT NULL, barcode TEXT NOT NULL, description TEXT NOT NULL, total_weight_g REAL NOT NULL, carbs_g REAL NOT NULL, protein_g REAL NOT NULL, fat_g REAL NOT NULL, fiber_g REAL, calories_kcal REAL NOT NULL, vitamins TEXT, UNIQUE(meal_id, position))")
        component_columns = {row[1] for row in db.execute("PRAGMA table_info(meal_components)")}
        if "fiber_g" not in component_columns:
            db.execute("ALTER TABLE meal_components ADD COLUMN fiber_g REAL")
        db.execute("CREATE TABLE IF NOT EXISTS meal_component_photos (photo_id TEXT PRIMARY KEY, component_id TEXT NOT NULL REFERENCES meal_components(component_id) ON DELETE CASCADE, position INTEGER NOT NULL, photo_name TEXT NOT NULL UNIQUE, photo_type TEXT, UNIQUE(component_id, position))")
        db.execute("CREATE TABLE IF NOT EXISTS meal_parts (part_id TEXT PRIMARY KEY, meal_id TEXT NOT NULL REFERENCES meals(meal_id) ON DELETE CASCADE, position INTEGER NOT NULL, source TEXT NOT NULL, barcode TEXT, description TEXT NOT NULL, total_weight_g REAL NOT NULL, carbs_g REAL, protein_g REAL, fat_g REAL, fiber_g REAL, calories_kcal REAL, vitamins TEXT, estimate_status TEXT NOT NULL, analysis_description TEXT, weight_user_set INTEGER NOT NULL DEFAULT 0, nutrition_per_100g TEXT, portion_hint TEXT, UNIQUE(meal_id, position))")
        part_columns = {row[1] for row in db.execute("PRAGMA table_info(meal_parts)")}
        if "fiber_g" not in part_columns:
            db.execute("ALTER TABLE meal_parts ADD COLUMN fiber_g REAL")
        if "weight_user_set" not in part_columns:
            db.execute("ALTER TABLE meal_parts ADD COLUMN weight_user_set INTEGER NOT NULL DEFAULT 0")
        if "nutrition_per_100g" not in part_columns:
            db.execute("ALTER TABLE meal_parts ADD COLUMN nutrition_per_100g TEXT")
        if "portion_hint" not in part_columns:
            db.execute("ALTER TABLE meal_parts ADD COLUMN portion_hint TEXT")
        db.execute("CREATE TABLE IF NOT EXISTS meal_part_photos (photo_id TEXT PRIMARY KEY, part_id TEXT NOT NULL REFERENCES meal_parts(part_id) ON DELETE CASCADE, position INTEGER NOT NULL, photo_name TEXT NOT NULL UNIQUE, photo_type TEXT, UNIQUE(part_id, position))")
        db.execute("CREATE TABLE IF NOT EXISTS nightscout_readings (entry_id TEXT PRIMARY KEY, date_ms INTEGER NOT NULL, reading_at TEXT NOT NULL, glucose_mgdl REAL NOT NULL)")
        db.execute("CREATE INDEX IF NOT EXISTS nightscout_readings_date ON nightscout_readings(date_ms)")
        db.execute("CREATE TABLE IF NOT EXISTS workout_sessions (session_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, title TEXT NOT NULL, duration_minutes INTEGER NOT NULL DEFAULT 60, body_weight_kg REAL NOT NULL DEFAULT 70, glucose_before_mgdl REAL, glucose_before_at TEXT, glucose_2h_mgdl REAL, glucose_2h_at TEXT, glucose_3h_mgdl REAL, glucose_3h_at TEXT, calories_burned_kcal REAL, calories_status TEXT NOT NULL DEFAULT 'pending', calories_note TEXT)")
        for name,kind,default in (("duration_minutes","INTEGER","60"),("body_weight_kg","REAL","70")):
            if name not in {r[1] for r in db.execute("PRAGMA table_info(workout_sessions)")}: db.execute(f"ALTER TABLE workout_sessions ADD COLUMN {name} {kind} NOT NULL DEFAULT {default}")
        db.execute("CREATE TABLE IF NOT EXISTS workouts (workout_id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES workout_sessions(session_id) ON DELETE CASCADE, position INTEGER NOT NULL, name TEXT NOT NULL, sets INTEGER NOT NULL, reps INTEGER NOT NULL, weight_kg REAL, notes TEXT, UNIQUE(session_id,position))")
        workout_columns = {row[1] for row in db.execute("PRAGMA table_info(workouts)")}
        if "weight_kg" not in workout_columns:
            db.execute("ALTER TABLE workouts ADD COLUMN weight_kg REAL")
        db.execute("CREATE TABLE IF NOT EXISTS workout_presets (preset_id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, workouts_json TEXT NOT NULL, session_title TEXT NOT NULL DEFAULT 'Workout session', duration_minutes INTEGER NOT NULL DEFAULT 60, body_weight_kg REAL NOT NULL DEFAULT 70, updated_at TEXT NOT NULL)")
        preset_columns = {row[1] for row in db.execute("PRAGMA table_info(workout_presets)")}
        for name, kind, default in (("session_title", "TEXT", "'Workout session'"), ("duration_minutes", "INTEGER", "60"), ("body_weight_kg", "REAL", "70")):
            if name not in preset_columns:
                db.execute(f"ALTER TABLE workout_presets ADD COLUMN {name} {kind} NOT NULL DEFAULT {default}")
        columns = {row[1] for row in db.execute("PRAGMA table_info(meals)")}
        for name, kind in (("glucose_before_mgdl", "REAL"), ("glucose_before_at", "TEXT"), ("glucose_2h_mgdl", "REAL"), ("glucose_2h_at", "TEXT"), ("insulin_dose_units", "REAL")):
            if name not in columns:
                db.execute(f"ALTER TABLE meals ADD COLUMN {name} {kind}")
        daily_columns = {row[1] for row in db.execute("PRAGMA table_info(daily_targets)")}
        if "fiber_g" not in daily_columns:
            db.execute("ALTER TABLE daily_targets ADD COLUMN fiber_g REAL NOT NULL DEFAULT 25")
        db.execute("INSERT OR IGNORE INTO daily_targets (id, carbs_g, protein_g, fat_g, fiber_g) VALUES (1, 180, 120, 65, 25)")
    os.chmod(db_path, 0o600)
    write_csv(db_path, csv_path)
    server = HTTPServer((args.host, args.port), Handler)
    server.db_path, server.csv_path, server.photo_dir, server.data_dir = db_path, csv_path, photos, root
    server.html_path = pathlib.Path(__file__).with_name("index.html")
    server.serve_forever()


if __name__ == "__main__":
    main()
