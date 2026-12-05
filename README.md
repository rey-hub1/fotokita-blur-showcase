# FotoKita Blur

Aplikasi kamera lokal untuk mengambil beberapa foto beruntun saat subjek diam sejenak. Efeknya mencakup blur, bingkai foto, flash, dan suara shutter. Ada perekaman opsional, tema bingkai, dan deteksi gestur tangan.

## Menjalankan

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python fotokita_blur.py
```

Pilih kamera jika diminta. Pada layar setup, tekan `g` untuk gestur, `t` untuk memilih tema, `v` untuk rekam otomatis, lalu Enter untuk mulai. Tekan `r` untuk mengaktifkan atau mematikan rekaman dan `q` untuk keluar.

MediaPipe mengunduh model saat dipakai untuk pertama kali. FFmpeg diperlukan untuk menyertakan audio di hasil rekaman. Kalau ingin musik latar, taruh file audio yang boleh kamu gunakan dengan nama `lagu.mp3` di folder proyek. File rekaman disimpan lokal di `rekaman/`.

## Tampilan

![Tampilan FotoKita Blur 1](screenshots/tampilan-1.webp)

![Tampilan FotoKita Blur 2](screenshots/tampilan-2.webp)
