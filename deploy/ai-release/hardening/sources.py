"""Only checksum-pinned official source archives are accepted."""
import hashlib
import io
import sys
import tarfile
import urllib.request
import zipfile

if sys.argv[1] == "sqlite":
    url = "https://www.sqlite.org/2026/sqlite-amalgamation-3550000.zip"
    with urllib.request.urlopen(url, timeout=90) as response:
        data = response.read()
    if hashlib.sha3_256(data).hexdigest() != "d1ae05ff834bde94ce8d795034d3727ea12fae09711b96703539ba580b824214":
        raise ValueError("SQLite checksum")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        archive.extract("sqlite-amalgamation-3550000/sqlite3.c")
elif sys.argv[1] == "postgres":
    url = "https://ftp.postgresql.org/pub/source/v17.12/postgresql-17.12.tar.bz2"
    with urllib.request.urlopen(url, timeout=90) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != "9cf136a703d8ee2f83465c43be4e9e8e7930c82b0bfba13be7e2537be769ac55":
        raise ValueError("PostgreSQL checksum")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:bz2") as archive:
        archive.extractall(filter="data")
else:
    raise ValueError("Unsupported source")
