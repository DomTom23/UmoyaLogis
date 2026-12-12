# Buduje (albo odswieza) lokalna baze kodow pocztowych ze wspolrzednymi (GeoNames) dla krajow z map.
# Uzycie (w folderze projektu):  .\deploy\update_postal_codes.ps1
# Wymaga dzialajacego kontenera "umoyalogis" i dostepu do internetu (download.geonames.org). Trwa 1-3 minuty.
# Dotychczasowa baza zostaje podmieniona dopiero po przejsciu kontroli (kody kontrolne: Dortmund, Berlin, Warszawa...).
$ErrorActionPreference = "Continue"
Write-Host "==> Pobieram i sprawdzam kody pocztowe (GeoNames)" -ForegroundColor Cyan
cmd /c "docker compose exec -T app python scripts/build_postal_db.py 2>&1"
if ($LASTEXITCODE -ne 0) {
    Write-Host "BLAD: baza nie zostala zaktualizowana (patrz komunikaty powyzej)." -ForegroundColor Red
    exit 1
}
Write-Host "==> Stan bazy" -ForegroundColor Cyan
cmd /c "docker compose exec -T app python -c ""from ltl.postal import PostalDB; s = PostalDB().stats(); print('kodow:', s['total'], '| zbudowana:', s['built']); print(s['countries'])"" 2>&1"
Write-Host "Lista odrzuconych wpisow: data\postal_codes_rejected.csv" -ForegroundColor Green
