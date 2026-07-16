from io import BytesIO, StringIO

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from api.db import get_zendesk_name_maps, normalize_zendesk_id
from services.filters import apply_filters
from services.metrics import load_data, preprocess_data

router = APIRouter()

CONVERSATION_COLUMNS = [
    "id",
    "created_at",
    "updated_at",
    "status",
    "priority",
    "subject",
    "description",
    "requester_id",
    "submitter_id",
    "assignee_id",
    "agent_name",
    "group_id",
    "group_name",
    "via",
    "tags",
    "satisfaction_rating",
    "support_type",
]


def _enrich_with_names(df):
    """Add agent_name and group_name columns by resolving IDs via Zendesk API."""
    df = df.copy()
    group_ids = set()
    user_ids = set()

    if 'group_id' in df.columns:
        group_ids = {normalize_zendesk_id(v) for v in df['group_id'].dropna().unique()}
        group_ids.discard(None)
    if 'assignee_id' in df.columns:
        user_ids = {normalize_zendesk_id(v) for v in df['assignee_id'].dropna().unique()}
        user_ids.discard(None)

    name_maps = get_zendesk_name_maps(group_ids, user_ids)

    if 'assignee_id' in df.columns:
        df['agent_name'] = df['assignee_id'].apply(
            lambda v: name_maps['users'].get(normalize_zendesk_id(v), '')
        )
    if 'group_id' in df.columns:
        df['group_name'] = df['group_id'].apply(
            lambda v: name_maps['groups'].get(normalize_zendesk_id(v), '')
        )

    return df


def get_filtered_df(start_date=None, end_date=None, channel=None, status=None):
    df = load_data()
    df = preprocess_data(df)
    df = apply_filters(df, start_date, end_date, channel, status)
    df = _enrich_with_names(df)
    return df


def clean_for_export(df):
    df = df.copy()
    for column in df.select_dtypes(include=["datetimetz"]).columns:
        df[column] = df[column].dt.tz_localize(None)
    return df


def download_response(content, filename, media_type):
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    return StreamingResponse(content, media_type=media_type, headers=headers)


def csv_response(df, filename):
    buffer = StringIO()
    clean_for_export(df).to_csv(buffer, index=False)
    buffer.seek(0)
    return download_response(iter([buffer.getvalue()]), filename, "text/csv")


def excel_response(df, filename):
    buffer = BytesIO()
    try:
        clean_for_export(df).to_excel(buffer, index=False, engine="openpyxl")
    except ImportError as exc:
        raise HTTPException(
            status_code=500,
            detail="Excel export requires openpyxl. Install it with: pip install openpyxl",
        ) from exc
    buffer.seek(0)
    return download_response(
        buffer,
        filename,
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def json_response(df, filename):
    content = clean_for_export(df).to_json(orient="records", date_format="iso")
    return download_response(
        iter([content]),
        filename,
        "application/json",
    )


@router.get("/export/{file_format}")
def export_tickets(
    file_format: str,
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    channel: str | None = Query(None),
    status: str | None = Query(None),
):
    if file_format == "conversations":
        return export_conversations(start_date, end_date, channel, status)

    df = get_filtered_df(start_date, end_date, channel, status)

    if file_format == "csv":
        return csv_response(df, "zendesk-tickets.csv")
    if file_format in {"excel", "xlsx"}:
        return excel_response(df, "zendesk-tickets.xlsx")
    if file_format == "json":
        return json_response(df, "zendesk-tickets.json")

    raise HTTPException(status_code=404, detail="Supported export formats: csv, excel, json")


@router.get("/export/conversations")
def export_conversations(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    channel: str | None = Query(None),
    status: str | None = Query(None),
):
    df = get_filtered_df(start_date, end_date, channel, status)
    columns = [column for column in CONVERSATION_COLUMNS if column in df.columns]
    return csv_response(df[columns], "zendesk-full-conversations.csv")
