import json as _json
import sqlite3
import pandas as pd
import os

from fastapi import APIRouter, Query
from services.filters import apply_filters
from services.metrics import load_data, preprocess_data, get_all_metrics
from api.db import get_zendesk_name_maps, normalize_zendesk_id, DB_FILE

router = APIRouter()

@router.get("/dashboard")
def dashboard(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    channel: str | None = Query(None),
    status: str | None = Query(None)
):
    df = load_data()
    df = preprocess_data(df)
    df = apply_filters(df, start_date, end_date, channel, status)
    return get_all_metrics(df)


