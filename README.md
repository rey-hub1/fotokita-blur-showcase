# FotoKita Blur

Aplikasi kamera lokal untuk mengambil beberapa foto beruntun saat subjek diam sejenak. Efeknya mencakup blur, bingkai foto, flash, dan suara shutter. Ada perekaman opsional, tema bingkai, dan deteksi gestur tangan.

## Menjalankan

Siapkan Python 3 dan kamera. Dari root repo, buat virtual environment lalu pasang dependensi.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python fotokita_blur.py
```

Di Windows PowerShell, aktifkan virtual environment dengan `.\.venv\Scripts\Activate.ps1`. Kalau kamera gagal dibuka, cek izin kamera untuk terminal atau aplikasi yang menjalankan Python.

## Kontrol

Pilih kamera jika diminta. Pada layar pengaturan, tekan `g` untuk gestur tangan, `e` untuk emoji gestur, `t` untuk tema bingkai, atau `v` untuk rekam otomatis. Tekan Enter untuk mulai. Saat aplikasi berjalan, `r` mengaktifkan atau mematikan rekaman, dan `q` atau Esc menutup aplikasi.

MediaPipe mengunduh model saat dipakai untuk pertama kali. FFmpeg diperlukan untuk menyertakan audio di hasil rekaman. Kalau ingin musik latar, taruh file audio yang boleh kamu gunakan dengan nama `lagu.mp3` di folder proyek. File rekaman disimpan lokal di `rekaman/`.

## Tampilan

![Tampilan FotoKita Blur 1](screenshots/tampilan-1.webp)

![Tampilan FotoKita Blur 2](screenshots/tampilan-2.webp)

## Lisensi

Kode sumber proyek ini memakai [lisensi MIT](LICENSE). Model MediaPipe yang diunduh oleh aplikasi mengikuti lisensi dari penyedianya.
