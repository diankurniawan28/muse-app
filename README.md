# muse-app

Runner otomatisasi akun Muse (browser headless di GitHub Actions, IP US).
State browser + session disimpan terenkripsi (AES-256, PBKDF2) di `state.bin`;
passphrase hanya ada di Actions secret `MUSE_PASS`.
