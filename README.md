# Symulator Tras LTL

Streamlit + Pandas + Leaflet (własny komponent mapy). Wklejasz dane z Timocom / Trans.eu, aplikacja liczy koszty
i podpowiada najbardziej zyskowne doładunki (TOP 10).

```
pip install -r requirements-dev.txt
streamlit run app.py
pytest
```

Uruchomienie na serwerze biurowym (Docker, hasło, kopie zapasowe): [DEPLOY.md](DEPLOY.md).

| Moduł | Zawartość |
|---|---|
| `ltl/parsers.py` | parsery Regex Timocom (tabulacje) i Trans.eu (bloki), domyślne LDM/waga, "Do negocjacji" |
| `ltl/geo.py` | współrzędne kodów (zippopotam.us + cache, fallback: środek kraju), haversine × 1,3 |
| `ltl/costs.py` | koszt dnia (9 h/dzień, 56 h/tydz.), paliwo, myto |
| `ltl/routing.py` | trasy po drogach dla ciężarówek: Valhalla (`truck`, bez klucza) lub OpenRouteService (HGV, klucz), fallback: linie proste |
| `ltl/route_edit.py` | punkty pośrednie (via) i przeliczanie kosztów po edycji trasy |
| `ltl/optimizer.py` | kombinacje do 4 zleceń, kontrola LDM/tonażu w każdym punkcie, limit odchylenia |
| `ltl/mapview.py`, `ltl/map_component/` | interaktywna mapa Leaflet (komponent Streamlit): zielone = załadunek, czerwone = rozładunek; przeciągnięcie fragmentu trasy dodaje punkt pośredni, przeciągnięcie punktu przesuwa go, dwuklik usuwa |

Odchylenie = dystans trasy − dystans najdłuższego zlecenia w kombinacji.
Offline kody pocztowe są mapowane na środek kraju, więc odległości w obrębie jednego kraju są wtedy zawyżone/zaniżone.

## Trasy rzeczywiste i edycja

Wybrany wariant jest liczony silnikiem Valhalla z profilem ciężarówki (parametry zestawu w panelu bocznym;
własny serwer: zmienna `VALHALLA_URL`, OpenRouteService: `ORS_API_KEY`). Po przeciągnięciu fragmentu trasy
aplikacja wyznacza trasę ponownie przez nowy punkt i przelicza dystans pełny/pusty, czas i koszty.
Gdy silnik tras jest nieosiągalny, pokazywana jest trasa orientacyjna (linie proste × 1,3) z ostrzeżeniem.
Źródło danych (Timocom / Trans.eu) jest zawsze wykrywane automatycznie.

## Wczytywanie danych

Dane można wkleić i/lub dodać jako pliki (txt, csv, tsv, xlsx) - wiele źródeł naraz, każde w swoim
formacie (Timocom, Trans.eu, także kopia z polami w osobnych liniach). Rozpoznane zlecenia widać w edytowalnej
tabeli: popraw błędnie odczytane pola, uzupełnij ceny, dodaj lub usuń wiersze - zmiany od razu wchodzą do optymalizacji.

## Interfejs

Strona prowadzi krok po kroku: **1 Dane** (wklej / pliki / przykład, szukanie przyciskiem „Szukaj doładunków” -
bez skrótów klawiszowych) → **2 Zlecenia** (edytowalna tabela) → **3 Najlepsze doładunki** → **4 Trasa i koszty**
(mapa z edycją). Ustawienia (koszty, limity wyszukiwania, routing) są w panelu bocznym i działają od razu.

## Ranking po drogach, Szwajcaria, przeprawy, tunele

* Warianty są od razu liczone po rzeczywistych trasach (najlepsi kandydaci wg szacunku, równolegle, z cache odcinków)
  i sortowani po rzeczywistym zysku. Liczba zleceń w wariancie nie jest ograniczona - limitem jest naczepa
  (limity zestawu - domyślnie 15,6 LDM / 26 t - sprawdzane w każdym punkcie trasy); wyszukiwanie wiązkowe dokłada kolejne zlecenia.
* Szwajcaria jest omijana: próba `exclude_polygons` (własny serwer Valhalla), a gdy serwer tego nie obsługuje -
  wykrycie przejazdu i objazd przez punkty pośrednie (Lyon, Mediolan, Monachium…). Gdy się nie da, trasa jest oznaczona.
* Informacje o trasie: Eurotunel / prom przez La Manche, inne promy, płatne tunele alpejskie (Mont Blanc, Fréjus,
  Tauern, Katschberg, Arlberg, Karawanki…). Opłaty (opcjonalne, domyślnie 0) ustawia się w panelu bocznym.
  Wykrywanie opiera się na przebiegu trasy i przybliżonych współrzędnych - to ostrzeżenie, nie gwarancja.

## Baza danych

Zapisane tabele trafiają do SQLite (`data/umoyalogis.db`, katalog `data/` jest poza gitem; inną ścieżkę ustawia
zmienna `LTL_DB_PATH`). W kroku 2 można zapisać tabelę zleceń (z Twoimi poprawkami) pod własną nazwą - zapis pod
istniejącą nazwą wymaga zaznaczenia „Nadpisz”. W kroku 3 można zapisać ranking wariantów. Zapisane tabele zleceń
wczytuje i usuwa się w kroku 1 („Zapisane tabele zleceń”), rankingi ogląda i usuwa w kroku 3.

## Historia ofert, zleceniodawca, ceny szacunkowe

* **Zleceniodawca** (kolumna „Firma” z Timocom) jest odczytywany z ofert i można go poprawić w tabeli. Tabelę zleceń
  i ranking wariantów filtruje się po zleceniodawcy lub frazie (filtry zmieniają tylko widok; do szukania
  doładunków trafiają wszystkie zlecenia).
* **Historia ofert** (SQLite, tabela `offer_history`): każdy import zapisuje się automatycznie, bez duplikatów
  (ta sama oferta wklejona ponownie zwiększa licznik). W panelu „Historia ofert” są filtry (zleceniodawca, kraje,
  daty, wynik), statystyki (mediana ceny, EUR/LDM, EUR/km), edytowalne pola „cena zrealizowana”, „wynik”, „notatka”
  oraz eksport CSV.
* **Czas pracy:** 2 h na każdy załadunek i rozładunek (ustawienie w panelu bocznym).
* **Ceny szacunkowe** dla ofert bez ceny: stawka × LDM wg kraju załadunku/rozładunku (domyślnie z CH 150 EUR/LDM,
  do CH 250, do GB 300, z GB 150, z/do Europy (BE, NL, LU, DE, IT, AT, CZ, SK, FR) 200 EUR/LDM; z GB i z CH do całej Europy obowiązuje jednak stawka 150 z Anglii / ze Szwajcarii (reguły „do …” i „Europa” mają na to wyjątki GB>*, CH>*); min. przychód 500 EUR; w polu „Kraj” można podać
  kilka kodów po przecinku, a kierunek „z lub do kraju” obejmuje oba końce trasy). Oferta wchodzi do wariantów tylko, gdy cena szacunkowa
  osiąga minimum; przy kilku pasujących regułach obowiązuje najwyższa stawka. Reguły edytuje się w panelu bocznym.
* **Kabotaż:** oferty z załadunkiem i rozładunkiem w tym samym kraju są wykluczane (można wyłączyć w „Dopasowanie
  ofert do zestawu”).
* **Szukanie po kodach pocztowych** (Trans.eu nie kopiuje nazwy zleceniodawcy): pola „Kod załadunku / rozładunku”
  w tabeli zleceń i w historii oraz „Kod pocztowy w wariancie” przyjmują początek kodu z krajem lub bez
  (`DE 20, FR 77, 00-0`). Po wyborze wariantu tabela „Zlecenia w wariancie” podaje kody do wyszukania na giełdzie.
* **Krok 3 „Start pojazdu i punkty dodatkowe”:** pole „Kraj” + „Kod pocztowy startu” (między krokiem 2 a 3). Wszystkie warianty są liczone od
  tego miejsca: dojazd na pierwszy załadunek to puste kilometry w kosztach i zysku, wpływa też na kolejność punktów i
  ranking. Na mapie start to niebieska pinezka „S”, a w tabelach 🏁. Pusty kod = liczenie od pierwszego załadunku.
* **Punkty dodatkowe (obowiązkowe):** tabela pod miejscem startu (kraj, kod, opis; można dodać kilka; opcjonalnie własny ładunek: LDM, tony, cena, data odbioru i miejsce zrzutu - jedzie w każdym wariancie; zlecenia z giełdy muszą mieć załadunek w limicie dni od daty odbioru). Trasa każdego
  wariantu musi je zahaczyć: punkt trafia w najtańsze miejsce (po starcie, przed ostatnim punktem zlecenia), objazd
  wlicza się do kilometrów, kosztów i rankingu, a postój (ustawienie „Postój w punkcie dodatkowym”, domyślnie 0 h) do
  czasu pracy. Na mapie to pomarańczowa pinezka „P1”, w tabelach 📍.
* **Opis wariantu:** po wybraniu wariantu widać przebieg krok po kroku (🟢▲ załadunek, 🔴▼ rozładunek, zapełnienie
  naczepy po każdej operacji, km i godziny odcinków), a w rankingu kolumnę Cena/km (przychód / cały dystans).
* **Szwajcaria:** załadunek i rozładunek w Szwajcarii są dozwolone, omijany jest tylko tranzyt.
* **Maks. zleceń w wariancie:** domyślnie 6 (suwak w panelu bocznym).

## Format kart Trans.eu i dopasowanie ofert

* Parser rozpoznaje też kartę oferty (lokalizacja, daty, cel, daty, „waga, nadwozie, LDM”, „km, pojazdy, FTL/LTL,
  dodatki”, opis, cena, termin płatności, data i godzina publikacji). Koniec karty wyznacza znacznik publikacji, więc
  opisy typu „zał IT42031” czy „IT-20835 Muggio -- FR-42230 …” nie są mylone z lokalizacjami. Ceny w PLN/GBP/CHF są
  przeliczane na EUR (kurs PLN w panelu bocznym), ceny nierealne (np. „1 EUR”) i ceny za tonę są pomijane.
  Powtórzone oferty są scalane, kody GB bez spacji normalizowane (`OX26AA` → `OX2 6AA`), a brakujące LDM liczone
  z wymiarów palet w opisie (np. `4 pal : 120*80*143`) albo, gdy ich brak, z wagi.
* „Dopasowanie ofert do zestawu” (panel boczny): tylko oferty dopuszczające naczepę, nadwozia zestawu, ADR, winda,
  FTL. Powód wykluczenia każdej oferty widać w szczegółach pod tabelą zleceń. Położenie kodów pocztowych jest ustalane
  tylko dla ofert, które wejdą do wyszukiwania (równolegle, z paskiem postępu).
* **Okna czasowe i harmonogram** (panel boczny „Terminy i czas pracy”, krok 3 „Data i godzina wyjazdu”): parser kart
  Trans.eu czyta okna załadunku i rozładunku (godziny, zakresy „od - do”, dwie linie dat); oferta z samą datą ma okno w
  godzinach przeładunków z ustawień (domyślnie 6-18). Optymalizator dobiera KOLEJNOŚĆ punktów tak, żeby wariant mieścił
  się w oknach przy zadanej prędkości, dniu pracy 9 h (jazda + obsługa), limicie 56 h jazdy w tygodniu i odpoczynkach
  (dobowy 11 h, tygodniowy 45 h); warianty, które się nie mieszczą (także po prawdziwych trasach), odpadają. Przyjazd przed
  otwarciem okna = czekanie; dni kalendarzowe ponad dni pracy wchodzą do kosztów (można wyłączyć). Wyjazd: automatyczny
  (pojazd rusza tak, by zdążyć na początek pierwszego okna) albo z podanej daty i godziny. Tabela „krok po kroku” pokazuje
  przyjazd, okno, status (czeka / spóźnienie / odpoczynek), a ranking kolumny „Harmonogram” i „Zakończenie”. Okna można
  poprawić w tabeli zleceń (przełącznik „Pokaż szczegóły ofert”). Tolerancja spóźnienia i wyłączenie okien: w ustawieniach.
* **Duplikaty ofert** (panel boczny „Duplikaty ofert”): dwie oferty z **tymi samymi punktami** to duplikat **niezależnie od
  wagi i LDM** - gdy mają niewykluczające się daty załadunku oraz: ten sam kod pocztowy odbioru i zrzutu (nazwa
  miejscowości nie ma znaczenia) ALBO jeden koniec identyczny, a drugi z podobnym kodem (ten sam kraj, wspólne 3 pierwsze
  znaki; w GB część przed spacją) ALBO załadunek i rozładunek wypadają w tych samych punktach na mapie (promień w
  ustawieniach, domyślnie 10 km) ALBO ta sama miejscowość. Daty załadunku to okna: wykluczają się tylko rozłączne. Duplikaty łączą się
  w grupy (A~B, B~C = jedna grupa); „ostre wykrywanie” (miejscowość, okna, grupy) można wyłączyć. Z grupy zostaje oferta pasująca do
  zestawu i najlepiej płatna, pozostałe mają w tabeli powód „duplikat Tn” i nie wchodzą do wariantów.
* **Zapora w wariancie** (domyślnie 35 km): dwa zlecenia, których załadunki i rozładunki leżą w tym promieniu (przy zgodnych datach),
  nigdy nie trafiają do jednego wariantu - to prawie na pewno ten sam ładunek, który podwoiłby przychód. Dotyczy też ofert, które
  przeszły przez filtr duplikatów. Uwaga: osobne ładunki z tej samej okolicy do tej samej okolicy też się wtedy nie połączą.
* Stratne warianty (zysk ≤ 0) są ukrywane.

## Interfejs: Symulator (Streamlit) i Kalkulator (React)

Aplikacja ma dwie części, które łączą przyciski w nagłówkach (i wspólne logowanie kontami):

* **🧮 Symulator** (Streamlit, port 8501) - wyszukiwanie doładunków. Pięć zakładek: **1 · Dane**, **2 · Zlecenia**, **3 · Start i punkty**,
  **4 · Warianty i trasa** (ranking i mapa w jednym miejscu: trasa wybranego wariantu jest niebieska, pozostałe szare i podpisane numerem z tabeli)
  oraz **5 · Warianty FTL** (osobny ranking wariantów ze zleceniem FTL: typ FTL albo ponad 11,9 LDM; FTL nie dostaje cen szacunkowych). Po „Szukaj doładunków” widok sam przechodzi do zakładki Zlecenia, a przyciski „Dalej →” prowadzą do
  kolejnych etapów. Panel „Ustawienia” (koszty, szukanie, terminy, trasy) zapisuje się automatycznie w formacie ustawień konta.
  Wygląd ustawia `.streamlit/config.toml` oraz `ltl/ui.py`. Wymaga Streamlit ≥ 1.67.
* **✨ Nowy Symulator (beta)** (React, adres `/symulator` w Kalkulatorze, przełącznik „Symulator | Kalkulator” w pasku) - Symulator przenoszony stopniowo ze Streamlita:
  ustawienia (generowane ze schematu, koszty i kursy wspólne dla wszystkich kont), wczytanie ofert z tekstu i plików, tabela zleceń z kwalifikacją i poprawkami liczb,
  ranking wariantów LTL i FTL po drogach z mapą (szare pozostałe warianty), start pojazdu, data wyjazdu, punkty dodatkowe i własne ładunki, zapisane tabele, historia ofert
  oraz wysyłka wariantu do Kalkulatora. Wczytane oferty i poprawki zapisują się na serwerze (przeżywają odświeżenie, nową kartę i inne urządzenie). W Streamlicie zostają
  jeszcze edycja przebiegu trasy na mapie i diagnostyka kodu pocztowego.
* **🧰 Kalkulator** (React + API, port 8502, katalog `web/` i `api/`) - jedyny panel do układania tras. Lista „Trasy/Zlecenia”:
  tabela tras z rozwijanymi zleceniami (kolumny jak w arkuszu firmy: frachty, anulowanie, dodatkowe wynagrodzenie, płatności z listami
  rozwijanymi, km, stawki, marża zlecenia i trasy, koszty, prom/tunel), filtry pod nagłówkami, sortowanie, wybór kolumn, edycja w
  komórkach, warianty tras (⭐ = aktywny), płatne odcinki, szczegóły trasy (podsumowanie kosztów, kolejność punktów, punkty dodatkowe,
  dane zleceń, ustawienia, kopiowanie i czyszczenie), mapa z punktami pośrednimi (klik w linię, przeciągnięcie, prawy przycisk),
  kalendarz, **zapisane widoki tabeli** (per konto, z widokiem startowym), **eksport** do Excela (wszystkie trasy auta + podsumowanie
  + płatne odcinki) i CSV (bieżący widok), pojazdy (przycisk „Pojazdy”), praca **osobista** (widoczna tylko dla konta) i **grupowa**.
  Koszty i silnik tras bierze z formatu ustawień konta (zmieniasz je w Symulatorze). Zlecenia do dodawania pochodzą z ostatniego
  wyszukiwania w Symulatorze (pula w bazie) albo wpisujesz je ręcznie. Wariant z zakładki „4 · Warianty i trasa” Symulatora wysyłasz do Kalkulatora
  jako nową trasę auta albo nowy wariant istniejącej trasy.

Trasy mają numery `TR-RRRR/MM-NNNN`, ich zlecenia `...-01`, `...-02`. Zmiany zapisują się od razu i przeliczają trasę, koszty,
harmonogram i zysk. Wszystko trafia do bazy SQLite (`vehicles`, `routes`, `variants`, ...; kopia zapasowa obejmuje je razem z resztą).
Gdy dwie osoby edytują ten sam wariant, druga dostaje ostrzeżenie i najnowszą wersję zamiast po cichu nadpisanych danych.
Uruchomienie lokalne Kalkulatora: `cd web && npm ci && npm run build`, potem `uvicorn api.app:app --port 8502`.

## Ustalanie położenia kodów pocztowych

Kod pocztowy → współrzędne: pamięć podręczna na dysku → zippopotam.us (kilka wariantów zapisu kodu: np. NL `4611AA` i `4611`,
PL `62800` i `62-800`, CZ/SK ze spacją, GB/IE pierwszy człon) → Nominatim (kod, potem kod + miejscowość) → przybliżenie z podobnych
znanych kodów (`prefiks`) → środek kraju. Chwilowe błędy sieci tylko na minutę wstrzymują usługę (nie wyłączają jej na stałe).
Kody bez dokładnej lokalizacji są wypisane w zakładce „2 · Zlecenia” (z możliwością ponowienia próby i ręcznego podania
współrzędnych, zapamiętywanych na stałe), a w zakładce „1 · Dane” jest narzędzie „Sprawdź kod pocztowy” pokazujące krok po kroku,
co zwróciła która usługa.

## Wydajność

Przeładowanie strony (kliknięcie, zmiana zakładki) trwa ułamek sekundy także przy kilkuset ofertach: kosztowne etapy
(ceny, kwalifikacja, duplikaty, historia ofert) są buforowane do zmiany danych lub ustawień, scalanie poprawek z tabeli i
wykrywanie duplikatów działa na całych kolumnach, a optymalizator (`ltl/optimizer.py`) używa szybszych struktur i odsiewa
pary zleceń, które i tak nie zmieszczą się w limicie objazdu. Pamięć podręczna tras jest ograniczona (LRU), a równoległe
zapytania o ten sam odcinek są łączone. Stare wersje funkcji są zachowane w `tests/ref_*.py`; testy sprawdzają, że nowe
dają identyczne wyniki.

## Formaty ustawień

Wszystkie ustawienia z panelu bocznego (koszty, szukanie, terminy, dopasowanie do zestawu, duplikaty, ceny szacunkowe, trasy,
parametry zestawu) oraz opcje z zakładek „Dane” i „Start” zapisują się **same przy każdej zmianie** w wybranym **formacie**
(lista „Format ustawień” na górze panelu). Każdy użytkownik może mieć własny format (np. „Andrzej”, „Ania”): „Nowy / usuń format”
tworzy go z bieżących ustawień, wybór z listy wczytuje jego dane. Format zapamiętuje adres strony (`?f=Ania`). Formaty są w bazie
(tabela `settings_formats`) i wchodzą do kopii zapasowej; hasła i klucze API nie są zapisywane.
