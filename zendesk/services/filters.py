import pandas as pd
import json
def apply_filters(df,start_date=None, end_date=None, channel=None, status=None):
    if start_date is not None:
        df = df[df['created_at'] >= pd.to_datetime(start_date, utc=True)]
    if end_date is not None:
        df = df[df['created_at'] <= pd.to_datetime(end_date, utc=True)]
    if channel is not None:
        df = df[df['via'].apply(lambda x: json.loads(x)["channel"] == channel)]
    if status is not None:
        df = df[df['status'] == status]
    return df
