import os
from collections import defaultdict
from datetime import datetime

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session,
    jsonify,
)
from dotenv import load_dotenv

from sheets_io import get_unique_dates, filter_rows_by_date, get_all_rows

# Load .env (untuk lokal; di Vercel env diinject otomatis)
load_dotenv()

app = Flask(__name__)

# ---------- Konfigurasi dasar ----------
app.secret_key = os.getenv("SECRET_KEY", "dev-secret-key")

APP_USER = os.getenv("APP_USER", "admin")
APP_PASS = os.getenv("APP_PASS", "password")

COL_TANGGAL = os.getenv("COL_TANGGAL", "Hari Tanggal Hari ini")
COL_SEKSI = os.getenv("COL_SEKSI", "Masukkan Lokasi Seksi yang di Input")
COL_NETTO = os.getenv("COL_NETTO", "Masukkan Nilai Netto")
COL_IMAGE = os.getenv("COL_IMAGE", "Upload Foto Bukti Pengiriman")


# ---------- Helper umum ----------


def login_required(view_func):
    """Decorator simple untuk cek session login."""

    def wrapper(*args, **kwargs):
        if not session.get("logged_in"):
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)

    wrapper.__name__ = view_func.__name__
    return wrapper


def parse_date_safe(s: str):
    """
    Coba parse string tanggal dengan beberapa format umum.
    Termasuk format MM/DD/YYYY yang dipakai di Sheet.
    """
    s = (s or "").strip()
    if not s:
        return None

    for fmt in ("%m/%d/%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def to_embed_url(url: str) -> str:
    """
    Konversi link Google Drive menjadi URL preview (untuk iframe).
    Support:
      - https://drive.google.com/open?id=FILE_ID
      - https://drive.google.com/file/d/FILE_ID/view
    """
    url = (url or "").strip()
    if "drive.google.com" in url:
        file_id = None
        if "open?id=" in url:
            file_id = url.split("open?id=")[1].split("&")[0]
        elif "/file/d/" in url:
            file_id = url.split("/file/d/")[1].split("/")[0]

        if file_id:
            return f"https://drive.google.com/file/d/{file_id}/preview"
        return url
    return url


def get_image_url_from_row(row: dict) -> str:
    """
    Ambil URL gambar dari row.
    1) Coba pakai COL_IMAGE persis dari ENV
    2) Kalau kosong, cari key yang mengandung 'upload foto' / 'bukti pengiriman'
    """
    value = str(row.get(COL_IMAGE, "")).strip()
    if value:
        return value

    for k, v in row.items():
        k_norm = k.lower().strip()
        if "upload foto" in k_norm or "bukti pengiriman" in k_norm:
            return str(v).strip()

    return ""


def slugify_section(name: str) -> str:
    """
    Bikin slug aman untuk dipakai sebagai id HTML (chart).
    Contoh: 'Seksi A III' -> 'seksi_a_iii'
    """
    name = (name or "").strip().lower()
    for ch in [" ", "/", "\\", ".", ",", "-"]:
        name = name.replace(ch, "_")
    return name


def compute_section_series(all_rows, month_selected, year_for_month, year_for_yearly):
    """
    Hitung seri grafik per seksi.

    - all_rows: semua baris dari Sheet
    - month_selected: bulan (1-12) untuk grafik bulanan
    - year_for_month: tahun untuk grafik bulanan
    - year_for_yearly: tahun untuk grafik tahunan

    Output:
      sections_info: list dict {name, slug, monthly_values, yearly_values}
      monthly_labels: label x-axis untuk grafik bulanan (tanggal di bulan tsb)
      yearly_labels: label x-axis untuk grafik tahunan (Jan..Dec)
    """
    # --- Kumpulkan semua (dt, section, netto) ---
    records = []
    all_years = set()
    all_months = set()
    sections_set = set()

    for row in all_rows:
        date_str = str(row.get(COL_TANGGAL, "")).strip()
        section = str(row.get(COL_SEKSI, "")).strip()
        netto_str = str(row.get(COL_NETTO, "")).strip()

        if not date_str or not section or not netto_str:
            continue

        dt = parse_date_safe(date_str)
        if not dt:
            continue

        try:
            netto_value = float(netto_str.replace(",", "."))
        except ValueError:
            continue

        records.append((dt, section, netto_value))
        all_years.add(dt.year)
        all_months.add(dt.month)
        sections_set.add(section)

    # kalau tidak ada data, return kosong
    if not records:
        return [], [], [], sorted(all_years), sorted(all_months)

    # --- Tentukan default dropdown kalau belum ada ---
    if year_for_month is None:
        year_for_month = max(all_years)
    if year_for_yearly is None:
        year_for_yearly = max(all_years)
    if month_selected is None:
        # pakai bulan terbaru yang ada datanya
        month_selected = max(all_months)

    # --- Siapkan label bulanan (tanggal-tanggal dalam bulan tsb yang ada data) ---
    dates_in_month = sorted(
        {dt for (dt, _, _) in records if dt.year == year_for_month and dt.month == month_selected}
    )
    monthly_labels = [dt.strftime("%Y-%m-%d") for dt in dates_in_month]

    # --- Siapkan label tahunan (Jan..Dec, hanya untuk year_for_yearly) ---
    yearly_labels = [f"{year_for_yearly}-{m:02d}" for m in range(1, 12 + 1)]

    # --- Hitung mapping per seksi ---
    # bulanan: (section, date) -> total netto
    monthly_map = defaultdict(float)
    # tahunan: (section, month) -> total netto
    yearly_map = defaultdict(float)

    for dt, section, netto in records:
        # bulanan
        if dt.year == year_for_month and dt.month == month_selected:
            monthly_map[(section, dt.date())] += netto

        # tahunan
        if dt.year == year_for_yearly:
            yearly_map[(section, dt.month)] += netto

    # --- Susun data per seksi ---
    sections_info = []
    for section in sorted(sections_set):
        slug = slugify_section(section)

        # values bulanan
        monthly_values = []
        for dt in dates_in_month:
            monthly_values.append(monthly_map.get((section, dt.date()), 0))

        # values tahunan
        yearly_values = []
        for m in range(1, 12 + 1):
            yearly_values.append(yearly_map.get((section, m), 0))

        sections_info.append(
            {
                "name": section,
                "slug": slug,
                "monthly_values": monthly_values,
                "yearly_values": yearly_values,
            }
        )

    return (
        sections_info,
        monthly_labels,
        yearly_labels,
        sorted(all_years),
        sorted(all_months),
    )


# ---------- Routes diagnosis ----------


@app.route("/health")
def health():
    return jsonify({"ok": True})


@app.route("/diag_env")
def diag_env():
    data = {
        "APP_USER_set": bool(APP_USER),
        "SHEET_ID": os.getenv("SHEET_ID"),
        "SHEET_TAB": os.getenv("SHEET_TAB"),
        "COL_TANGGAL": COL_TANGGAL,
        "COL_SEKSI": COL_SEKSI,
        "COL_NETTO": COL_NETTO,
        "COL_IMAGE": COL_IMAGE,
        "GOOGLE_CREDENTIALS_JSON": bool(os.getenv("GOOGLE_CREDENTIALS_JSON")),
        "GOOGLE_CREDENTIALS_JSON_PATH": os.getenv("GOOGLE_CREDENTIALS_JSON_PATH"),
    }
    return jsonify(data)


@app.route("/diag_sheets")
def diag_sheets():
    try:
        rows = get_all_rows()
        return jsonify({"ok": True, "total_rows": len(rows), "sample": rows[:3]})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ---------- Routes utama ----------


@app.route("/")
def home():
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        if username == APP_USER and password == APP_PASS:
            session["logged_in"] = True
            return redirect(url_for("dashboard"))
        else:
            error = "Username atau password salah."
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    # tanggal yg dipilih (query ?date=.. -> untuk tabel & gambar)
    selected_date = request.args.get("date", "", type=str)

    # dropdown untuk grafik
    q_month = request.args.get("month", type=int)
    q_year_month = request.args.get("year_month", type=int)
    q_year_yearly = request.args.get("year_yearly", type=int)

    # semua tanggal unik untuk dropdown tabel
    date_options = get_unique_dates()
    if not selected_date and date_options:
        selected_date = date_options[0]

    # baris untuk tanggal ini (tabel + foto)
    rows = filter_rows_by_date(selected_date)

    # semua baris (untuk grafik per seksi)
    all_rows = get_all_rows()
    (
        sections_info,
        monthly_labels,
        yearly_labels,
        available_years,
        available_months,
    ) = compute_section_series(
        all_rows,
        month_selected=q_month,
        year_for_month=q_year_month,
        year_for_yearly=q_year_yearly,
    )

    # nilai akhir dropdown setelah compute_section_series
    month_selected = (
        q_month if q_month is not None else (available_months[-1] if available_months else 1)
    )
    year_for_month = (
        q_year_month if q_year_month is not None else (available_years[-1] if available_years else 2025)
    )
    year_for_yearly = (
        q_year_yearly if q_year_yearly is not None else (available_years[-1] if available_years else 2025)
    )

    # siapkan data gambar untuk tanggal terpilih
    image_items = []
    for idx, row in enumerate(rows):
        raw_url = get_image_url_from_row(row)
        if not raw_url or "http" not in raw_url:
            continue

        label = row.get("Nama") or row.get("Name") or f"Data {idx + 1}"
        embed_url = to_embed_url(raw_url)

        image_items.append(
            {
                "url": raw_url,
                "embed_url": embed_url,
                "label": label,
            }
        )

    return render_template(
        "dashboard.html",
        # tabel
        date_options=date_options,
        selected_date=selected_date,
        rows=rows,
        col_tanggal=COL_TANGGAL,
        col_seksi=COL_SEKSI,
        col_netto=COL_NETTO,
        col_image=COL_IMAGE,
        image_items=image_items,
        # grafik per seksi
        sections_info=sections_info,
        monthly_labels=monthly_labels,
        yearly_labels=yearly_labels,
        available_years=available_years,
        available_months=available_months,
        month_selected=month_selected,
        year_for_month=year_for_month,
        year_for_yearly=year_for_yearly,
    )


if __name__ == "__main__":
    app.run(debug=True)
