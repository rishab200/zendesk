import pandas as pd

def data_loader(file_path):
    try:
        df = pd.read_csv(file_path)
        df['created_at'] = pd.to_datetime(df['created_at'], errors='coerce')
        df['resolved_at'] = pd.to_datetime(df['resolved_at'], errors='coerce')
        return df
    except Exception as e:
        print(f"Error loading data: {e}")
        return None
    