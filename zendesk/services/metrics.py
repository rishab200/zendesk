import pandas as pd
import json
from api.db import (
    get_assignee_map,
    get_group_map,
    get_zendesk_name_maps,
    load_cached_tickets,
    normalize_zendesk_id,
)

def series_values(series):
    return [None if pd.isna(value) else value for value in series.tolist()]

def metric_value(value):
    return None if pd.isna(value) else value

RESOLVED_STATUSES = {'closed', 'solved'}

def load_data():
    cached_tickets = load_cached_tickets()
    if cached_tickets:
        return pd.DataFrame(cached_tickets)
    return pd.read_csv(r'C:\Users\sdhanjal\Desktop\zendesk\tickets.csv')

def preprocess_data(df):
    df = df.copy()
    if 'created_at' in df.columns:
        df['created_at'] = pd.to_datetime(df['created_at'], errors='coerce', utc=True)
    if 'updated_at' in df.columns:
        df['updated_at'] = pd.to_datetime(df['updated_at'], errors='coerce', utc=True)
    return df

def resolved_tickets_with_resolution_time(df):
    required_columns = {'status', 'created_at', 'updated_at'}
    if df.empty or not required_columns.issubset(df.columns):
        return pd.DataFrame(columns=list(df.columns) + ['resolution_time'])

    status = df['status'].astype(str).str.lower()
    df_resolved = df[status.isin(RESOLVED_STATUSES)].copy()
    if df_resolved.empty:
        return df_resolved.assign(resolution_time=pd.Series(dtype='float64'))

    df_resolved = df_resolved.dropna(subset=['created_at', 'updated_at'])
    df_resolved['resolution_time'] = (
        df_resolved['updated_at'] - df_resolved['created_at']
    ).dt.total_seconds() / 3600
    df_resolved = df_resolved[df_resolved['resolution_time'] >= 0]
    return df_resolved

def get_total_tickets(df):
    return df.shape[0]

def get_tickets_by_status(df):
    return df['status'].value_counts().to_dict()

def avg_resolution_time(df):
    df_resolved = resolved_tickets_with_resolution_time(df)
    if df_resolved.empty:
        return None
    return metric_value(df_resolved['resolution_time'].mean())


def weekly_trends(df):
    df_close = resolved_tickets_with_resolution_time(df)
    if df_close.empty:
        return {
            "dates": [],
            "values": []
        }

    weekly = df_close.resample('W', on='created_at')['resolution_time'].mean()

    return {
        "dates": weekly.index.strftime('%Y-%m-%d').tolist(),
        "values": series_values(weekly)
    }

def monthly_trends(df):
    df_close = resolved_tickets_with_resolution_time(df)
    if df_close.empty:
        return {
            "dates": [],
            "values": []
        }

    monthly = df_close.resample('ME', on='created_at')['resolution_time'].mean()

    return {
        "dates": monthly.index.strftime('%Y-%m-%d').tolist(),
        "values": series_values(monthly)
    }
    
def csat(df):
    if df.empty:
        return None
    scores = df['satisfaction_rating'].apply(lambda x: json.loads(x)['score'])
    return metric_value(scores.eq('good').mean() * 100)

def channel_distribution(df):
    channels = df['via'].apply(lambda x: json.loads(x)["channel"])
    return channels.value_counts().to_dict()

def status_wise_channel_distribution(df):
    df = df.copy()
    df['via'] = df['via'].apply(lambda x: json.loads(x)["channel"])
    return df.groupby('via')['status'].value_counts().unstack(fill_value=0).to_dict(orient='index')

def status_wise_group_assignee_distribution(df):
    required_columns = {'group_id', 'assignee_id', 'status'}
    if df.empty or not required_columns.issubset(df.columns):
        return {}

    df = df.copy()
    df['group_key'] = df['group_id'].apply(normalize_zendesk_id)
    df['assignee_key'] = df['assignee_id'].apply(normalize_zendesk_id)
    df = df.dropna(subset=['group_key', 'assignee_key'])
    if df.empty:
        return {}

    name_maps = get_zendesk_name_maps(df['group_key'].unique(), df['assignee_key'].unique())
    grouped = (
        df.groupby(['group_key', 'assignee_key'])['status']
        .value_counts()
        .unstack(fill_value=0)
    )

    rows = {}
    for (group_id, assignee_id), counts in grouped.iterrows():
        group_name = name_maps['groups'].get(group_id, group_id)
        assignee_name = name_maps['users'].get(assignee_id, assignee_id)
        rows[f"{group_name} / {assignee_name}"] = counts.to_dict()
    return rows

def sla_breach_rate(df):
    sla=50
    df_close=resolved_tickets_with_resolution_time(df)
    if df_close.empty:
        return {
            "breached": 0,
            "not_breached": 0
        }
    sla_percent=df_close['resolution_time']>=sla
    sla_percent=sla_percent.value_counts(normalize=True)*100
    return {
        "breached": metric_value(sla_percent.get(True, 0)),
        "not_breached": metric_value(sla_percent.get(False, 0))
    }

def avg_resolution_time_by_channel(df):
    df_close = resolved_tickets_with_resolution_time(df)
    if df_close.empty:
        return {}
    df_close['via'] = df_close['via'].apply(lambda x: json.loads(x)["channel"])
    avg_resolution_time_channel=df_close.groupby('via')['resolution_time'].mean().to_dict()
    return avg_resolution_time_channel

def group_assignee_distribution(df):
    required_columns = {'group_id', 'assignee_id', 'status'}
    if df.empty or not required_columns.issubset(df.columns):
        return {}

    group_map = get_group_map()
    assignee_map = get_assignee_map()
    df = df.copy()
    df['group_key'] = df['group_id'].apply(normalize_zendesk_id)
    df['assignee_key'] = df['assignee_id'].apply(normalize_zendesk_id)
    df = df.dropna(subset=['group_key', 'assignee_key'])
    if df.empty:
        return {}

    grouped = (
        df.groupby(['group_key', 'assignee_key'])['status']
        .value_counts()
        .unstack(fill_value=0)
    )

    result = {}

    for (group_id, assignee_id), row in grouped.iterrows():

        group_name = group_map.get(group_id, f"Unknown Group ({group_id})")
        assignee_name = assignee_map.get(assignee_id, f"Unknown Assignee ({assignee_id})")

        key = f"{group_name} / {assignee_name}"

        result[key] = row.to_dict()

    return result


def get_all_metrics(df):
    return {
        "total_tickets": get_total_tickets(df),
        "tickets_by_status": get_tickets_by_status(df),
        "avg_resolution_time": avg_resolution_time(df),
        "csat": csat(df),
        "channel_distribution": channel_distribution(df),
        "status_wise_channel_distribution": status_wise_channel_distribution(df),
        "status_wise_group_assignee_distribution": status_wise_group_assignee_distribution(df),
        "weekly_trends": weekly_trends(df),
        "monthly_trends": monthly_trends(df),
        "sla_breach_rate": sla_breach_rate(df),
        "avg_resolution_time_by_channel": avg_resolution_time_by_channel(df),
        "group_assignee_distribution": group_assignee_distribution(df)
    }
