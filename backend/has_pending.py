#!/usr/bin/env python3
"""Cheap read-only check before starting an AI worker."""
import os
from pathlib import Path
import sqlite3
import sys

path = Path(os.environ.get('MEAL_DATA_DIR', '/var/lib/meal-logger')) / 'meals.sqlite3'
if not path.is_file():
    sys.exit(1)
with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=10) as db:
    checks = [
        "SELECT 1 FROM meals WHERE estimate_status='pending' LIMIT 1",
        "SELECT 1 FROM meal_parts WHERE estimate_status='pending' LIMIT 1",
        "SELECT 1 FROM workout_sessions WHERE calories_status='pending' LIMIT 1",
    ]
    if int(os.environ.get('MEAL_FIBER_BACKFILL_MAX', '30')) > 0:
        checks.extend([
            "SELECT 1 FROM meals WHERE estimate_status NOT IN ('pending','needs-review') AND (carbs_g IS NULL OR protein_g IS NULL OR fat_g IS NULL OR fiber_g IS NULL OR calories_kcal IS NULL OR vitamins IS NULL) LIMIT 1",
            "SELECT 1 FROM meal_parts WHERE estimate_status NOT IN ('pending','needs-review') AND (carbs_g IS NULL OR protein_g IS NULL OR fat_g IS NULL OR fiber_g IS NULL OR calories_kcal IS NULL OR vitamins IS NULL OR analysis_description IS NULL) LIMIT 1",
            "SELECT 1 FROM meal_components c JOIN meals m USING(meal_id) WHERE m.estimate_status NOT IN ('pending','needs-review') AND (c.carbs_g IS NULL OR c.protein_g IS NULL OR c.fat_g IS NULL OR c.fiber_g IS NULL OR c.calories_kcal IS NULL OR c.vitamins IS NULL) LIMIT 1",
        ])
    sys.exit(0 if any(db.execute(q).fetchone() for q in checks) else 1)
