import os
import time
from http.client import responses

import pandas as pd
import requests
import base64
import json
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import config
from typing import Dict, Any, List


def get_token() -> str:
    auth_url = "https://accounts.spotify.com/api/token"

    client_id = config.SPOTIFY_CLIENT_ID
    client_secret = config.SPOTIFY_CLIENT_SECRET

    if not client_id or not client_secret:
        raise ValueError("Spotif)y client ID or secret is not set in environment variables.")

    client_credentials = f"{client_id}:{client_secret}"
    client_credentials_b64 = base64.b64encode(client_credentials.encode()).decode()

    headers = {
        "Authorization": f"Basic {client_credentials_b64}"
    }

    auth_data = {
        "grant_type": "client_credentials"
    }

    response = requests.post(auth_url, headers=headers, data=auth_data)

    if response.status_code != 200:
        print(f"Spotify authentication failed with status code {response.status_code}")
        print(response.json())
        raise Exception(f"Spotify authentication failed!")

    response_data = response.json()
    access_token = response_data.get("access_token")

    return access_token


def api_call(token: str, url: str, params: Dict = None) -> Dict:
    headers = {"Authorization": f"Bearer {token}"}
    response = requests.get(url, headers=headers, params=params)

    if response.status_code != 200:
        print(f"Spotify API call failed with status code {response.status_code}")
        return {}

    return response.json()


def get_new_releases(token: str) -> List[Dict]:
    all_new_releases = []
    offset = 0
    limit = 50

    base_url = "https://api.spotify.com/v1/browse/new-releases"

    while True:
        params = {'limit': limit, 'offset': offset, 'locale': 'en-US'}
        data = api_call(token, base_url, params=params)

        if not data or data['albums'].get('items') is None or len(data['albums']['items']) == 0:
            break

        items = data['albums']['items']
        all_new_releases.extend(items)

        if len(items) < limit:
            break

        offset += limit
        time.sleep(0.50)

    return all_new_releases


def extract_dim_album(album_list: List[Dict]) -> pd.DataFrame:
    df = pd.json_normalize(album_list)

    columns_to_keep = {
        "id": "album_key",
        "name": "album_name",
        "release_date": "release_date",
        "release_date_precision": "release_date_precision",
        "external_urls.spotify": "spotify_url",
        "total_tracks": "total_tracks"
    }

    existing_cols = [col for col in columns_to_keep.keys() if col in df.columns]
    df_dim_final = df[existing_cols].rename(columns={col: columns_to_keep[col] for col in existing_cols})

    return df_dim_final.drop_duplicates(subset=["album_key"])


def get_album_tracks(token: str, album_id: str) -> List[Dict]:
    all_tracks = []
    offset = 0
    limit = 50
    base_url = f"https://api.spotify.com/v1/albums/{album_id}/tracks"

    while True:
        params = {'limit': limit, 'offset': offset}
        data = api_call(token, base_url, params=params)

        if not data or not data.get('items'):
            break

        items = data['items']

        for track in items:
            track['album_id'] = album_id
        all_tracks.extend(items)

        if len(items) < limit or not data.get('next'):
            break

        offset += limit
        time.sleep(0.50)

    return all_tracks


def get_batch_details(token: str, ids: List[str], endpoint: str) -> List[Dict]:
    all_details = []
    batch_size = 100 if endpoint == 'audio-features' else 50

    for i in range(0, len(ids), batch_size):
        batch_ids = [id_ for id_ in ids[i:min(i + batch_size, len(ids))] if id_]
        if not batch_ids:
            continue

        print("Fetched 50")
        url = f"https://api.spotify.com/v1/{endpoint}"

        params = {'ids': ",".join(batch_ids)}

        data = api_call(token, url, params=params)
        if data:
            all_details.extend(data.get(f"{endpoint}"))

        time.sleep(0.50)

    return all_details


def transform_track_details(track_details_json: List[Dict]) -> pd.DataFrame:
    transformed_data = []

    for track in track_details_json:
        if not track:
            continue

        album_key = None
        album_object = track.get('album')
        if album_object and isinstance(album_object, dict):
            album_key = album_object.get('id')

        clean_row = {
            "track_key": track.get('id'),
            "album_key": album_key,
            "track_name": track.get('name'),
            "track_number": track.get('track_number'),
            "duration_ms": track.get('duration_ms'),
            "is_explicit": track.get('explicit'),
            "track_popularity": track.get('popularity')
        }
        transformed_data.append(clean_row)
    df_tracks_clean = pd.DataFrame(transformed_data)

    return df_tracks_clean


def crate_fact_table(token: str, track_ids: List[str]) -> pd.DataFrame:
    track_details_json = get_batch_details(token, track_ids, "tracks")
    # audio_features_json = get_batch_details(token, track_ids, "audio_features")

    df_tracks_clean = transform_track_details(track_details_json)
    # df_features_clean = transform_audio_features(audio_features_json)

    # df_final_facts = pd.merge(df_tracks_clean, df_features_clean, on="track_key", how="left")

    df_tracks_clean = df_tracks_clean.drop_duplicates(subset=["track_key"]).reset_index(drop = True)
    return df_tracks_clean

def run_spotify_etl():
    try:
        token = get_token()
        # print(extract_dim_album(get_new_releases(token)))
        new_releases_json_list = get_new_releases(token)

        # 2. Get the list of album IDs from those objects
        all_album_ids = list(set([
            album['id'] for album in new_releases_json_list
            if album and album.get('id')
        ]))

        all_tracks_from_albums_json = []
        for album_id in all_album_ids:
            # This function gets all tracks for one album
            tracks = get_album_tracks(token, album_id)
            all_tracks_from_albums_json.extend(tracks)

        all_track_ids = list(set([
            track['id'] for track in all_tracks_from_albums_json
            if track and track.get('id')
        ]))

        fact_tracks_df = crate_fact_table(token, all_track_ids)

        fact_tracks_df.to_csv('/opt/airflow/data/spotify_fact_tracks.csv', index=False)

        # all_album_id = [album['id'] for album in get_new_releases(token)]
        # print(get_new_releases(token))
    except Exception as e:
        print(f"\n--- An error occurred ---")
        print(e)