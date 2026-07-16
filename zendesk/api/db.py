import os
import json
import requests
import sqlite3
import pandas as pd
from requests.auth import HTTPBasicAuth
from dotenv import load_dotenv
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
 
load_dotenv()
 
SUBDOMAIN = os.getenv("ZENDESK_SUBDOMAIN")
EMAIL = os.getenv("ZENDESK_EMAIL")
API_TOKEN = os.getenv("ZENDESK_API_TOKEN")
GROUPS_URL = os.getenv("Groups")
AGENTS_URL = os.getenv("Agents")
 
CACHE_DIR = "data"
DB_FILE = os.path.join(CACHE_DIR, "tickets.db")
LOOKUP_CACHE_FILE = os.path.join(CACHE_DIR, "zendesk_lookup_cache.json")
 
sync_state = {"is_syncing": False, "comments_syncing": False}

router = APIRouter(prefix="/sync", tags=["sync"])

def has_zendesk_credentials():
    return bool(SUBDOMAIN and EMAIL and API_TOKEN)

def ensure_zendesk_credentials():
    if not has_zendesk_credentials():
        raise HTTPException(
            status_code=500,
            detail="Missing Zendesk credentials. Set ZENDESK_SUBDOMAIN, ZENDESK_EMAIL, and ZENDESK_API_TOKEN in .env.",
        )

def ensure_not_syncing():
    if sync_state["is_syncing"]:
        raise HTTPException(status_code=409, detail="A sync is already running.")
 
def get_zendesk_headers():
    return HTTPBasicAuth(f"{EMAIL}/token", API_TOKEN)


def normalize_zendesk_id(value):
    if value is None or pd.isna(value):
        return None
    try:
        return str(int(float(value)))
    except (TypeError, ValueError, OverflowError):
        text = str(value).strip()
        return text or None


def _load_lookup_cache():
    if not os.path.exists(LOOKUP_CACHE_FILE):
        return {"groups": {}, "users": {}}
    try:
        with open(LOOKUP_CACHE_FILE, "r", encoding="utf-8") as file:
            cache = json.load(file)
        cache.setdefault("groups", {})
        cache.setdefault("users", {})
        return cache
    except Exception:
        return {"groups": {}, "users": {}}


def _save_lookup_cache(cache):
    if not os.path.exists(CACHE_DIR):
        os.makedirs(CACHE_DIR)
    with open(LOOKUP_CACHE_FILE, "w", encoding="utf-8") as file:
        json.dump(cache, file)


def _fetch_lookup_batch(resource, ids):
    if not ids or not has_zendesk_credentials():
        return {}

    url = f"https://{SUBDOMAIN}.zendesk.com/api/v2/{resource}/show_many.json"
    response = requests.get(url, auth=get_zendesk_headers(), params={"ids": ",".join(ids)})
    if response.status_code != 200:
        print(f"Error fetching Zendesk {resource}: {response.status_code}")
        return {}

    records = response.json().get(resource, [])
    return {
        normalize_zendesk_id(record.get("id")): record.get("name") or record.get("email")
        for record in records
        if normalize_zendesk_id(record.get("id"))
    }


def _fetch_lookup_url(url, data_key):
    if not url or not has_zendesk_credentials():
        return {}

    response = requests.get(url, auth=get_zendesk_headers())
    if response.status_code != 200:
        print(f"Error fetching Zendesk lookup data: {response.status_code}")
        return {}

    records = response.json().get(data_key, [])
    return {
        normalize_zendesk_id(record.get("id")): record.get("name") or record.get("email")
        for record in records
        if normalize_zendesk_id(record.get("id"))
    }


def get_group_map():
    return _fetch_lookup_url(GROUPS_URL, "groups")


def get_assignee_map():
    return _fetch_lookup_url(AGENTS_URL, "users")


def get_zendesk_name_maps(group_ids=None, user_ids=None):
    cache = _load_lookup_cache()
    group_ids = {normalize_zendesk_id(value) for value in ([] if group_ids is None else group_ids)}
    user_ids = {normalize_zendesk_id(value) for value in ([] if user_ids is None else user_ids)}
    group_ids.discard(None)
    user_ids.discard(None)

    missing_group_ids = sorted(group_ids - set(cache["groups"]))
    missing_user_ids = sorted(user_ids - set(cache["users"]))

    for start in range(0, len(missing_group_ids), 100):
        cache["groups"].update(_fetch_lookup_batch("groups", missing_group_ids[start:start + 100]))

    for start in range(0, len(missing_user_ids), 100):
        cache["users"].update(_fetch_lookup_batch("users", missing_user_ids[start:start + 100]))

    if missing_group_ids or missing_user_ids:
        _save_lookup_cache(cache)

    return {
        "groups": {zendesk_id: cache["groups"].get(zendesk_id, zendesk_id) for zendesk_id in group_ids},
        "users": {zendesk_id: cache["users"].get(zendesk_id, zendesk_id) for zendesk_id in user_ids},
    }
 
def _save_tickets_to_db(tickets, replace=False):
    if not tickets:
        return
    if not os.path.exists(CACHE_DIR):
        os.makedirs(CACHE_DIR)
       
    df = pd.DataFrame(tickets)
    # Serialize dict/list cols to json strings
    for col in df.columns:
        if df[col].apply(lambda x: isinstance(x, (dict, list))).any():
            df[col] = df[col].apply(lambda x: json.dumps(x) if isinstance(x, (dict, list)) else x)
           
    conn = sqlite3.connect(DB_FILE)
    if replace:
        df.to_sql('tickets', conn, if_exists='replace', index=False)
    else:
        # For UPSERT, combine new and existing, keep new by dropping duplicates on 'id'
        try:
            existing_df = pd.read_sql('SELECT * FROM tickets', conn)
            combined = pd.concat([df, existing_df]).drop_duplicates(subset=['id'], keep='first')
            combined.to_sql('tickets', conn, if_exists='replace', index=False)
        except Exception:
            # Catch all errors (missing table, etc) and just create/replace
            df.to_sql('tickets', conn, if_exists='replace', index=False)
    conn.close()
 
def fetch_all_tickets():
    global sync_state
    sync_state["is_syncing"] = True
    try:
        url = f"https://{SUBDOMAIN}.zendesk.com/api/v2/tickets.json"
        tickets = []
       
        while url:
            response = requests.get(url, auth=get_zendesk_headers())
            if response.status_code == 200:
                data = response.json()
                new_batch = data.get('tickets', [])
                tickets.extend(new_batch)
               
                # Save batch immediately for live progress
                _save_tickets_to_db(new_batch, replace=(url == f"https://{SUBDOMAIN}.zendesk.com/api/v2/tickets.json"))
               
                url = data.get('next_page')
            elif response.status_code == 429:
                retry_after = int(response.headers.get("Retry-After", 30))
                print(f"Rate limited! Waiting {retry_after} seconds...")
                import time
                time.sleep(retry_after)
                continue
            else:
                print(f"Error fetching tickets: {response.status_code}")
                break
               
        return tickets
    finally:
        sync_state["is_syncing"] = False
 
def fetch_tickets_by_date(start_date, end_date):
    global sync_state
    sync_state["is_syncing"] = True
    try:
        # Search API: type:ticket created>=start_date created<=end_date
        query = f"type:ticket created>={start_date} created<={end_date}"
        url = f"https://{SUBDOMAIN}.zendesk.com/api/v2/search.json?query={query}"
        tickets = []
       
        while url:
            response = requests.get(url, auth=get_zendesk_headers())
            if response.status_code == 200:
                data = response.json()
                new_batch = data.get('results', [])
                tickets.extend(new_batch)
               
                # Save batch immediately for live progress
                _save_tickets_to_db(new_batch, replace=False)
               
                url = data.get('next_page')
            else:
                print(f"Error fetching tickets by date: {response.status_code}")
                break
               
        return tickets
    finally:
        sync_state["is_syncing"] = False
 
def fetch_incremental_tickets():
    global sync_state
    sync_state["is_syncing"] = True
    try:
        # 1. Get the latest updated_at from DB
        start_time = 0
        if os.path.exists(DB_FILE):
            try:
                conn = sqlite3.connect(DB_FILE)
                # Find the most recently updated ticket's timestamp
                res = pd.read_sql('SELECT MAX(updated_at) as last_update FROM tickets', conn)
                conn.close()
                if not res.empty and res.iloc[0]['last_update']:
                    last_update_str = res.iloc[0]['last_update']
                    dt = pd.to_datetime(last_update_str)
                    start_time = int(dt.timestamp())
            except:
                start_time = 0
 
        # 2. Call Incremental API
        url = f"https://{SUBDOMAIN}.zendesk.com/api/v2/incremental/tickets.json?start_time={start_time}"
        tickets = []
       
        while url:
            response = requests.get(url, auth=get_zendesk_headers())
            if response.status_code == 200:
                data = response.json()
                new_batch = data.get('tickets', [])
                tickets.extend(new_batch)
               
                # Save batch immediately
                _save_tickets_to_db(new_batch, replace=False)
               
                if data.get('end_of_stream'):
                    url = None
                else:
                    url = data.get('next_page')
            elif response.status_code == 429:
                retry_after = int(response.headers.get("Retry-After", 30))
                print(f"Rate limited! Waiting {retry_after} seconds...")
                import time
                time.sleep(retry_after)
                continue
            else:
                print(f"Error in incremental fetch: {response.status_code}")
                break
               
        return tickets
    finally:
        sync_state["is_syncing"] = False
 
def get_sync_status():
    global sync_state
    count = 0
    if os.path.exists(DB_FILE):
        try:
            conn = sqlite3.connect(DB_FILE)
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='tickets'")
            if cursor.fetchone():
                cursor.execute("SELECT COUNT(*) FROM tickets")
                count = cursor.fetchone()[0]
            conn.close()
        except:
            pass
    return {"is_syncing": sync_state["is_syncing"], "tickets_count": count}
 
def clear_local_db():
    if os.path.exists(DB_FILE):
        try:
            conn = sqlite3.connect(DB_FILE)
            cursor = conn.cursor()
            # Drop the table to completely clear it
            cursor.execute("DROP TABLE IF EXISTS tickets")
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"Error clearing DB: {e}")
            return False
    return True
 
def load_cached_tickets():
    if os.path.exists(DB_FILE):
        try:
            conn = sqlite3.connect(DB_FILE)
            # Check if table exists first to avoid DatabaseError
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='tickets'")
            if not cursor.fetchone():
                conn.close()
                return []
           
            df = pd.read_sql('SELECT * FROM tickets', conn)
            conn.close()
            return df.to_dict('records')
        except Exception as e:
            print(f"Error loading from DB: {e}")
            return []
   
    # Fallback to json if DB doesn't exist yet
    json_cache = os.path.join(CACHE_DIR, "tickets_cache.json")
    if os.path.exists(json_cache):
        try:
            with open(json_cache, "r", encoding='utf-8') as f:
                return json.load(f)
        except:
            return []
           
    return []


@router.get("/status")
def sync_status():
    return get_sync_status()


@router.post("/full")
def start_full_sync(background_tasks: BackgroundTasks):
    ensure_zendesk_credentials()
    ensure_not_syncing()
    sync_state["is_syncing"] = True
    background_tasks.add_task(fetch_all_tickets)
    return {"message": "Full sync started."}


@router.post("/incremental")
def start_incremental_sync(background_tasks: BackgroundTasks):
    ensure_zendesk_credentials()
    ensure_not_syncing()
    sync_state["is_syncing"] = True
    background_tasks.add_task(fetch_incremental_tickets)
    return {"message": "Incremental sync started."}


@router.post("/date-range")
def start_date_range_sync(
    background_tasks: BackgroundTasks,
    start_date: str = Query(..., description="Start date, for example 2026-01-01"),
    end_date: str = Query(..., description="End date, for example 2026-01-31"),
):
    ensure_zendesk_credentials()
    ensure_not_syncing()
    sync_state["is_syncing"] = True
    background_tasks.add_task(fetch_tickets_by_date, start_date, end_date)
    return {"message": "Date range sync started."}


@router.delete("")
def clear_synced_tickets():
    if not clear_local_db():
        raise HTTPException(status_code=500, detail="Could not clear local ticket database.")
    return get_sync_status()


# ── Comments ──────────────────────────────────────────────────────────────────

def _save_comments_to_db(rows):
    """Upsert a list of comment dicts into the comments table."""
    if not rows:
        return
    if not os.path.exists(CACHE_DIR):
        os.makedirs(CACHE_DIR)
    df = pd.DataFrame(rows)
    conn = sqlite3.connect(DB_FILE)
    try:
        existing_df = pd.read_sql("SELECT * FROM comments", conn)
        combined = pd.concat([df, existing_df]).drop_duplicates(subset=["comment_id"], keep="first")
        combined.to_sql("comments", conn, if_exists="replace", index=False)
    except Exception:
        df.to_sql("comments", conn, if_exists="replace", index=False)
    conn.close()


def fetch_comments_for_all_tickets():
    """Fetch comments for every ticket stored in the DB and save them."""
    import time
    sync_state["comments_syncing"] = True
    try:
        if not os.path.exists(DB_FILE):
            print("No ticket DB found — run a ticket sync first.")
            return
        conn = sqlite3.connect(DB_FILE)
        try:
            ticket_ids = pd.read_sql("SELECT id FROM tickets", conn)["id"].tolist()
        except Exception:
            ticket_ids = []
        conn.close()

        print(f"Fetching comments for {len(ticket_ids)} tickets...")
        batch = []
        for i, ticket_id in enumerate(ticket_ids):
            tid = normalize_zendesk_id(ticket_id)
            url = f"https://{SUBDOMAIN}.zendesk.com/api/v2/tickets/{tid}/comments.json"
            while url:
                resp = requests.get(url, auth=get_zendesk_headers())
                if resp.status_code == 429:
                    wait = int(resp.headers.get("Retry-After", 30))
                    print(f"Rate limited — waiting {wait}s")
                    time.sleep(wait)
                    continue
                if resp.status_code != 200:
                    print(f"Failed for ticket {tid}: {resp.status_code}")
                    break
                data = resp.json()
                for c in data.get("comments", []):
                    batch.append({
                        "ticket_id": tid,
                        "comment_id": str(c.get("id", "")),
                        "author_id": str(c.get("author_id", "")),
                        "body": c.get("body", ""),
                        "plain_body": c.get("plain_body", ""),
                        "public": c.get("public"),
                        "created_at": c.get("created_at", ""),
                        "channel": (c.get("via") or {}).get("channel", ""),
                    })
                url = data.get("next_page")
                time.sleep(0.1)

            # Flush every 100 tickets
            if len(batch) >= 500:
                _save_comments_to_db(batch)
                batch = []

            if (i + 1) % 50 == 0:
                print(f"  Processed {i + 1}/{len(ticket_ids)} tickets")
                time.sleep(0.5)

        if batch:
            _save_comments_to_db(batch)
        print("Comment sync complete.")
    finally:
        sync_state["comments_syncing"] = False


def load_comments_for_tickets(ticket_ids):
    """Return a dict of {ticket_id: first_comment_body} from the comments table."""
    if not os.path.exists(DB_FILE):
        return {}
    try:
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='comments'")
        if not cursor.fetchone():
            conn.close()
            return {}
        ids_str = ",".join([f"'{normalize_zendesk_id(t)}'" for t in ticket_ids if t])
        if not ids_str:
            conn.close()
            return {}
        df = pd.read_sql(
            f"SELECT ticket_id, plain_body, body, created_at FROM comments "
            f"WHERE ticket_id IN ({ids_str}) ORDER BY created_at ASC",
            conn,
        )
        conn.close()
        # Keep only the first comment per ticket (the opening message)
        first = df.drop_duplicates(subset=["ticket_id"], keep="first")
        return {
            str(row["ticket_id"]): row["plain_body"] or row["body"]
            for _, row in first.iterrows()
        }
    except Exception as e:
        print(f"Error loading comments: {e}")
        return {}


@router.get("/comments/status")
def comments_sync_status():
    count = 0
    if os.path.exists(DB_FILE):
        try:
            conn = sqlite3.connect(DB_FILE)
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='comments'")
            if cursor.fetchone():
                cursor.execute("SELECT COUNT(*) FROM comments")
                count = cursor.fetchone()[0]
            conn.close()
        except Exception:
            pass
    return {"comments_syncing": sync_state["comments_syncing"], "comments_count": count}


@router.post("/comments")
def start_comments_sync(background_tasks: BackgroundTasks):
    ensure_zendesk_credentials()
    if sync_state["comments_syncing"]:
        raise HTTPException(status_code=409, detail="Comment sync already running.")
    background_tasks.add_task(fetch_comments_for_all_tickets)
    return {"message": "Comment sync started. This may take a while for large ticket sets."}
