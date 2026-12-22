#!/bin/sh
# Uruchamia API (port 8502): Symulator (/symulator) i Kalkulator (/) w React.
# Gdy nie ma jeszcze lokalnej bazy kodów pocztowych, buduje ją w tle (GeoNames; brak internetu nie przeszkadza w starcie).
POSTAL_DB="${LTL_POSTAL_DB:-$(dirname "${LTL_DB_PATH:-/data/umoyalogis.db}")/postal_codes.db}"
if [ ! -f "$POSTAL_DB" ]; then
  python scripts/build_postal_db.py --quiet > "$(dirname "$POSTAL_DB")/postal_build.log" 2>&1 &
fi
exec uvicorn api.app:app --host 0.0.0.0 --port 8502 --log-level warning
