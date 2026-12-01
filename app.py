from flask import Flask, render_template, request, jsonify
import mysql.connector
from datetime import datetime
import random

app = Flask(__name__)

# Konfigurasi koneksi ke MySQL XAMPP
db_config = {
    'host': 'localhost',
    'user': 'root',
    'password': '',
    'database': 'db_reservasi_hotel'
}

def get_db():
    return mysql.connector.connect(**db_config)

# Halaman Utama Web
@app.route('/')
def index():
    return render_template('index.html')

# 1. Ambil Semua Data Awal (Tipe Kamar, Kamar, Reservasi)
@app.route('/api/initial_data', methods=['GET'])
def get_initial_data():
    conn = get_db()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("SELECT * FROM Tipe_Kamar ORDER BY harga_per_malam ASC")
    tipe_kamar = cursor.fetchall()

    cursor.execute("""
        SELECT k.*, t.nama_tipe, t.harga_per_malam, t.kapasitas, t.fasilitas 
        FROM Kamar k 
        JOIN Tipe_Kamar t ON k.id_tipe = t.id_tipe 
        ORDER BY k.lantai ASC, k.no_kamar ASC
    """)
    kamar = cursor.fetchall()

    cursor.execute("""
        SELECT r.*, tm.nama_lengkap, tm.nik_paspor, tm.no_telepon, t.nama_tipe, t.harga_per_malam,
               p.id_pembayaran, p.metode_bayar, p.jumlah_bayar, p.status_bayar, p.tgl_bayar
        FROM Reservasi r
        JOIN Tamu tm ON r.id_tamu = tm.id_tamu
        JOIN Kamar k ON r.no_kamar = k.no_kamar
        JOIN Tipe_Kamar t ON k.id_tipe = t.id_tipe
        LEFT JOIN Pembayaran p ON r.id_reservasi = p.id_reservasi
        ORDER BY r.tgl_pesan DESC
    """)
    reservasi = cursor.fetchall()

    # Konversi objek date/datetime & Decimal agar bisa dikirim sebagai JSON
    for row in tipe_kamar:
        row['harga_per_malam'] = float(row['harga_per_malam'])
    for row in kamar:
        row['harga_per_malam'] = float(row['harga_per_malam'])
    for row in reservasi:
        row['harga_per_malam'] = float(row['harga_per_malam'])
        row['total_biaya'] = float(row['total_biaya'])
        if row['jumlah_bayar']:
            row['jumlah_bayar'] = float(row['jumlah_bayar'])
        row['tgl_checkin'] = str(row['tgl_checkin'])
        row['tgl_checkout'] = str(row['tgl_checkout'])
        row['tgl_pesan'] = str(row['tgl_pesan'])
        if row['tgl_bayar']:
            row['tgl_bayar'] = str(row['tgl_bayar'])

    cursor.close()
    conn.close()
    return jsonify({'status': 'success', 'tipe_kamar': tipe_kamar, 'kamar': kamar, 'reservasi': reservasi})

# 2. Cek Ketersediaan Kamar (Query Anti-Double Booking)
@app.route('/api/cek_kamar', methods=['GET'])
def cek_kamar():
    checkin = request.args.get('checkin')
    checkout = request.args.get('checkout')

    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    query = """
        SELECT k.no_kamar, k.lantai, k.status_kamar, t.id_tipe, t.nama_tipe, t.harga_per_malam, t.kapasitas, t.fasilitas
        FROM Kamar k
        JOIN Tipe_Kamar t ON k.id_tipe = t.id_tipe
        WHERE k.status_kamar != 'Perbaikan'
        AND k.no_kamar NOT IN (
            SELECT r.no_kamar
            FROM Reservasi r
            WHERE r.status_reservasi IN ('Booking', 'Check-In')
            AND r.tgl_checkin < %s
            AND r.tgl_checkout > %s
        )
        ORDER BY k.no_kamar ASC
    """
    cursor.execute(query, (checkout, checkin))
    available = cursor.fetchall()
    for row in available:
        row['harga_per_malam'] = float(row['harga_per_malam'])

    cursor.close()
    conn.close()
    return jsonify({'status': 'success', 'data': available})

# 3. Login Petugas (Autentikasi dari Tabel Petugas)
@app.route('/api/login_petugas', methods=['POST'])
def login_petugas():
    data = request.json
    username = data.get('username', '').strip()

    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM Petugas WHERE username = %s OR id_petugas = %s LIMIT 1", (username, username))
    petugas = cursor.fetchone()
    cursor.close()
    conn.close()

    if petugas:
        return jsonify({'status': 'success', 'petugas': petugas})
    return jsonify({'status': 'error', 'message': 'Username atau ID Petugas tidak ditemukan! (Gunakan: siti_admin atau PTG01)'})

# 4. Buat Reservasi Baru (Insert Tamu & Reservasi + Update Kamar)
@app.route('/api/buat_reservasi', methods=['POST'])
def buat_reservasi():
    data = request.json
    conn = get_db()
    cursor = conn.cursor(dictionary=True)

    # Validasi anti-double booking
    cursor.execute("""
        SELECT id_reservasi FROM Reservasi 
        WHERE no_kamar = %s AND status_reservasi IN ('Booking', 'Check-In')
        AND tgl_checkin < %s AND tgl_checkout > %s
    """, (data['no_kamar'], data['tgl_checkout'], data['tgl_checkin']))
    if cursor.fetchone():
        cursor.close()
        conn.close()
        return jsonify({'status': 'error', 'message': f"Maaf, Kamar {data['no_kamar']} sudah terisi pada tanggal tersebut!"})

    # Cek apakah tamu sudah pernah terdaftar berdasarkan NIK
    cursor.execute("SELECT id_tamu FROM Tamu WHERE nik_paspor = %s LIMIT 1", (data['nik_paspor'],))
    existing_tamu = cursor.fetchone()
    if existing_tamu:
        id_tamu = existing_tamu['id_tamu']
    else:
        id_tamu = f"TM{random.randint(100, 999)}"
        cursor.execute(
            "INSERT INTO Tamu VALUES (%s, %s, %s, %s, %s, %s)",
            (id_tamu, data['nama_lengkap'], data['nik_paspor'], data['no_telepon'], data.get('email', '-'), data.get('alamat', '-'))
        )

    id_reservasi = f"RSV{datetime.now().strftime('%y%m')}{random.randint(100, 999)}"
    cursor.execute("""
        INSERT INTO Reservasi (id_reservasi, id_tamu, no_kamar, id_petugas, tgl_checkin, tgl_checkout, total_biaya, status_reservasi)
        VALUES (%s, %s, %s, %s, %s, %s, %s, 'Booking')
    """, (id_reservasi, id_tamu, data['no_kamar'], data.get('id_petugas', 'PTG01'), data['tgl_checkin'], data['tgl_checkout'], data['total_biaya']))

    cursor.execute("UPDATE Kamar SET status_kamar = 'Dipesan' WHERE no_kamar = %s", (data['no_kamar'],))
    conn.commit()
    cursor.close()
    conn.close()
    return jsonify({'status': 'success', 'id_reservasi': id_reservasi})

# 5. Update Status Check-In / Check-Out
@app.route('/api/update_status_reservasi', methods=['POST'])
def update_status_reservasi():
    data = request.json
    status = data['status_reservasi']
    status_kamar = 'Terisi' if status == 'Check-In' else ('Tersedia' if status in ['Check-Out', 'Batal'] else 'Dipesan')

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE Reservasi SET status_reservasi = %s WHERE id_reservasi = %s", (status, data['id_reservasi']))
    cursor.execute("UPDATE Kamar SET status_kamar = %s WHERE no_kamar = %s", (status_kamar, data['no_kamar']))
    conn.commit()
    cursor.close()
    conn.close()
    return jsonify({'status': 'success'})

# 6. Proses Pembayaran & Kwitansi
@app.route('/api/proses_pembayaran', methods=['POST'])
def proses_pembayaran():
    data = request.json
    id_rsv = data['id_reservasi']
    metode = data['metode_bayar']
    jumlah = data['jumlah_bayar']
    id_byr = f"INV/{datetime.now().strftime('%Y%m%d')}/{random.randint(100, 999)}"

    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT id_pembayaran FROM Pembayaran WHERE id_reservasi = %s", (id_rsv,))
    if cursor.fetchone():
        cursor.execute("UPDATE Pembayaran SET metode_bayar = %s, jumlah_bayar = %s, status_bayar = 'Lunas', tgl_bayar = NOW() WHERE id_reservasi = %s", (metode, jumlah, id_rsv))
    else:
        cursor.execute("INSERT INTO Pembayaran (id_pembayaran, id_reservasi, metode_bayar, jumlah_bayar, status_bayar) VALUES (%s, %s, %s, %s, 'Lunas')", (id_byr, id_rsv, metode, jumlah))

    conn.commit()
    cursor.close()
    conn.close()
    return jsonify({'status': 'success', 'id_pembayaran': id_byr})

if __name__ == '__main__':
    app.run(debug=True, port=5000)