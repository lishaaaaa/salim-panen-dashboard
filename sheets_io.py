import os
import json
import gspread
from dotenv import load_dotenv

# Load .env saat run lokal
load_dotenv()


def _get_env(name, default=None, required=False):
    value = os.getenv(name, default)
    if required and not value:
        raise RuntimeError(f"Missing required env var: {name}")
    return value


def get_gspread_client():
    """
    Inisialisasi client gspread dari env.

    Bisa pakai salah satu:
    - GOOGLE_CREDENTIALS_JSON      -> isi JSON dalam bentuk string (dipakai nanti di Vercel)
    - GOOGLE_CREDENTIALS_JSON_PATH -> path file JSON lokal (dipakai di laptop)
    """
    creds_json = os.getenv("GOOGLE_CREDENTIALS_JSON")
    creds_path = os.getenv("GOOGLE_CREDENTIALS_JSON_PATH")

    # Mode 1: JSON langsung dari env (untuk Vercel nanti)
    if creds_json:
        try:
            info = json.loads(creds_json)
        except json.JSONDecodeError:
            raise RuntimeError("GOOGLE_CREDENTIALS_JSON is not valid JSON")
        return gspread.service_account_from_dict(info)

    # Mode 2: baca dari file lokal (INI yang kamu pakai sekarang)
    if creds_path:
        if not os.path.exists(creds_path):
            raise RuntimeError(f"Credentials file not found: {creds_path}")
        with open(creds_path, "r", encoding="utf-8") as f:
            info = json.load(f)
        return gspread.service_account_from_dict(info)

    raise RuntimeError(
        "Please set either GOOGLE_CREDENTIALS_JSON or GOOGLE_CREDENTIALS_JSON_PATH"
    )


def get_worksheet():
    """Ambil worksheet sesuai SHEET_ID dan SHEET_TAB."""
    client = get_gspread_client()
    sheet_id = _get_env("SHEET_ID", required=True)
    tab_name = _get_env("SHEET_TAB", required=True)
    sh = client.open_by_key(sheet_id)
    ws = sh.worksheet(tab_name)
    return ws


def get_all_rows():
    """
    Ambil semua baris sebagai list of dict:
    [{header1: val1, header2: val2, ...}, ...]
    """
    ws = get_worksheet()
    records = ws.get_all_records()
    return records


def get_unique_dates():
    """
    Ambil daftar tanggal unik dari kolom COL_TANGGAL, urut terbaru ke awal.
    """
    col_tanggal = _get_env("COL_TANGGAL", required=True)
    rows = get_all_rows()
    seen = set()
    dates = []
    for row in rows:
        val = str(row.get(col_tanggal, "")).strip()
        if val and val not in seen:
            seen.add(val)
            dates.append(val)

    # Asumsi data baru di bawah → kita reverse biar yang terbaru di depan
    dates.reverse()
    return dates


def filter_rows_by_date(selected_date):
    """
    Ambil baris-baris untuk tanggal tertentu.
    """
    col_tanggal = _get_env("COL_TANGGAL", required=True)
    rows = get_all_rows()
    if not selected_date:
        return rows
    return [
        row
        for row in rows
        if str(row.get(col_tanggal, "")).strip() == str(selected_date).strip()
    ]
